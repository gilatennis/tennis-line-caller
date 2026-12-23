import json
import os
import shutil
from fractions import Fraction
from types import SimpleNamespace

import av
import numpy as np
import pandas as pd
import pytest

from linecaller.calls.live_source import LiveSession
from linecaller.speed.batch_detector import LIVE_SETTING
from linecaller.calls.run_log import RunLog
from linecaller.core.calibration import save_calibration
from linecaller.testing import fast_rally_dets, frames_of, make_cal
from linecaller.tools import make_fake60
from linecaller.tools.check_fake_live import (
    check_dirs,
    converted_detections,
    kept_phase,
    reference_frames,
    take_offset,
)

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
    assert r["reference"]["n_replay"] > 0 and r["reference"]["source"] == "trusted"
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


def _frames_at(ks, t0=T0):
    """frames.csv rows whose capture times are 60 fps frames ks (one None row too)."""
    return pd.DataFrame(
        {
            "frame": list(range(len(ks) + 1)),
            "capture_ns": pd.Series([t0 + k * 10**9 // 60 for k in ks] + [None], dtype=object),
            "searched": [1] * (len(ks) + 1),
            "cams": ["0"] * (len(ks) + 1),
        }
    )


def test_kept_phase_is_the_parity_of_the_60fps_frames_live_kept():
    assert kept_phase(_frames_at([10, 12, 20]), T0) == 0
    assert kept_phase(_frames_at([11, 13, 21]), T0) == 1
    with pytest.raises(ValueError, match=r"2 .*1 |1 .*2 "):
        kept_phase(_frames_at([10, 12, 13]), T0)


N_SRC = 8  # source (30 fps) frames per camera


def _level(cam, f):
    return 20 + 10 * f + 100 * cam


def _tiny_take(tmp_path, cams=(0, 1)):
    """A take whose fake60/ holds make_fake60 conversions of tiny mp4s: camera c, source frame f is flat grey _level(c, f)."""
    take = tmp_path / "take"
    for c in cams:
        src = tmp_path / f"camera_{c}_POS{c}.mp4"
        with av.open(str(src), "w") as box:
            s = box.add_stream("libx264", rate=30)
            s.width, s.height, s.pix_fmt = 160, 120, "yuv420p"
            s.time_base = Fraction(1, 30)
            for f in range(N_SRC):
                img = np.full((120, 160), _level(c, f), dtype=np.uint8)
                fr = av.VideoFrame.from_ndarray(img, format="gray").reformat(format="yuv420p")
                fr.pts = f
                for p in s.encode(fr):
                    box.mux(p)
            for p in s.encode(None):
                box.mux(p)
        assert make_fake60.convert(src, take / "fake60" / f"camera_{c}_POS{c}.h264") == 2 * N_SRC
    return take


class FakeDetect:
    """One detection per image: cx = the image's mean grey; records each call's images."""

    def __init__(self):
        self.calls = []

    def __call__(self, images):
        self.calls.append([float(im.mean()) for im in images])
        return [[(float(im.mean()), 7.0, 0.5)] for im in images]


def _gst_ok():
    try:
        import gi

        gi.require_version("Gst", "1.0")
        from gi.repository import Gst

        Gst.init(None)
    except (ImportError, ValueError):
        return False
    return all(Gst.ElementFactory.find(e) for e in ("filesrc", "h264parse", "avdec_h264", "videoconvert", "appsink"))


needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or not _gst_ok(), reason="ffmpeg or GStreamer elements missing"
)


@needs_ffmpeg
@pytest.mark.parametrize("phase", [0, 1])
def test_converted_detections_detect_each_kept_60fps_frame_once_per_take_frame(tmp_path, phase):
    take = _tiny_take(tmp_path)
    det = FakeDetect()
    out = converted_detections(take, [0, 1], phase, det)
    assert len(det.calls) == N_SRC and all(len(c) == 2 for c in det.calls)  # one call per take frame, both cameras
    for f, means in enumerate(det.calls):
        assert means == pytest.approx([_level(0, f), _level(1, f)], abs=4)
    assert list(out.columns) == ["camera_id", "frame", "kind", "cx", "cy", "conf", "track_id"]
    assert sorted(zip(out.camera_id, out.frame)) == sorted((c, f) for c in (0, 1) for f in range(N_SRC))
    assert set(out.kind) == {"det"} and out.track_id.isna().all()
    for c, f, cx in out[["camera_id", "frame", "cx"]].itertuples(index=False):
        assert cx == pytest.approx(_level(c, f), abs=4)

    cache = take / "fake60" / f"detections_gst_{LIVE_SETTING}_phase{phase}_cams0-1.csv"
    assert cache.exists()
    again = converted_detections(take, [0, 1], phase, FakeDetect())
    assert len(det.calls) == N_SRC  # not called again
    pd.testing.assert_frame_equal(again.reset_index(drop=True), out.reset_index(drop=True))


@needs_ffmpeg
def test_converted_detections_reads_the_cache_without_detecting(tmp_path):
    take = _tiny_take(tmp_path)
    converted_detections(take, [0, 1], 0, FakeDetect())
    det = FakeDetect()
    converted_detections(take, [0, 1], 0, det)
    assert det.calls == []


@needs_ffmpeg
def test_converted_detections_recompute_a_cache_older_than_the_files(tmp_path):
    take = _tiny_take(tmp_path)
    converted_detections(take, [0, 1], 0, FakeDetect())
    cache = take / "fake60" / f"detections_gst_{LIVE_SETTING}_phase0_cams0-1.csv"
    h264 = take / "fake60" / "camera_1_POS1.h264"
    old = h264.stat().st_mtime - 10
    os.utime(cache, (old, old))
    det = FakeDetect()
    converted_detections(take, [0, 1], 0, det)
    assert len(det.calls) == N_SRC
    assert cache.stat().st_mtime >= h264.stat().st_mtime


def test_check_with_converted_reference_reads_its_cache(tmp_path):
    take_dir, calib_dir, run_dir = make_run(tmp_path)
    trusted = pd.read_csv(take_dir / "analysis/detections.csv")
    cache = take_dir / f"fake60/detections_gst_{LIVE_SETTING}_phase0_cams0-1.csv"
    for c in (0, 1):
        (take_dir / f"fake60/camera_{c}_POS{c}.h264").touch()  # never decoded: the cache is newer

    def no_detect(images):
        raise AssertionError("the cache must be used")

    trusted.to_csv(cache, index=False)
    r = check_dirs(take_dir, calib_dir, run_dir, labels=[], reference="converted", detect=no_detect)
    assert r["reference"]["pass"] and r["reference"]["source"] == "converted"

    trusted[trusted.frame < 100].to_csv(cache, index=False)  # the second bounce never seen
    r = check_dirs(take_dir, calib_dir, run_dir, labels=[], reference="converted", detect=no_detect)
    assert not r["reference"]["pass"]
    assert r["cost"]["lost"] == check_dirs(take_dir, calib_dir, run_dir, labels=[])["cost"]["lost"]  # (c) keeps trusted


def test_check_finds_the_start_time_of_its_own_half_and_run(tmp_path):
    take_dir, calib_dir, run_dir = make_run(tmp_path)
    fake = take_dir / "fake60"
    (fake / "run.json").unlink()
    minute = 60 * 10**9
    for name, half, t0 in (("run_near_1", "near", T0 - 20 * minute), ("run_near_2", "near", T0),
                           ("run_near_3", "near", T0 + 20 * minute), ("run_far_1", "far", T0)):
        (fake / f"{name}.json").write_text(json.dumps({"t0_ns": t0, "half": half, "cameras": [0, 1]}))
    r = check_dirs(take_dir, calib_dir, run_dir, [])
    assert r["reference"]["pass"] and r["reference"]["offset"] == OFFSET


def test_check_says_when_the_fakes_start_time_is_gone(tmp_path):
    take_dir, calib_dir, run_dir = make_run(tmp_path)
    (take_dir / "fake60/run.json").write_text(json.dumps({"t0_ns": T0 + 900 * 10**9, "half": "near", "cameras": [0, 1]}))
    with pytest.raises(ValueError, match="start time"):
        check_dirs(take_dir, calib_dir, run_dir, [])
