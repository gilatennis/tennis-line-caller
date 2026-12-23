"""Check a live run fed by the fake Pis against the take it streamed.

  python -m linecaller.tools.check_fake_live <date>/<time> <run_id> [--reference trusted|converted]

Reads app/server/live-runs/<run_id>/ (run.json, frames.csv, detections.csv, calls.csv, written by
RunLog) and <take>/fake60/run_<half>_<T0>.json (T0 of the fake Pis). Live frame f is take frame f + offset, the
offset found from the frames' capture times. Prints:

  (a) engine: the run's own saved detections, replayed frame by frame, give exactly its calls;
  (b) reference: the take's trusted detections (analysis/detections.csv), the same frames and
      cameras blanked as live skipped, replayed the same way, against the live calls with
      compare_calls' pass marks; the offset must hold for every frame. With --reference converted,
      the reference detections come from the live detector run on the converted 60 fps files
      (fake60/), the frames live kept: the re-encode itself makes borderline balls, which the
      trusted file never saw. They are cached in fake60/detections_gst_<setting>_phase<p>_cams<ids>.csv;
  (c) cost: calls lost to the skips, share of frames searched, missing camera images, bounce to call
      delay, and the live and trusted calls scored against eval/bounces.json.

Exit code 0 only if (a) and (b) pass.
"""

import argparse
import csv
import itertools
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from linecaller.calls.call_lines import _rows
from linecaller.calls.live_source import LIVE_FPS, LiveSession
from linecaller.core import eval_labels, match_settings, schema
from linecaller.paths import RECORDINGS, REPO_ROOT
from linecaller.speed.batch_detector import LIVE_SETTING
from linecaller.tools import compare_calls, run_eval

MAX_START_GAP_NS = 60 * 10**9  # live starts within seconds of the fakes; further apart is another run
LIVE_RUNS = REPO_ROOT / "app" / "server" / "live-runs"
SAME = ["t", "half", "call", "rejected"]


def _read_exact(path, required):
    """CSV with floats parsed exactly (the engine check needs the very values the run saw)."""
    df = pd.read_csv(path, float_precision="round_trip")
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise schema.SchemaError(f"{path}: missing columns {missing}")
    return df


def read_frames(path):
    """frames.csv: frame, capture_ns (int or None, kept exact), searched (0/1), cams (str, may be empty)."""
    with open(path, newline="") as fh:
        rows = list(csv.DictReader(fh))
    return pd.DataFrame(
        {
            "frame": [int(r["frame"]) for r in rows],
            "capture_ns": pd.Series([int(r["capture_ns"]) if r["capture_ns"] else None for r in rows], dtype=object),
            "searched": [int(r["searched"]) for r in rows],
            "cams": [r["cams"] for r in rows],
        }
    )


def _cams(s):
    return {int(c) for c in s.split()} if isinstance(s, str) else set()


def start_time(take_dir, half, frames):
    """T0 of the fake Pis' run these frames came from: that half's saved start nearest the first frame.

    fake_pis saves one fake60/run_<half>_<T0>.json per run (one run.json, overwritten, before 2026-12-23)."""
    known = [int(c) for c in frames["capture_ns"] if c is not None and not pd.isna(c)]
    if not known:
        raise ValueError("no frame of the run has a capture time")
    runs = [json.loads(p.read_text()) for p in sorted((Path(take_dir) / "fake60").glob("run*.json"))]
    t0s = [int(r["t0_ns"]) for r in runs if r["half"] == half]
    best = min(t0s, key=lambda t0: abs(known[0] - t0), default=None)
    if best is None or abs(known[0] - best) > MAX_START_GAP_NS:
        raise ValueError(f"no start time of the fake Pis' {half} run was saved with this live run's: it can't be checked")
    return best


def take_offset(frames, t0_ns):
    """(offset, spread): live frame f is take frame f + offset; spread is the worst disagreement."""
    diffs = [
        round((int(c) - t0_ns) * 60 / 1e9) // 2 - int(f)
        for f, c in zip(frames["frame"], frames["capture_ns"])
        if c is not None and not pd.isna(c)
    ]
    if not diffs:
        raise ValueError("no frame of the run has a capture time")
    offset = int(np.median(diffs))
    return offset, int(max(abs(d - offset) for d in diffs))


def kept_phase(frames, t0_ns):
    """Parity of the 60 fps frames live kept: live frame f saw 60 fps frame 2 * (f + offset) + phase."""
    ks = [round((int(c) - t0_ns) * 60 / 1e9) for c in frames["capture_ns"] if c is not None and not pd.isna(c)]
    if not ks:
        raise ValueError("no frame of the run has a capture time")
    odd = sum(k % 2 for k in ks)
    if 0 < odd < len(ks):
        raise ValueError(f"live kept {len(ks) - odd} even and {odd} odd 60 fps frames: no single phase")
    return int(odd > 0)


# The decode -> BGR elements of the live receiver's display branch (linecaller/live/stream_receiver.py):
# the reference must see the very pixels live saw (PyAV's conversion differs by a few grey levels).
LIVE_DECODE = "avdec_h264 ! videoconvert ! video/x-raw,format=BGR"


def _decoded(path):
    """BGR images of an Annex-B H.264 file in decode order (60 fps frame k), decoded as live decodes them."""
    import gi

    gi.require_version("Gst", "1.0")
    gi.require_version("GstApp", "1.0")
    from gi.repository import Gst, GstApp  # noqa: F401  (GstApp: appsink's pull_sample)

    Gst.init(None)
    pipe = Gst.parse_launch(
        f"filesrc name=src ! h264parse ! {LIVE_DECODE} ! appsink name=sink sync=false max-buffers=4 drop=false"
    )
    pipe.get_by_name("src").set_property("location", str(path))
    sink = pipe.get_by_name("sink")
    pipe.set_state(Gst.State.PLAYING)
    try:
        while True:
            sample = sink.pull_sample()  # None at end of stream (or on error)
            if sample is None:
                break
            buf, st = sample.get_buffer(), sample.get_caps().get_structure(0)
            h, w = st.get_value("height"), st.get_value("width")
            ok, info = buf.map(Gst.MapFlags.READ)
            if not ok:
                raise RuntimeError(f"{path}: could not map a decoded frame")
            try:
                img = np.frombuffer(info.data, dtype=np.uint8).reshape((h, w, 3)).copy()
            finally:
                buf.unmap(info)
            yield img
        msg = pipe.get_bus().pop_filtered(Gst.MessageType.ERROR)
        if msg is not None:
            raise RuntimeError(f"{path}: {msg.parse_error()[0].message}")
    finally:
        pipe.set_state(Gst.State.NULL)


def converted_detections(take_dir, cams, phase, detect):
    """Detections of the converted 60 fps files on the frames live kept, in the DETECTIONS schema.

    60 fps frame k with k % 2 == phase is take frame (k - phase) // 2; detect is called once per take frame
    with all cameras' images, as live calls it. Cached in <take>/fake60/detections_gst_<setting>_phase<p>_cams<ids>.csv;
    a cache older than any of the files is redone."""
    fake60 = Path(take_dir) / "fake60"
    cache = fake60 / f"detections_gst_{LIVE_SETTING}_phase{phase}_cams{'-'.join(str(c) for c in cams)}.csv"
    names = schema.names(schema.DETECTIONS)
    paths = []
    for c in cams:
        found = sorted(fake60.glob(f"camera_{c}_*.h264"))
        if len(found) != 1:
            raise FileNotFoundError(f"{fake60}: expected one camera_{c}_*.h264, found {len(found)}")
        paths.append(found[0])
    if cache.exists() and cache.stat().st_mtime >= max(p.stat().st_mtime for p in paths):
        print(f"using cached reference {cache}", flush=True)
        return _read_exact(cache, names)
    rows = []
    for k, images in enumerate(itertools.zip_longest(*(_decoded(p) for p in paths))):
        if k % 2 != phase:
            continue
        f = (k - phase) // 2
        present = [(c, im) for c, im in zip(cams, images) if im is not None]
        for (c, _), dets in zip(present, detect([im for _, im in present])):
            rows += [(c, f, "det", x, y, p, None) for x, y, p in dets]
        if f % 1000 == 0:
            print(f"  converted reference: take frame {f}", flush=True)
    tmp = cache.with_suffix(".csv.tmp")  # only a finished pass gets the cache's name
    pd.DataFrame(rows, columns=names).to_csv(tmp, index=False)  # floats in full (round-trip) precision
    tmp.replace(cache)
    return _read_exact(cache, names)  # the same frame whether detected now or read from the cache


def _live_detector():
    """The live default detector (app/server/lineapp/runs.py::_ball_finder), built on first use."""
    built = []

    def detect(images):
        if not built:
            from linecaller.speed.batch_detector import live_ball_finder

            built.append(live_ball_finder().detect)
        return built[0](images)

    return detect


def reference_frames(dets, frames, offset, cams, blank):
    """(f, {cam: [(cx, cy, conf)]}) for each live frame: trusted detections of take frame f + offset.
    blank: {} where live skipped the frame, and only the cameras live had an image of."""
    dets = dets[dets.kind == "det"]
    by = {}
    for c, f, x, y, p in dets[["camera_id", "frame", "cx", "cy", "conf"]].itertuples(index=False):
        by.setdefault(int(f), {}).setdefault(int(c), []).append((float(x), float(y), float(p)))
    cams = set(int(c) for c in cams)
    for f, searched, row_cams in zip(frames["frame"], frames["searched"], frames["cams"]):
        f = int(f)
        if blank and not int(searched):
            yield f, {}
            continue
        use = cams & _cams(row_cams) if blank else cams
        yield f, {c: d for c, d in by.get(f + offset, {}).items() if c in use}


def replay_calls(frames_iter, calib_dir, cams, mode):
    """Calls of the live engine on these frames, as call_lines rows."""
    sess = LiveSession(Path(calib_dir), cams, frames_iter, mode=mode, fps=LIVE_FPS)
    return _rows([a.call for _, step in sess.steps() for a in step])


def _rej(v):
    return v if isinstance(v, str) else ""


def _differ(a, b):
    n = min(len(a), len(b))
    bad = sum(
        not (
            a.t.iloc[i] == b.t.iloc[i]
            and a.half.iloc[i] == b.half.iloc[i]
            and a.call.iloc[i] == b.call.iloc[i]
            and _rej(a.rejected.iloc[i]) == _rej(b.rejected.iloc[i])
        )
        for i in range(n)
    )
    return bad + abs(len(a) - len(b))


def _saved_frames(frames, dets):
    by = {}
    for c, f, x, y, p in dets[["camera_id", "frame", "cx", "cy", "conf"]].itertuples(index=False):
        by.setdefault(int(f), {}).setdefault(int(c), []).append((float(x), float(y), float(p)))
    for f in frames["frame"]:
        yield int(f), by.get(int(f), {})


def _shifted(calls, offset):
    out = calls.copy()
    out["t"] = out["t"] + offset
    return out


def check_dirs(take_dir, calib_dir, run_dir, labels, reference="trusted", detect=None):
    """The check with explicit paths; labels: the take's labels (any half).

    reference: "trusted" (analysis/detections.csv) or "converted" (detections of the fake60 files,
    by detect, the live default detector if None) as (b)'s reference. (c) always uses the trusted file."""
    if reference not in ("trusted", "converted"):
        raise ValueError(f"reference must be trusted or converted, not {reference!r}")
    take_dir, run_dir = Path(take_dir), Path(run_dir)
    calls_path = run_dir / "calls.csv"
    if not calls_path.exists():
        raise FileNotFoundError(f"{calls_path} not found: was the run stopped (calls are written at Stop)?")
    meta = json.loads((run_dir / "run.json").read_text())
    cams, mode = [int(c) for c in meta["cameras"]], meta["mode"]
    frames = read_frames(run_dir / "frames.csv")
    live = _read_exact(calls_path, SAME)
    saved = _read_exact(run_dir / "detections.csv", schema.names(schema.DETECTIONS))

    engine_calls = replay_calls(_saved_frames(frames, saved), calib_dir, cams, mode)
    differ = _differ(engine_calls, live)

    t0 = start_time(take_dir, meta["half"], frames)
    offset, spread = take_offset(frames, t0)
    trusted = schema.read_detections(take_dir / "analysis/detections.csv")
    trusted = trusted[trusted.kind == "det"]
    ref_dets = trusted
    if reference == "converted":
        ref_dets = converted_detections(take_dir, cams, kept_phase(frames, t0), detect or _live_detector())
    ref = replay_calls(reference_frames(ref_dets, frames, offset, cams, True), calib_dir, cams, mode)
    skipped = ref
    if reference == "converted":
        skipped = replay_calls(reference_frames(trusted, frames, offset, cams, True), calib_dir, cams, mode)
    full = replay_calls(reference_frames(trusted, frames, offset, cams, False), calib_dir, cams, mode)
    result = compare_calls.compare(ref, live, LIVE_FPS)
    result["pass"] = bool(compare_calls.accepted(result) and spread == 0)
    result["offset"] = offset
    result["offset_spread"] = spread
    result["source"] = reference

    searched = frames[frames.searched == 1]
    missing = sum(len(set(cams) - _cams(c)) for c in searched["cams"])
    delays = live["delay_s"].dropna() if "delay_s" in live else pd.Series(dtype=float)
    half_labels = [lab for lab in labels if lab["half"] == meta["half"]]
    cost = {
        "searched_share": float(frames.searched.mean()) if len(frames) else 0.0,
        "missing_images": int(missing),
        "lost": compare_calls.compare(full, skipped, LIVE_FPS),
        "delay_median_s": float(delays.median()) if len(delays) else float("nan"),
        "delay_p95_s": float(delays.quantile(0.95)) if len(delays) else float("nan"),
        "score_live": run_eval.score(_shifted(live, offset), half_labels),
        "score_trusted": run_eval.score(_shifted(full, offset), half_labels),
    }
    return {"engine": {"pass": differ == 0, "differ": int(differ)}, "reference": result, "cost": cost}


def check(take, run_dir, reference="trusted"):
    """The check of a run on recordings/<take>: calibration from run.json, labels from eval/bounces.json."""
    run_dir = Path(run_dir)
    meta = json.loads((run_dir / "run.json").read_text())
    session, time_ = take.split("/")
    day, mode = Path(meta["calib_dir"]).name, match_settings.load_mode(RECORDINGS / take)
    if (day, meta["mode"]) != (session, mode):  # its calls can't be right, though (a) and (b) could still pass
        raise ValueError(f"the run used the calibration of {day} and {meta['mode']}; {take} needs {session} and {mode}")
    labels = [
        lab
        for lab in eval_labels.load_labels(eval_labels.DEFAULT_PATH)
        if lab["session"] == session and lab["take"] == time_
    ]
    return check_dirs(RECORDINGS / take, Path(meta["calib_dir"]), run_dir, labels, reference=reference)


def _acc(s):
    k, n = s["acc_all"]
    return f"{k}/{n} correct" + (f" ({k / n:.1%})" if n else "")


def _print(r):
    e, ref, c = r["engine"], r["reference"], r["cost"]
    print(f"(a) engine: {'PASS' if e['pass'] else 'FAIL'}  ({e['differ']} calls differ from the run's own replay)")
    n = max(ref["n_offline"], 1)
    print(
        f"(b) reference ({ref['source']} detections): {'PASS' if ref['pass'] else 'FAIL'}  offset {ref['offset']} frames (spread {ref['offset_spread']}), "
        f"reference {ref['n_offline']}, live {ref['n_replay']}, matched {ref['matched']} ({ref['matched'] / n:.1%}), "
        f"live-only {len(ref['only_replay'])}, same call {ref['same_call']}, same rejection {ref['same_rejected']}"
    )
    for x in ref["only_offline"]:
        print(f"    reference only: t={x['t']:.1f} {x['half']} {x['call']} {_rej(x.get('rejected'))}")
    for x in ref["only_replay"]:
        print(f"    live only:      t={x['t']:.1f} {x['half']} {x['call']} {_rej(x.get('rejected'))}")
    for x in ref["differ"]:
        print(f"    differ:         t={x['t']:.1f} {x['half']} reference {x['offline']} live {x['replay']}")
    lost = c["lost"]
    print("(c) cost:")
    print(f"    frames searched {c['searched_share']:.1%}, camera images missing {c['missing_images']}")
    print(
        f"    calls lost to skips: trusted {lost['n_offline']}, with skips {lost['n_replay']}, "
        f"missing {len(lost['only_offline'])}, extra {len(lost['only_replay'])}, changed {len(lost['differ'])}"
    )
    print(f"    bounce to call delay: median {c['delay_median_s']:.2f} s, p95 {c['delay_p95_s']:.2f} s")
    for name, key in (("live", "score_live"), ("trusted", "score_trusted")):
        s = c[key]
        print(f"    score {name}: {s['n_calls']} calls, {s['n_matched']}/{s['n_labelled']} labels matched, {_acc(s)}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("take", help="<date>/<time> under recordings/")
    ap.add_argument("run_id", help="folder under app/server/live-runs/")
    ap.add_argument(
        "--reference",
        choices=["trusted", "converted"],
        default="trusted",
        help="(b)'s reference: the take's analysis/detections.csv, or the live detector on the fake60 files",
    )
    a = ap.parse_args(argv)
    r = check(a.take, LIVE_RUNS / a.run_id, reference=a.reference)
    _print(r)
    return 0 if r["engine"]["pass"] and r["reference"]["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
