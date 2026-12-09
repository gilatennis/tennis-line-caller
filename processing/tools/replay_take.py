"""Replay a recorded take frame by frame, as if live, and print each line call as it is made.

  replay_take.py <date>/<time> [--source cache|detect] [--seconds N] [--mode singles|doubles] [--quiet]

--source cache (default) streams analysis/detections.csv (offline_detect output);
--source detect runs the ball detector on the camera videos, all cameras per frame.

Writes analysis/replay/calls.csv (call_lines columns plus emit_frame and delay_s) and
analysis/replay/summary.json. Compare with the offline calls via compare_calls.py.
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "processing"))
sys.path.insert(0, str(ROOT / "processing" / "tools"))
import court  # noqa: E402
import schema  # noqa: E402
import match_settings  # noqa: E402
from calibration import load_calibration  # noqa: E402
from call_lines import _rows  # noqa: E402
from replay import Replay  # noqa: E402
from timebase import take_fps  # noqa: E402


def cache_frames(take_dir):
    """(n_frames, cameras, iterator of (frame, {cam: [(cx, cy, conf)]})) from detections.csv.
    n_frames is the last frame + 1 over all row kinds, as clean_rallies counts it."""
    df = schema.read_detections(Path(take_dir) / "analysis" / "detections.csv")
    n_frames = int(df.frame.max()) + 1 if len(df) else 0
    det = df[df.kind == "det"]
    cams = sorted(int(c) for c in det.camera_id.unique())
    by = {}
    for c, f, x, y, p in det[["camera_id", "frame", "cx", "cy", "conf"]].itertuples(index=False):
        by.setdefault(int(f), {}).setdefault(int(c), []).append((float(x), float(y), float(p)))

    def frames():
        for f in range(n_frames):
            yield f, by.get(f, {})
    return n_frames, cams, frames()


def detect_frames(take_dir):
    """(n_frames, cameras, iterator) running the ball detector on all camera videos in lockstep."""
    import cv2
    from ball_detector import BallDetector
    from offline_detect import MODEL, detect_rows
    videos = sorted(Path(take_dir).glob("camera_*.mp4"))
    caps = {int(v.name.split("_")[1]): cv2.VideoCapture(str(v)) for v in videos}
    n_frames = min(int(c.get(cv2.CAP_PROP_FRAME_COUNT)) for c in caps.values())
    det = BallDetector(model_path=str(MODEL), tracker=None)

    def frames():
        for f in range(n_frames):
            out = {}
            for cam, cap in caps.items():
                ok, img = cap.read()
                if not ok:
                    return
                for r in detect_rows(det, img, cam, f):
                    out.setdefault(cam, []).append((float(r[3]), float(r[4]), float(r[5])))
            yield f, out
    return n_frames, sorted(caps), frames()


def format_line(call, delay_s, fps):
    s = call.t / fps
    line = (f"{int(s // 60)}:{s % 60:04.1f}  {call.half:4s}  {call.call:3s}  "
            f"{call.signed_distance:+.2f} m  cams {' '.join(map(str, call.cams))}  (+{delay_s:.2f} s)")
    return line + (f"  [rejected: {call.rejected}]" if call.rejected else "")


def run(take_dir, calib_dir, mode=None, fps=None, source="cache", seconds=None, quiet=False):
    take_dir, calib_dir = Path(take_dir), Path(calib_dir)
    fps = float(take_fps(take_dir) if fps is None else fps)
    mode = match_settings.load_mode(take_dir, mode)
    moves = match_settings.load_camera_moves(take_dir)
    n_frames, cams, frames = (cache_frames if source == "cache" else detect_frames)(take_dir)
    if seconds is not None:
        n_frames = min(n_frames, int(round(seconds * fps)))
    cals = {c: load_calibration(calib_dir / f"cam{c}.json") for c in cams
            if (calib_dir / f"cam{c}.json").exists()}
    rp = Replay(cals, cams, mode, fps, moves)
    out, t0 = [], time.perf_counter()

    def emit(anns):
        for a in anns:
            out.append(a)
            if not quiet:
                print(format_line(a.call, a.delay_s, fps), flush=True)

    for f, dets in frames:
        if f >= n_frames:
            break
        emit(rp.push(f, dets))
    emit(rp.finish(n_frames))
    wall = time.perf_counter() - t0

    ana = take_dir / "analysis" / "replay"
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
        "source": source, "fps": fps, "mode": mode, "camera_moves": moves,
        "frames": n_frames, "cameras": cams, "cameras_calibrated": sorted(cals),
        "n_events": len(out), "n_rejected": int(sum(bool(a.call.rejected) for a in out)),
        "delay_median_s": stat(delays, 50), "delay_p95_s": stat(delays, 95),
        "delay_max_s": stat(delays, 100),
        "delay_median_s_rally_start": stat(first, 50), "delay_median_s_mid_rally": stat(rest, 50),
        "delay_p95_s_mid_rally": stat(rest, 95),
        "wall_s": round(wall, 1), "speed_x_realtime": round(n_frames / fps / wall, 2) if wall else None,
    }
    (ana / "summary.json").write_text(json.dumps(summary, indent=2))
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("take", help="<date>/<time> under recordings/")
    ap.add_argument("--source", choices=("cache", "detect"), default="cache")
    ap.add_argument("--seconds", type=float, help="replay only the first N seconds")
    ap.add_argument("--mode", choices=court.MODES, help="override <take>/match.json")
    ap.add_argument("--fps", type=float, help="the take's frame rate (default: read from its videos)")
    ap.add_argument("--quiet", action="store_true", help="don't print each call")
    a = ap.parse_args()
    s = run(ROOT / "recordings" / a.take, ROOT / "calibration" / a.take.split("/")[0],
            a.mode, a.fps, a.source, a.seconds, a.quiet)
    for k, v in s.items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
