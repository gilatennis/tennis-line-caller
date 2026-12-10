"""Headless offline run of the processing detector + tracker on a recorded take.

Runs YOLO on EVERY frame of EVERY camera (no real-time round-robin), feeds the
per-camera BallTracker, writes a detections CSV and prints per-camera stats.

Usage: python offline_detect.py <session_date>/<session_time> <out_dir>
"""

import csv
import sys
import time
from pathlib import Path

import cv2
import numpy as np

from linecaller.detect.ball_detector import BallDetector
from linecaller.detect.ball_tracker import BallTracker
from linecaller.paths import REPO_ROOT as ROOT

MODEL = ROOT / "models" / "ball_detection" / "weights" / "best.pt"


def detect_rows(det, frame, cam_id, n):
    """Detector rows for one video frame: [camera_id, frame, "det", cx, cy, conf, ""], cx/cy to 0.1 px."""
    rows = []
    for d in det.detect(frame):
        x1, y1, x2, y2 = d.bbox_xyxy
        rows.append([cam_id, n, "det", f"{(x1 + x2) / 2:.1f}", f"{(y1 + y2) / 2:.1f}", f"{d.confidence:.3f}", ""])
    return rows


def main():
    take = ROOT / "recordings" / sys.argv[1]
    out = Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)

    tracker = BallTracker()
    det = BallDetector(model_path=str(MODEL), tracker=None)
    videos = sorted(take.glob("camera_*.mp4"))

    rows = []
    print(f"take={sys.argv[1]} device={det.device} cameras={len(videos)}")
    print(
        f"{'camera':24s} {'frames':>6s} {'det%':>6s} {'trk%':>6s} {'tracks':>6s} "
        f"{'long':>5s} {'conf_med':>8s} {'ms/f':>5s}"
    )
    for v in videos:
        cam_id = int(v.name.split("_")[1])
        cap = cv2.VideoCapture(str(v))
        n = n_det = n_trk = 0
        confs, track_len = [], {}
        t_inf = 0.0
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            t0 = time.perf_counter()
            raw = det.detect(frame)
            t_inf += time.perf_counter() - t0
            for d in raw:
                d.camera_id = cam_id
                confs.append(d.confidence)
            tracked = tracker.update(cam_id, raw, dt=1.0)
            confirmed = [t for t in tracked if t.status == "confirmed"]
            n_det += bool(raw)
            n_trk += bool(confirmed)
            for t in confirmed:
                track_len[t.track_id] = track_len.get(t.track_id, 0) + 1
            for d in raw:
                x1, y1, x2, y2 = d.bbox_xyxy
                rows.append(
                    [cam_id, n, "det", f"{(x1 + x2) / 2:.1f}", f"{(y1 + y2) / 2:.1f}", f"{d.confidence:.3f}", ""]
                )
            for t in tracked:
                x1, y1, x2, y2 = t.bbox_xyxy
                rows.append(
                    [
                        cam_id,
                        n,
                        t.status,
                        f"{(x1 + x2) / 2:.1f}",
                        f"{(y1 + y2) / 2:.1f}",
                        f"{t.confidence:.3f}",
                        t.track_id,
                    ]
                )
            n += 1
        long_tracks = sorted(track_len.values(), reverse=True)
        print(
            f"{v.stem:24s} {n:6d} {100 * n_det / max(n, 1):6.1f} {100 * n_trk / max(n, 1):6.1f} "
            f"{len(track_len):6d} {long_tracks[0] if long_tracks else 0:5d} "
            f"{np.median(confs) if confs else 0:8.2f} {1000 * t_inf / max(n, 1):5.1f}"
        )

    with open(out / "detections.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["camera_id", "frame", "kind", "cx", "cy", "conf", "track_id"])
        w.writerows(rows)
    print(f"wrote {out / 'detections.csv'} ({len(rows)} rows)")


if __name__ == "__main__":
    main()
