"""Find candidate bounces in a cleaned take and check cross-camera frame alignment.

Input:  recordings/<date>/<time>/analysis/{moving.csv,rallies.csv}  (clean_rallies.py)
Output: analysis/bounces.csv     one row per multi-camera bounce event
        analysis/alignment.txt   per-camera frame offset vs. the event median
        analysis/events/*.jpg    6-camera crop sheets for the first N events

Per camera, moving detections inside each rally are linked into short 2D tracks.
A bounce candidate is a local maximum of image y (ball going down in the image,
then up) with a sharp vertical-velocity reversal. Candidates from different
cameras within +-WIN frames are grouped; a group seen by >= MIN_CAMS cameras is
a bounce event. Racket hits on low balls can also pass; label sheets weed them out.

Usage: python find_bounces.py <date>/<time> [n_sheets=20]
"""
import sys
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

from linecaller.paths import REPO_ROOT as ROOT
LINK_PX = 120     # max px/frame between linked detections
LINK_GAP = 3      # max frame gap inside a track
MIN_TRACK = 5
VY_MIN = 1.5      # px/frame down before and up after the bounce
WIN = 6           # frames: cross-camera grouping window
MIN_CAMS = 2       # far-side bounces are mostly seen only by cams 3+4
CROP = 160
TURN_V = 3        # px/frame on both sides of a turn
TURN_DEG = 60     # min direction change for a turn


def link_tracks(d):
  """Greedy nearest-neighbour linking. d: rows of one camera, one rally."""
  tracks = []  # list of lists of (frame, x, y)
  for f, g in d.groupby("frame"):
    for x, y in g[["cx", "cy"]].values:
      best, bd = None, None
      for t in tracks:
        lf, lx, ly = t[-1]
        gap = f - lf
        if 0 < gap <= LINK_GAP:
          dist = np.hypot(x - lx, y - ly)
          if dist <= LINK_PX * gap and (bd is None or dist < bd):
            best, bd = t, dist
      if best is not None:
        best.append((f, x, y))
      else:
        tracks.append([(f, x, y)])
  return [np.array(t, float) for t in tracks if len(t) >= MIN_TRACK]


def bounce_candidates(track):
  f, x, y = track.T
  out = []
  for i in range(2, len(f) - 2):
    vy_in = (y[i] - y[i - 2]) / (f[i] - f[i - 2])
    vy_out = (y[i + 2] - y[i]) / (f[i + 2] - f[i])
    if y[i] >= y[i - 1] and y[i] >= y[i + 1] and vy_in > VY_MIN and vy_out < -VY_MIN:
      out.append((int(f[i]), x[i], y[i], vy_in - vy_out))
  return out


def turn_candidates(track):
  """Sharp direction change of the 2D velocity: racket hits and bounces."""
  f, x, y = track.T
  out = []
  for i in range(2, len(f) - 2):
    v1 = np.array([x[i] - x[i - 2], y[i] - y[i - 2]]) / (f[i] - f[i - 2])
    v2 = np.array([x[i + 2] - x[i], y[i + 2] - y[i]]) / (f[i + 2] - f[i])
    n1, n2 = np.linalg.norm(v1), np.linalg.norm(v2)
    if n1 > TURN_V and n2 > TURN_V and v1 @ v2 / (n1 * n2) < np.cos(np.radians(TURN_DEG)):
      out.append((int(f[i]), x[i], y[i], np.linalg.norm(v2 - v1)))
  # keep the strongest per +-2 frames
  out.sort(key=lambda c: -c[3])
  keep = []
  for c in out:
    if all(abs(c[0] - k[0]) > 2 for k in keep):
      keep.append(c)
  return keep


def group_events(cands, min_cams=MIN_CAMS):
  """cands: list of (frame, cam, x, y, strength). Greedy grouping by frame."""
  cands.sort()
  events, cur = [], []
  for c in cands:
    if cur and c[0] - cur[0][0] > 2 * WIN:
      events.append(cur)
      cur = []
    cur.append(c)
  if cur:
    events.append(cur)
  out = []
  for ev in events:
    per_cam = {}
    for f, cam, x, y, s in ev:  # strongest candidate per camera
      if cam not in per_cam or s > per_cam[cam][3]:
        per_cam[cam] = (f, x, y, s)
    med = np.median([v[0] for v in per_cam.values()])
    per_cam = {c: v for c, v in per_cam.items() if abs(v[0] - med) <= WIN}
    if len(per_cam) >= min_cams:
      out.append(per_cam)
  return out


def crop_sheets(take, events, ana, cams, n):
  want = defaultdict(dict)  # cam -> frame -> [(event idx, x, y)]
  for i, ev in enumerate(events[:n]):
    med = int(round(np.median([v[0] for v in ev.values()])))
    for c in cams:
      x, y = (ev[c][1], ev[c][2]) if c in ev else (None, None)
      want[c].setdefault(med, []).append((i, x, y, c in ev))
  tiles = defaultdict(dict)
  for c in cams:
    v = next(take.glob(f"camera_{c}_*.mp4"))
    cap, idx = cv2.VideoCapture(str(v)), 0
    frames = want[c]
    last = max(frames) if frames else -1
    while idx <= last:
      ok, img = cap.read()
      if not ok:
        break
      for i, x, y, hit in frames.get(idx, []):
        h, w = img.shape[:2]
        if x is None:  # camera did not see it: show the whole frame small
          t = cv2.resize(img, (2 * CROP, 2 * CROP))
        else:
          x0 = int(np.clip(x - CROP, 0, w - 2 * CROP))
          y0 = int(np.clip(y - CROP, 0, h - 2 * CROP))
          t = img[y0:y0 + 2 * CROP, x0:x0 + 2 * CROP].copy()
          cv2.circle(t, (int(x - x0), int(y - y0)), 18, (0, 0, 255), 2)
        cv2.putText(t, f"cam{c} f{idx}" + ("" if hit else " (not seen)"), (6, 22), 0, 0.6, (0, 255, 255), 2)
        tiles[i][c] = t
      idx += 1
  (ana / "events").mkdir(exist_ok=True)
  blank = np.zeros((2 * CROP, 2 * CROP, 3), np.uint8)
  for i, row in tiles.items():
    sheet = np.hstack([row.get(c, blank) for c in cams])
    cv2.imwrite(str(ana / "events" / f"event_{i + 1:03d}.jpg"), sheet)


def offsets_table(events, cams, min_cams):
  lines = []
  for c in cams:
    offs = np.array([ev[c][0] - np.median([v[0] for k, v in ev.items() if k != c])
                     for ev in events if c in ev and len(ev) >= min_cams])
    if len(offs):
      hist = " ".join(f"{int(((offs >= k - .5) & (offs < k + .5)).sum()):3d}" for k in range(-3, 4))
      lines.append(f"{c:4d} {len(offs):5d} {np.median(offs):7.1f} {offs.mean():6.2f} "
                   f"{100*np.mean(np.abs(offs) <= 1):7.0f}%  {hist}")
  return lines


def main():
  take = ROOT / "recordings" / sys.argv[1]
  n_sheets = int(sys.argv[2]) if len(sys.argv) > 2 else 20
  ana = take / "analysis"
  mov = pd.read_csv(ana / "moving.csv")
  rallies = pd.read_csv(ana / "rallies.csv")
  cams = sorted(mov.camera_id.unique())

  events, rally_of, turns = [], [], []
  for _, r in rallies.iterrows():
    seg = mov[(mov.frame >= r.start) & (mov.frame < r.end)]
    cands, tc = [], []
    for c in cams:
      for t in link_tracks(seg[seg.camera_id == c]):
        cands += [(f, c, x, y, s) for f, x, y, s in bounce_candidates(t)]
        tc += [(f, c, x, y, s) for f, x, y, s in turn_candidates(t)]
    turns += group_events(tc, min_cams=4)
    evs = group_events(cands)
    events += evs
    rally_of += [int(r.rally)] * len(evs)

  rows = []
  for i, (ev, r) in enumerate(zip(events, rally_of), 1):
    med = int(round(np.median([v[0] for v in ev.values()])))
    row = dict(event=i, rally=r, frame=med, t_s=round(med / 30, 2), n_cams=len(ev),
               cams=" ".join(map(str, sorted(ev))))
    for c in cams:
      row[f"f_cam{c}"] = ev[c][0] if c in ev else ""
      row[f"xy_cam{c}"] = f"{ev[c][1]:.0f};{ev[c][2]:.0f}" if c in ev else ""
    rows.append(row)
  pd.DataFrame(rows).to_csv(ana / "bounces.csv", index=False)

  # alignment: offset of each camera's frame from the median of the other cameras
  lines = [f"{sys.argv[1]}: {len(events)} bounce events in {len(rallies)} rallies "
           f"(>= {MIN_CAMS} cams, +-{WIN} f); {len(turns)} turn events (hits+bounces, >= 4 cams)"]
  for name, evs, mn in (("bounces", events, 2), ("turns", turns, 4)):
    lines += [f"-- {name}: offset of cam frame vs median of the other cams (events with >= {mn} cams)",
              f"{'cam':>4s} {'n':>5s} {'median':>7s} {'mean':>6s} {'|off|<=1':>8s}  histogram -3..+3"]
    lines += offsets_table(evs, cams, mn)
  (ana / "alignment.txt").write_text("\n".join(lines) + "\n")
  print("\n".join(lines))

  crop_sheets(take, events, ana, cams, n_sheets)
  print(f"wrote {ana / 'bounces.csv'}, alignment.txt, events/ ({min(n_sheets, len(events))} sheets)")


if __name__ == "__main__":
  main()
