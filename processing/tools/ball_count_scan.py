"""Estimate how many balls are on court per take, from sampled frames.

For each camera of each take: sample one frame every SAMPLE_S seconds, run the
ball detector, and report
  multi%   = sampled frames with >= 2 detections (several balls visible at once)
  spots    = distinct spots where a detection sits still in >= MIN_STILL samples
             (balls lying on the court, or fixed false positives)
Writes a marked frame per camera to <out>/<take>/ for visual checking.

Usage: python ball_count_scan.py <out_dir> <date/time> [<date/time> ...]
"""
import collections
import sys
from pathlib import Path

import cv2

ROOT = Path("/home/kevin/projects/tennis-line-caller")
sys.path.insert(0, str(ROOT / "processing"))
from ball_detector import BallDetector  # noqa: E402

SAMPLE_S = 2.0
MIN_STILL = 5     # still for >= 5 samples (~10 s)
CELL = 15         # px grid for "same spot"


def scan_video(det, path, out_img):
  cap = cv2.VideoCapture(str(path))
  fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
  step = max(1, int(round(fps * SAMPLE_S)))
  n = multi = 0
  cells = collections.Counter()
  last_frame = None
  idx = 0
  while True:
    ok = cap.grab()
    if not ok:
      break
    if idx % step == 0:
      ok, frame = cap.retrieve()
      if not ok:
        break
      dets = det.detect(frame)
      n += 1
      multi += len(dets) >= 2
      for c in {(int((d.bbox_xyxy[0] + d.bbox_xyxy[2]) / 2 // CELL),
                  int((d.bbox_xyxy[1] + d.bbox_xyxy[3]) / 2 // CELL)) for d in dets}:
        cells[c] += 1
      last_frame = frame
    idx += 1
  # merge neighbouring cells into spots
  still = [c for c, k in cells.items() if k >= MIN_STILL]
  spots = []
  for c in sorted(still, key=lambda c: -cells[c]):
    if all(abs(c[0] - s[0]) > 1 or abs(c[1] - s[1]) > 1 for s in spots):
      spots.append(c)
  if last_frame is not None:
    for s in spots:
      cx, cy = int((s[0] + 0.5) * CELL), int((s[1] + 0.5) * CELL)
      cv2.circle(last_frame, (cx, cy), 20, (0, 0, 255), 2)
      cv2.putText(last_frame, str(cells[s]), (cx + 22, cy), 0, 0.6, (0, 0, 255), 2)
    cv2.imwrite(str(out_img), last_frame)
  return n, multi, len(spots), idx / fps


def main():
  out = Path(sys.argv[1])
  det = BallDetector(model_path=str(ROOT / "models/ball_detection/weights/best.pt"))
  print(f"{'take':22s} {'camera':24s} {'mins':>5s} {'samples':>7s} {'multi%':>6s} {'spots':>5s}")
  for take in sys.argv[2:]:
    tdir = ROOT / "recordings" / take
    (out / take).mkdir(parents=True, exist_ok=True)
    for v in sorted(tdir.glob("camera_*.mp4")):
      n, multi, spots, dur = scan_video(det, v, out / take / f"{v.stem}.jpg")
      print(f"{take:22s} {v.stem:24s} {dur/60:5.1f} {n:7d} {100*multi/max(n,1):6.1f} {spots:5d}", flush=True)


if __name__ == "__main__":
  main()
