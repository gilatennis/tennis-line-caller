"""Clean offline detections and segment a take into rallies.

Input:  <sim_dir>/detections.csv from offline_detect.py
Output: <sim_dir>/moving.csv        detections with static ones removed
        <sim_dir>/static_spots.csv  per-camera masked spots (lying balls, fixed FPs)
        <sim_dir>/rallies.csv       start/end frame per rally + cameras seeing the ball

Static = a detection with another within STILL_PX px in >= STILL_N of the +-WIN
frames (lying ball, held ball, fixed false positive).
Rally  = frames where >= MIN_CAMS cameras see a FAST ball (>= FAST_MIN px/frame) (smoothed over
+-SMOOTH frames), gaps < MAX_GAP merged, segments < MIN_LEN dropped.

Usage: python clean_rallies.py <analysis_dir> [fps, default: read from the take's videos]
"""

import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

from linecaller.core import schema
from linecaller.core.timebase import TUNED_FPS, scale_count, scale_rate, take_fps

# Frame counts and px/frame speeds are tuned at 30 fps; timebase converts them.
WIN = 15  # +-0.5 s at 30 fps
STILL_PX = 5
STILL_N = 10  # still in >= 10 of the 30 neighbouring frames
FAST_MIN = 6  # px/frame: slower is a ball held, bounced before a serve or rolling
FAST_MAX = 150
SMOOTH = 10  # +-0.33 s
MIN_CAMS = 2
MAX_GAP = 45  # 1.5 s
MIN_LEN = 45  # 1.5 s
MIN_RALLY_CAMS = 3  # rally needs >= 3 cams seeing a fast ball in >= 10% of its frames


def by_frame(d):
    out = defaultdict(list)
    for f, x, y in d[["frame", "cx", "cy"]].values:
        out[int(f)].append((x, y))
    return out


def static_mask(d, fps=TUNED_FPS):
    """True per row if the ball sits within STILL_PX in >= STILL_N of the +-WIN frames."""
    win, still_n = scale_count(WIN, fps), scale_count(STILL_N, fps)
    bf = by_frame(d)
    out = np.zeros(len(d), bool)
    for i, (f, x, y) in enumerate(d[["frame", "cx", "cy"]].values):
        f = int(f)
        n = sum(
            1
            for k in range(f - win, f + win + 1)
            if k != f
            for a, b in bf.get(k, ())
            if abs(a - x) < STILL_PX and abs(b - y) < STILL_PX
        )
        out[i] = n >= still_n
    return out


def fast_frames(d, fps=TUNED_FPS):
    """Frames where a detection has a partner 1-3 frames later (at 30 fps) moving FAST_MIN..FAST_MAX px/frame."""
    lo, hi, look = scale_rate(FAST_MIN, fps), scale_rate(FAST_MAX, fps), scale_count(3, fps)
    bf = by_frame(d)
    fast = set()
    for f, pts in bf.items():
        for x, y in pts:
            for k in range(1, look + 1):
                if any(lo * k <= np.hypot(a - x, b - y) <= hi * k for a, b in bf.get(f + k, ())):
                    fast.update(range(f, f + k + 1))
                    break
    return fast


def rally_thresholds(n_cams):
    """(min cams seeing a fast ball per frame, min cams per rally), capped at the cameras present.

    Unchanged for a rig of more than MIN_RALLY_CAMS cameras. A rig of MIN_RALLY_CAMS or fewer
    (one half in live calling) needs MIN_CAMS per rally: 3 of 3 let one camera with a poor view
    hold back or discard real rallies (2026-09-15 takes, 32 labelled bounces, no false calls).
    """
    per_rally = MIN_RALLY_CAMS if n_cams > MIN_RALLY_CAMS else MIN_CAMS
    return min(MIN_CAMS, n_cams), min(per_rally, n_cams)


def find_rallies(seen, fps=TUNED_FPS):
    """Rallies [(start, end)] from seen (cams x frames, bool: a fast ball seen by that camera)."""
    max_gap, min_len = scale_count(MAX_GAP, fps), scale_count(MIN_LEN, fps)
    k = np.ones(2 * scale_count(SMOOTH, fps) + 1)
    smooth = np.stack([np.convolve(s, k, "same") > 0 for s in seen])
    min_cams, min_rally_cams = rally_thresholds(len(seen))
    active = smooth.sum(0) >= min_cams
    merged = []
    for s, e in segments(active):
        if merged and s - merged[-1][1] < max_gap:
            merged[-1][1] = e
        else:
            merged.append([s, e])
    return [(s, e) for s, e in merged if e - s >= min_len and (seen[:, s:e].mean(1) >= 0.10).sum() >= min_rally_cams]


def segments(active):
    idx = np.flatnonzero(np.diff(np.r_[0, active.astype(int), 0]))
    return list(zip(idx[::2], idx[1::2]))  # [start, end)


def write_rallies(rallies, coverage, path, fps):
    """rallies: [(start, end)]; coverage: [(cams, per-camera fraction seen)] per rally.
    Always writes the header, so a take without rallies still reads back."""
    rows = []
    for r, ((s, e), (cams, cov)) in enumerate(zip(rallies, coverage), 1):
        rows.append(
            dict(
                rally=r,
                start=s,
                end=e,
                start_s=round(s / fps, 1),
                dur_s=round((e - s) / fps, 1),
                cams=" ".join(str(c) for c, v in zip(cams, cov) if v >= 0.10),
                **{f"cov_cam{c}": round(v, 2) for c, v in zip(cams, cov)},
            )
        )
    df = pd.DataFrame(rows)
    df = df.reindex(
        columns=schema.names(schema.RALLIES) + [c for c in df.columns if c not in schema.names(schema.RALLIES)]
    )
    df.to_csv(path, index=False)


def main():
    sim = Path(sys.argv[1]).resolve()
    fps = float(sys.argv[2]) if len(sys.argv) > 2 else float(take_fps(sim.parent))
    df = schema.read_detections(sim / "detections.csv")
    det = df[df.kind == "det"].copy()
    n_frames = int(df.frame.max()) + 1
    cams = sorted(det.camera_id.unique())

    det["static"] = False
    for c in cams:
        m = det.camera_id == c
        det.loc[m, "static"] = static_mask(det[m], fps)
    mov = det[~det.static]
    mov.drop(columns="static").to_csv(sim / "moving.csv", index=False)

    st = det[det.static].assign(gx=lambda x: (x.cx // 40).astype(int), gy=lambda x: (x.cy // 40).astype(int))
    spots = (
        st.groupby(["camera_id", "gx", "gy"])
        .agg(cx=("cx", "median"), cy=("cy", "median"), frames=("frame", "nunique"))
        .reset_index()
        .query(f"frames >= {scale_count(30, fps)}")
        .sort_values(["camera_id", "frames"], ascending=[True, False])
    )
    spots[["camera_id", "cx", "cy", "frames"]].to_csv(sim / "static_spots.csv", index=False)

    # per-camera "moving ball seen" per frame, smoothed
    seen = np.zeros((len(cams), n_frames), bool)
    for i, c in enumerate(cams):
        ff = [f for f in fast_frames(mov[mov.camera_id == c], fps) if f < n_frames]
        seen[i, ff] = True
    if len(cams) < MIN_RALLY_CAMS:
        min_cams, min_rally_cams = rally_thresholds(len(cams))
        print(
            f"warning: only {len(cams)} camera(s) in detections.csv; rally thresholds lowered to "
            f"{min_cams} per frame / {min_rally_cams} per rally (unvalidated)"
        )
    rallies = find_rallies(seen, fps)

    write_rallies(rallies, [(cams, seen[:, s:e].mean(1)) for s, e in rallies], sim / "rallies.csv", fps)

    play = sum(e - s for s, e in rallies)
    print(
        f"{sim.name}: {n_frames} frames ({n_frames / fps / 60:.1f} min) | dets {len(det)} "
        f"static {det.static.mean() * 100:.0f}% | static spots {len(spots)} | "
        f"rallies {len(rallies)} = {play / fps / 60:.1f} min ({100 * play / n_frames:.0f}%) "
        f"median {np.median([e - s for s, e in rallies]) / fps if rallies else 0:.1f}s"
    )
    for c in cams:
        m = det.camera_id == c
        print(
            f"  cam{c}: dets {m.sum():6d} static {det[m].static.mean() * 100:5.1f}%  "
            f"spots {(spots.camera_id == c).sum()}"
        )


if __name__ == "__main__":
    main()
