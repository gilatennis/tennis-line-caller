"""Offline gate for cross-camera crop seeding (CPU only).

For every moving-ball detection on a frame where at least one other camera also has a moving
detection, seed that camera from the others (Seeder) and ask: does any seed crop contain the
detection? Reports coverage per camera, split by seed kind, for all rows and near labelled bounces.

  python -m linecaller.tools.seed_check 10-58-29 [--crop 384] [--max-crops 3]
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from linecaller.core import eval_labels as el
from linecaller.core import schema
from linecaller.core.camera_pose import load_poses
from linecaller.core.timebase import scale_window, take_fps
from linecaller.paths import REPO_ROOT as ROOT
from linecaller.speed.crops import crop_box
from linecaller.speed.seeding import Seeder
from linecaller.tools.speed_bench import KEPT_WINDOW, SESSION, moving_reference

W, H = 1280, 720
MIN_ROWS = 50
GATE = {"tri": 0.95, "ray": 0.85}


def coverage(moving: pd.DataFrame, poses, crop: int = 384, max_crops: int = 3, frames=None,
             exclude=()) -> pd.DataFrame:
    """One row per (camera, frame) moving detection that has another camera's moving detection on
    the same frame: camera_id, frame, cx, cy, kind ("tri" | "ray" | "none"), n_seeds, covered."""
    seeder = Seeder(poses, crop=crop, max_crops=max_crops)
    df = moving if frames is None else moving[moving.frame.isin(frames)]
    df = df[df.camera_id.isin(poses)]
    rows = []
    for f, g in df.groupby("frame"):
        obs = {c: list(zip(gc.cx, gc.cy)) for c, gc in g.groupby("camera_id") if c not in exclude}
        for c, gc in g.groupby("camera_id"):
            others = {k: v for k, v in obs.items() if k != c}
            if not others or c in exclude:
                continue
            seeds = seeder.seeds(others, c)
            kind = seeds[0][2] if seeds else "none"
            boxes = [crop_box(sx, sy, crop, W, H) for sx, sy, _ in seeds]
            for x, y in zip(gc.cx, gc.cy):
                hit = any(x0 <= x < x0 + crop and y0 <= y < y0 + crop for x0, y0 in boxes)
                rows.append({"camera_id": c, "frame": f, "cx": x, "cy": y, "kind": kind,
                             "n_seeds": len(seeds), "covered": hit})
    return pd.DataFrame(rows, columns=["camera_id", "frame", "cx", "cy", "kind", "n_seeds", "covered"])


def _pct(s):
    return f"{100 * s.mean():.1f}% ({int(s.sum())}/{len(s)})" if len(s) else "n/a"


def report(cov: pd.DataFrame, title: str) -> tuple[list[str], bool]:
    lines = [f"## {title}", "", "| cam | rows | tri covered | ray covered | none | median seeds | gate |",
             "|---|---|---|---|---|---|---|"]
    ok_all = True
    for c, g in list(cov.groupby("camera_id")) + [("all", cov)]:
        tri, ray = g[g.kind == "tri"].covered, g[g.kind == "ray"].covered
        med = float(np.median(g.n_seeds)) if len(g) else 0.0
        if c == "all" or len(g) < MIN_ROWS:
            gate = "–"
        else:
            ok = ((not len(tri) or tri.mean() >= GATE["tri"]) and (not len(ray) or ray.mean() >= GATE["ray"])
                  and med <= 3)
            ok_all &= ok
            gate = "pass" if ok else "FAIL"
        lines.append(f"| {c} | {len(g)} | {_pct(tri)} | {_pct(ray)} | {int((g.kind == 'none').sum())} "
                     f"| {med:g} | {gate} |")
    return lines + [""], ok_all


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("take")
    ap.add_argument("--crop", type=int, default=384)
    ap.add_argument("--max-crops", type=int, default=3)
    ap.add_argument("--exclude", type=int, nargs="*", default=[], help="cameras left out of seeding")
    ap.add_argument("--out", default=str(ROOT / "eval" / "bench" / "seed_check.md"))
    a = ap.parse_args(argv)
    tdir = ROOT / "recordings" / SESSION / a.take
    fps = take_fps(tdir)
    full = schema.read_detections(tdir / "analysis" / "detections.csv")
    moving = moving_reference(full, fps)
    poses = load_poses(ROOT / "calibration" / SESSION)
    labels = [lb["frame"] for lb in el.load_labels(el.DEFAULT_PATH)
              if lb["session"] == SESSION and lb["take"] == a.take]
    win = scale_window(KEPT_WINDOW, fps)
    near = {f for b in labels for f in range(int(np.floor(b - win)), int(np.ceil(b + win)) + 1)}
    cov = coverage(moving, poses, a.crop, a.max_crops, exclude=set(a.exclude))
    lines = [f"# Seed coverage: {SESSION}/{a.take} (crop {a.crop}, max crops {a.max_crops}"
             + (f", excluded {a.exclude}" if a.exclude else "") + ")", "",
             "Poses (f, centre x h z, plane median px): "
             + "; ".join(f"{c}: {p.f:.0f}, {np.round(p.centre, 2).tolist()}, {p.plane_rms_px:.1f}"
                         for c, p in poses.items()), ""]
    near_lines, ok = report(cov[cov.frame.isin(near)], f"Near labelled bounces (±{win:g} frames) — Gate C")
    all_lines, _ = report(cov, "All moving detections")
    lines += near_lines + all_lines + [f"Gate C: {'PASS' if ok else 'FAIL'}"]
    txt = "\n".join(lines) + "\n"
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(txt)
    print(txt)


if __name__ == "__main__":
    main()
