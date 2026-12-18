"""Replay a recorded take frame by frame, as if live, and print each line call as it is made.

  replay_take.py <date>/<time> [--source cache|detect] [--seconds N] [--mode singles|doubles] [--quiet]

--source cache (default) streams analysis/detections.csv (offline_detect output);
--source detect runs the ball detector on the camera videos, all cameras per frame.

Writes analysis/replay/calls.csv (call_lines columns plus emit_frame and delay_s) and
analysis/replay/summary.json. Compare with the offline calls via compare_calls.py.
"""

import argparse
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from linecaller.calls.call_lines import _rows
from linecaller.calls.replay_session import (  # noqa: F401
    ReplaySession,
    cache_frames,
    detect_frames,
)
from linecaller.core import court
from linecaller.paths import REPO_ROOT as ROOT


def format_line(call, delay_s, fps):
    s = call.t / fps
    line = (
        f"{int(s // 60)}:{s % 60:04.1f}  {call.half:4s}  {call.call:3s}  "
        f"{call.signed_distance:+.2f} m  cams {' '.join(map(str, call.cams))}  (+{delay_s:.2f} s)"
    )
    return line + (f"  [rejected: {call.rejected}]" if call.rejected else "")


def run(
    take_dir,
    calib_dir,
    mode=None,
    fps=None,
    source="cache",
    seconds=None,
    quiet=False,
    detections_path=None,
    out_dir=None,
):
    """Replay a take; detections_path replays another detections file, out_dir (default
    analysis/replay) receives calls.csv and summary.json."""
    take_dir = Path(take_dir)
    sess = ReplaySession(take_dir, calib_dir, mode, fps, source, seconds, detections_path)
    fps, mode, moves, n_frames = sess.fps, sess.mode, sess.moves, sess.n_frames
    cams, cals = sess.cameras, sess.cals
    out, t0 = [], time.perf_counter()

    def emit(anns):
        for a in anns:
            out.append(a)
            if not quiet:
                print(format_line(a.call, a.delay_s, fps), flush=True)

    for _, anns in sess.steps():
        emit(anns)
    wall = time.perf_counter() - t0

    ana = Path(out_dir) if out_dir is not None else take_dir / "analysis" / "replay"
    ana.mkdir(parents=True, exist_ok=True)
    df = _rows([a.call for a in out])
    df["emit_frame"] = [a.emit_frame for a in out]
    df["delay_s"] = [a.delay_s for a in out]
    df.to_csv(ana / "calls.csv", index=False)

    delays = np.array([a.delay_s for a in out])
    first = np.array([a.delay_s for a in out if "rally_start" in a.call.flags])
    rest = np.array([a.delay_s for a in out if "rally_start" not in a.call.flags])

    def stat(a, q):
        return round(float(np.percentile(a, q)), 3) if len(a) else None

    summary = {
        "source": source,
        "fps": fps,
        "mode": mode,
        "camera_moves": moves,
        "frames": n_frames,
        "cameras": cams,
        "cameras_calibrated": sorted(cals),
        "n_events": len(out),
        "n_rejected": int(sum(bool(a.call.rejected) for a in out)),
        "delay_median_s": stat(delays, 50),
        "delay_p95_s": stat(delays, 95),
        "delay_max_s": stat(delays, 100),
        "delay_median_s_rally_start": stat(first, 50),
        "delay_median_s_mid_rally": stat(rest, 50),
        "delay_p95_s_mid_rally": stat(rest, 95),
        "wall_s": round(wall, 1),
        "speed_x_realtime": round(n_frames / fps / wall, 2) if wall else None,
    }
    (ana / "summary.json").write_text(json.dumps(summary, indent=2))
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("take", help="<date>/<time> under recordings/")
    ap.add_argument("--source", choices=("cache", "detect"), default="cache")
    ap.add_argument("--seconds", type=float, help="replay only the first N seconds")
    ap.add_argument("--mode", choices=court.MODES, help="override <take>/take.json")
    ap.add_argument("--fps", type=float, help="the take's frame rate (default: read from its videos)")
    ap.add_argument("--quiet", action="store_true", help="don't print each call")
    a = ap.parse_args()
    s = run(
        ROOT / "recordings" / a.take,
        ROOT / "calibration" / a.take.split("/")[0],
        a.mode,
        a.fps,
        a.source,
        a.seconds,
        a.quiet,
    )
    for k, v in s.items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
