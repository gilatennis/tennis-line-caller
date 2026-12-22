import json
from types import SimpleNamespace

import pandas as pd
import pytest

from linecaller.calls.live_source import LiveSession
from linecaller.calls.run_log import RunLog
from linecaller.core.calibration import save_calibration
from linecaller.testing import fast_rally_dets, frames_of, make_cal
from linecaller.tools.check_fake_live import check_dirs, reference_frames, take_offset

T0 = 10**12


def ns_of(take_frame):
    """Capture time of a take frame's first 60 fps frame, as a fake Pi stamps it."""
    return T0 + 2 * take_frame * 10**9 // 60


def test_take_offset_ignores_frames_without_capture_time():
    t0 = 10**12
    fr = pd.DataFrame(
        {
            "frame": [0, 1, 2],
            "capture_ns": [t0 + 6 * 10**9 // 60, None, t0 + 10 * 10**9 // 60],
            "searched": [1, 0, 1],
            "cams": ["0 1", "", "0 1"],
        }
    )
    assert take_offset(fr, t0) == (3, 0)


def test_take_offset_reports_spread_when_frames_disagree():
    t0 = 10**12
    fr = pd.DataFrame(
        {
            "frame": [0, 1, 2],
            "capture_ns": [t0 + 6 * 10**9 // 60, t0 + 8 * 10**9 // 60, t0 + 12 * 10**9 // 60],
            "searched": [1, 1, 1],
            "cams": ["0 1", "0 1", "0 1"],
        }
    )
    assert take_offset(fr, t0)[1] == 1


def test_reference_blanks_skipped_frames_and_missing_cameras():
    dets = fast_rally_dets(cams=(0, 1, 2), frames=range(3, 6), bounces_at=(4.4,), du=1.0)
    dets["cy"] = 300.0  # one point per camera and frame, whatever the arc
    fr = pd.DataFrame(
        {"frame": [0, 1, 2], "capture_ns": [None] * 3, "searched": [1, 0, 1], "cams": ["0 1", "0 1 2", "0 1 2"]}
    )
    out = dict(reference_frames(dets, fr, 3, [0, 1, 2], blank=True))
    assert set(out[0]) <= {0, 1} and out[0] and out[1] == {} and set(out[2]) == {0, 1, 2}
    assert dict(reference_frames(dets, fr, 3, [0, 1, 2], blank=False))[1] != {}


def test_reference_covers_only_the_runs_frames():
    dets = fast_rally_dets(cams=(0,), frames=range(0, 100), bounces_at=(40.4, 85.6))
    fr = pd.DataFrame({"frame": [0, 1, 2], "capture_ns": [None] * 3, "searched": [1, 1, 1], "cams": ["0"] * 3})
    assert len(list(reference_frames(dets, fr, 0, [0], blank=True))) == 3


OFFSET = 5
SKIPPED = {20, 21, 100}


def make_run(tmp_path, with_calls=True):
    """A take with trusted detections, its fake60/run.json, a calibration and a live run on it.

    The run's frames are the take's frames from OFFSET on, a few skipped, as live_frames would record them;
    its calls are what the engine produced on exactly those frames, finish included: the app's run log keeps
    every announcement the engine makes for the run, also those after Stop that were never announced."""
    take_dir, calib_dir, run_dir = tmp_path / "take", tmp_path / "calib", tmp_path / "live-runs" / "1"
    (take_dir / "analysis").mkdir(parents=True)
    (take_dir / "fake60").mkdir()
    calib_dir.mkdir()
    for c in (0, 1):
        save_calibration(make_cal(c), calib_dir / f"cam{c}.json")
    dets = fast_rally_dets(cams=(0, 1), frames=range(0, 160), bounces_at=(60.4, 105.6))
    dets.to_csv(take_dir / "analysis/detections.csv", index=False)
    (take_dir / "fake60/run.json").write_text(json.dumps({"t0_ns": T0, "half": "near", "cameras": [0, 1]}))
    by_frame = frames_of(dets)
    live = []
    for f in range(0, 160 - OFFSET + 40):
        searched = f not in SKIPPED
        live.append((f, ns_of(f + OFFSET), searched, [0, 1], by_frame.get(f + OFFSET, {}) if searched else {}))
    log = RunLog(
        {"take": "x/y", "half": "near", "mode": "singles", "fps": 30.0, "cameras": [0, 1], "calib_dir": str(calib_dir)}
    )
    log.open(run_dir)
    for row in live:
        log.frame(*row)
    sess = LiveSession(calib_dir, [0, 1], ((f, d) for f, _, _, _, d in live), mode="singles")
    anns = [a for f, step in sess.steps() for a in step]
    assert anns, "the synthetic run must make calls"
    log.calls([SimpleNamespace(call=a.call, emit_frame=a.emit_frame, delay_s=a.delay_s) for a in anns])
    log.close()
    if not with_calls:
        (run_dir / "calls.csv").unlink()
    return take_dir, calib_dir, run_dir


def test_check_passes_on_a_run_that_matches_its_reference(tmp_path):
    take_dir, calib_dir, run_dir = make_run(tmp_path)
    r = check_dirs(take_dir, calib_dir, run_dir, labels=[])
    assert r["engine"] == {"pass": True, "differ": 0}
    assert r["reference"]["pass"] and r["reference"]["offset"] == OFFSET and r["reference"]["offset_spread"] == 0
    assert r["reference"]["n_replay"] > 0
    assert r["cost"]["searched_share"] == pytest.approx(1 - len(SKIPPED) / (160 - OFFSET + 40))
    assert r["cost"]["missing_images"] == 0


def test_check_fails_the_engine_when_calls_were_changed(tmp_path):
    take_dir, calib_dir, run_dir = make_run(tmp_path)
    c = pd.read_csv(run_dir / "calls.csv")
    c.loc[0, "call"] = "OUT" if c.call[0] == "IN" else "IN"
    c.to_csv(run_dir / "calls.csv", index=False)
    assert check_dirs(take_dir, calib_dir, run_dir, labels=[])["engine"] == {"pass": False, "differ": 1}


def test_check_names_a_missing_calls_file(tmp_path):
    take_dir, calib_dir, run_dir = make_run(tmp_path, with_calls=False)
    with pytest.raises(FileNotFoundError, match="calls.csv"):
        check_dirs(take_dir, calib_dir, run_dir, labels=[])
