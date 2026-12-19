"""Where a crop run misses the moving ball (CPU only, no detector).

Replays a crops_rr / crops_seeded run from its own detections.csv: fake detectors answer each crop
and full frame with the detections the run recorded there, so the strategy's tracks, seeds and
round-robin turns come out as they were live. Every moving-ball reference detection near a labelled
bounce that the live run did not keep is then put in one bucket, from what was searched on that camera
and frame:

  full, not detected          the camera got a full frame and the ball was not found
  track crop, not detected    the ball was inside a crop of the camera's own track
  seed crop, not detected     the ball was inside a seed crop
  tracking, crop near ball    the camera tracked something; its crops missed the ball by < 1 crop
  tracking another object     the camera tracked something >= 1 crop away from the ball
  seeds off the ball          the camera got seed crops, none on the ball (tri / ray)
  seeds over budget           the seeder had seeds for it, but the set's seed budget ran out
  others tracking, no seed    other cameras tracked something, the seeder gave this camera nothing
  no camera tracking          no other camera tracked anything to seed from

  python -m linecaller.tools.miss_split sd_r1 [sd_r2 ...] [--take 10-58-29]
"""

import argparse
import json
from collections import Counter

import numpy as np
import pandas as pd

from linecaller.core import eval_labels as el
from linecaller.core import schema
from linecaller.core.camera_pose import load_poses
from linecaller.core.timebase import scale_window, take_fps
from linecaller.paths import REPO_ROOT as ROOT
from linecaller.speed.seeding import Seeder
from linecaller.speed.strategies import CropsRoundRobin, CropsSeeded
from linecaller.tools.speed_bench import KEPT_TOL_PX, KEPT_WINDOW, SESSION, moving_reference

W, H = 1280, 720
BUCKETS = (
    "full, not detected", "track crop, not detected", "seed crop, not detected",
    "tracking, crop near ball", "tracking another object", "seeds off the ball (tri)",
    "seeds off the ball (ray)", "seeds over budget", "others tracking, no seed", "no camera tracking",
)


class _Img:
    """Stands in for a camera frame: slicing it gives the crop's position, not pixels."""

    shape = (H, W)

    def __init__(self, cam):
        self.cam = cam

    def __getitem__(self, key):
        ys, xs = key
        return (self.cam, xs.start, ys.start)


class _Replay:
    """Fake detector: the recorded detections of (camera, frame) inside the image asked about."""

    def __init__(self, by, crop):
        self.by, self.crop, self.f = by, crop, 0

    def detect(self, images):
        out = []
        for im in images:
            pts = self.by.get((im.cam if isinstance(im, _Img) else im[0], self.f), [])
            if isinstance(im, _Img):
                out.append(list(pts))
                continue
            _, x0, y0 = im
            out.append([(x - x0, y - y0, c) for x, y, c in pts
                        if x0 <= x < x0 + self.crop and y0 <= y < y0 + self.crop])
        return out


def replay(dets: pd.DataFrame, params: dict, poses, cams, n_sets):
    """Re-run the strategy on recorded detections. Returns (per-set log, replayed detections).

    log[f][c] = {"full": bool, "track": [centres], "seed": [centres], "seeds_all": [(x, y, kind)],
                 "others": bool} as the strategy planned that set before detecting."""
    d = dets[dets.kind == "det"]
    by = {k: list(zip(g.cx, g.cy, g.conf)) for k, g in d.groupby(["camera_id", "frame"])}
    crop = params["crop"]
    fake = _Replay(by, crop)
    kw = dict(crop=crop, reacquire_every=params["reacquire_every"], full_per_set=params["full_per_set"],
              start_conf=params.get("track_start_conf", 0.0))
    seeded = "max_seed_total" in params
    if seeded:
        seeder = Seeder(poses, crop=crop, max_crops=params["max_seed_crops"])
        strat = CropsSeeded(fake, fake, seeder, max_seed_total=params["max_seed_total"],
                            seed_tracked=params["seed_tracked"], **kw)
    else:
        seeder, strat = None, CropsRoundRobin(fake, fake, **kw)
    planned = {}
    if seeder is not None:
        plan0 = seeder.plan

        def plan(obs, targets):
            out = plan0(obs, targets)
            planned.update(out)
            return out

        seeder.plan = plan
    log, rows = [], []
    for f in range(n_sets):
        fake.f = f
        planned.clear()
        track = {c: strat._t(c).crop_centres(f, strat.max_tracks) for c in cams}
        out = strat.step(f, {c: _Img(c) for c in cams})
        plan = getattr(strat, "_plan", {})
        log.append({c: {"full": c in strat.last_full_cams, "track": track[c],
                        "seed": plan.get(c, []) if not track[c] or params.get("seed_tracked") else [],
                        "seeds_all": planned.get(c, []),
                        "others": any(track[k] for k in cams if k != c)} for c in cams})
        rows += [(c, f, x, y) for c in out for x, y, _ in out[c]]
    return log, pd.DataFrame(rows, columns=["camera_id", "frame", "cx", "cy"]), strat.stats()


def _inside(x, y, centres, crop):
    from linecaller.speed.crops import crop_box

    for cx, cy in centres:
        x0, y0 = crop_box(cx, cy, crop, W, H)
        if x0 <= x < x0 + crop and y0 <= y < y0 + crop:
            return True
    return False


def bucket(s: dict, x: float, y: float, crop: int) -> str:
    """The bucket of one missed reference detection at (x, y), from its camera's log entry s."""
    if s["full"]:
        return "full, not detected"
    if _inside(x, y, s["track"], crop):
        return "track crop, not detected"
    if _inside(x, y, s["seed"], crop):
        return "seed crop, not detected"
    if s["track"]:
        near = min(np.hypot(x - cx, y - cy) for cx, cy in s["track"]) < crop
        return "tracking, crop near ball" if near else "tracking another object"
    if s["seed"]:
        return f"seeds off the ball ({s['seeds_all'][0][2] if s['seeds_all'] else 'tri'})"
    if s["seeds_all"]:
        return "seeds over budget"
    return "others tracking, no seed" if s["others"] else "no camera tracking"


def split(name: str, take: str, tol_px: float = KEPT_TOL_PX):
    tdir = ROOT / "recordings" / SESSION / take
    rdir = tdir / "analysis" / "bench" / name
    timing = json.loads((rdir / "timing.json").read_text())
    params = timing["params"]
    fps = take_fps(tdir)
    full = schema.read_detections(tdir / "analysis" / "detections.csv")
    cams = params.get("cams") or sorted(int(p.name.split("_")[1]) for p in tdir.glob("camera_*.mp4"))
    full = full[full.camera_id.isin(cams)]
    live = schema.read_detections(rdir / "detections.csv")
    log, _, stats = replay(live, params, load_poses(ROOT / "calibration" / SESSION), cams, timing["sets"])
    bounces = [lb["frame"] for lb in el.load_labels(el.DEFAULT_PATH)
               if lb["session"] == SESSION and lb["take"] == take]
    win = scale_window(KEPT_WINDOW, fps)
    ref = moving_reference(full, fps)
    near = np.zeros(len(ref), bool)
    for b in bounces:
        near |= ((ref.frame >= b - win) & (ref.frame <= b + win)).to_numpy()
    ref = ref[near]
    # misses are the live run's (exactly what score counts); the replay only says why
    got = {k: g[["cx", "cy"]].to_numpy() for k, g in live[live.kind == "det"].groupby(["camera_id", "frame"])}
    counts, per_cam = Counter(), Counter()
    for c, f, x, y in ref[["camera_id", "frame", "cx", "cy"]].itertuples(index=False):
        pts = got.get((c, f))
        if pts is not None and (((pts - (x, y)) ** 2).sum(axis=1) <= tol_px**2).any():
            continue
        b = bucket(log[f][c], x, y, params["crop"])
        counts[b] += 1
        per_cam[(b, c)] += 1
    check = {k: (stats.get(k), timing.get(k)) for k in ("full_images", "crop_images", "seed_crops")}
    return counts, per_cam, len(ref), cams, check


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("names", nargs="+")
    ap.add_argument("--take", default="10-58-29")
    a = ap.parse_args(argv)
    for name in a.names:
        counts, per_cam, n, cams, check = split(name, a.take)
        missed = sum(counts.values())
        print(f"## {name} ({a.take}): {missed} of {n} moving detections missed ({100 * missed / n:.1f}%)")
        print(f"replay check (replayed, live): {check}")  # the replay drifts slightly from live
        print("| bucket | missed | % of missed | " + " | ".join(f"cam {c}" for c in cams) + " |")
        for b in BUCKETS:
            if counts[b]:
                print(f"| {b} | {counts[b]} | {100 * counts[b] / missed:.1f}% | "
                      + " | ".join(str(per_cam[(b, c)]) for c in cams) + " |")
        print()


if __name__ == "__main__":
    main()
