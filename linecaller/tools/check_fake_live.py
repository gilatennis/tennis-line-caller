"""Check a live run fed by the fake Pis against the take it streamed.

  python -m linecaller.tools.check_fake_live <date>/<time> <run_id>

Reads app/server/live-runs/<run_id>/ (run.json, frames.csv, detections.csv, calls.csv, written by
RunLog) and <take>/fake60/run.json (T0 of the fake Pis). Live frame f is take frame f + offset, the
offset found from the frames' capture times. Prints:

  (a) engine: the run's own saved detections, replayed frame by frame, give exactly its calls;
  (b) reference: the take's trusted detections (analysis/detections.csv), the same frames and
      cameras blanked as live skipped, replayed the same way, against the live calls with
      compare_calls' pass marks; the offset must hold for every frame;
  (c) cost: calls lost to the skips, share of frames searched, missing camera images, bounce to call
      delay, and the live and trusted calls scored against eval/bounces.json.

Exit code 0 only if (a) and (b) pass.
"""

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from linecaller.calls.call_lines import _rows
from linecaller.calls.live_source import LIVE_FPS, LiveSession
from linecaller.core import eval_labels, schema
from linecaller.paths import RECORDINGS, REPO_ROOT
from linecaller.tools import compare_calls, run_eval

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


def check_dirs(take_dir, calib_dir, run_dir, labels):
    """The check with explicit paths; labels: the take's labels (any half)."""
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

    t0 = json.loads((take_dir / "fake60/run.json").read_text())["t0_ns"]
    offset, spread = take_offset(frames, t0)
    trusted = schema.read_detections(take_dir / "analysis/detections.csv")
    trusted = trusted[trusted.kind == "det"]
    ref = replay_calls(reference_frames(trusted, frames, offset, cams, True), calib_dir, cams, mode)
    full = replay_calls(reference_frames(trusted, frames, offset, cams, False), calib_dir, cams, mode)
    reference = compare_calls.compare(ref, live, LIVE_FPS)
    reference["pass"] = bool(compare_calls.accepted(reference) and spread == 0)
    reference["offset"] = offset
    reference["offset_spread"] = spread

    searched = frames[frames.searched == 1]
    missing = sum(len(set(cams) - _cams(c)) for c in searched["cams"])
    delays = live["delay_s"].dropna() if "delay_s" in live else pd.Series(dtype=float)
    half_labels = [lab for lab in labels if lab["half"] == meta["half"]]
    cost = {
        "searched_share": float(frames.searched.mean()) if len(frames) else 0.0,
        "missing_images": int(missing),
        "lost": compare_calls.compare(full, ref, LIVE_FPS),
        "delay_median_s": float(delays.median()) if len(delays) else float("nan"),
        "delay_p95_s": float(delays.quantile(0.95)) if len(delays) else float("nan"),
        "score_live": run_eval.score(_shifted(live, offset), half_labels),
        "score_trusted": run_eval.score(_shifted(full, offset), half_labels),
    }
    return {"engine": {"pass": differ == 0, "differ": int(differ)}, "reference": reference, "cost": cost}


def check(take, run_dir):
    """The check of a run on recordings/<take>: calibration from run.json, labels from eval/bounces.json."""
    run_dir = Path(run_dir)
    meta = json.loads((run_dir / "run.json").read_text())
    session, time_ = take.split("/")
    labels = [
        lab
        for lab in eval_labels.load_labels(eval_labels.DEFAULT_PATH)
        if lab["session"] == session and lab["take"] == time_
    ]
    return check_dirs(RECORDINGS / take, Path(meta["calib_dir"]), run_dir, labels)


def _acc(s):
    k, n = s["acc_all"]
    return f"{k}/{n} correct" + (f" ({k / n:.1%})" if n else "")


def _print(r):
    e, ref, c = r["engine"], r["reference"], r["cost"]
    print(f"(a) engine: {'PASS' if e['pass'] else 'FAIL'}  ({e['differ']} calls differ from the run's own replay)")
    n = max(ref["n_offline"], 1)
    print(
        f"(b) reference: {'PASS' if ref['pass'] else 'FAIL'}  offset {ref['offset']} frames (spread {ref['offset_spread']}), "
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
    a = ap.parse_args(argv)
    r = check(a.take, LIVE_RUNS / a.run_id)
    _print(r)
    return 0 if r["engine"]["pass"] and r["reference"]["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
