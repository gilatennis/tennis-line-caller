"""Combine per-camera 2D bounces into court-coordinate in/out calls.

Bounces within a few frames of each other on cameras of one court half are
grouped, projected to court metres with each camera's calibration, combined by
weighted median, and called IN/OUT against the court for the match mode (singles by default).
"""

import itertools
import math
from dataclasses import dataclass

import numpy as np

from linecaller.core import court, rig
from linecaller.core.calibration import image_to_court, weight_of
from linecaller.core.timebase import TUNED_FPS, scale_window

NEAR_NET_Z = 2.0
SUSPECT_OUTSIDE = 3.0
SUSPECT_SPREAD = 3.0
REJECT_FLAGS = ("suspect_hit",)  # events with these flags are not announced as bounces
# Ground check for single-camera events: the largest gap (m) allowed between the bounce camera's
# ground projection and another same-half camera's, in a shared frame near the bounce. A ball in
# the air projects to different ground points from different cameras. None: measure, never reject.
GROUND_GAP_MAX = None
GROUND_WINDOW = 5  # frames either side of the bounce (tuned at 30 fps; converted by timebase)
# Air votes: a ball on the ground never appears above a camera's horizon. A single-camera event is
# rejected when at least AIR_VOTES_MIN other same-half cameras see the ball within AIR_WINDOW frames
# of the bounce, and only above their horizon. None: count votes, never reject.
# Picked on 2026-09-15/10-58-29 labels (+-1 frame, 1 vote: 14/18 false bounces out, 0/58 real).
AIR_VOTES_MIN = 1
AIR_WINDOW = 1  # frames (tuned at 30 fps; converted by timebase)


@dataclass
class BounceCall:
    event: int
    rally: int
    t: float
    half: str
    cams: list
    per_cam_xz: dict
    x: float
    z: float
    spread: float
    agree_min_spread: float
    agree_offset: float
    signed_distance: float
    call: str
    flags: list
    mode: str = "singles"
    rejected: str = ""  # why the event is not announced (a REJECT_FLAGS flag or "air_ball"), "" if kept
    ground_gap: float = math.nan  # single-camera events: best agreement with another camera (m)
    ground_n: int = 0  # other cameras that shared a frame with the bounce camera
    ground_air: int = 0  # other cameras that saw the ball only above their horizon near the bounce


def group_bounces(bounces, window=4.0):
    groups = []
    for half in ("near", "far"):
        bs = sorted((b for b in bounces if rig.half_of_camera(b.camera_id) == half), key=lambda b: b.t)
        cur = []
        for b in bs:
            if cur and b.t - cur[-1].t > window:
                groups.append(cur)
                cur = []
            cur.append(b)
        if cur:
            groups.append(cur)
    out = []
    for g in groups:
        best = {}
        for b in g:
            if b.camera_id not in best or b.strength > best[b.camera_id].strength:
                best[b.camera_id] = b
        out.append(sorted(best.values(), key=lambda b: b.camera_id))
    return out


def _wmedian(vals, weights):
    order = np.argsort(vals, kind="stable")
    v = np.asarray(vals, float)[order]
    w = np.asarray(weights, float)[order]
    half = w.sum() / 2.0
    cum = np.cumsum(w)
    i = int(np.argmax(cum >= half - 1e-9))
    if math.isclose(cum[i], half, rel_tol=0, abs_tol=1e-9) and i + 1 < len(v):
        return float((v[i] + v[i + 1]) / 2.0)
    return float(v[i])


def _project(cal, u, v):
    return image_to_court(cal, np.array([[u, v]], float))[0]


def combine(group, cals):
    per, wts = {}, {}
    for b in group:
        cal = cals.get(b.camera_id)
        if cal is None:
            continue
        xz = _project(cal, b.u, b.v)
        if not np.all(np.isfinite(xz)):
            continue
        per[b.camera_id] = (float(xz[0]), float(xz[1]))
        wts[b.camera_id] = weight_of(cal)
    if not per:
        return math.nan, math.nan, math.nan, {}
    ids = list(per)
    x = _wmedian([per[c][0] for c in ids], [wts[c] for c in ids])
    z = _wmedian([per[c][1] for c in ids], [wts[c] for c in ids])
    spread = max((math.dist(per[a], per[b]) for a, b in itertools.combinations(ids, 2)), default=0.0)
    return x, z, float(spread), per


def agreement(mov, cams, cals, t, window=5):
    sub = mov[mov["camera_id"].isin(cams)]
    best = (math.nan, math.nan)
    for f in range(math.ceil(t - window), math.floor(t + window) + 1):
        pts = {}
        rows = sub[sub["frame"] == f]
        for c in cams:
            cal = cals.get(c)
            r = rows[rows["camera_id"] == c]
            if cal is None or r.empty:
                continue
            xz = image_to_court(cal, r[["cx", "cy"]].to_numpy(float))
            xz = xz[np.all(np.isfinite(xz), axis=1)]
            if len(xz):
                pts[c] = xz
        if len(pts) < len(cams) or len(pts) < 2:
            continue  # every contributing camera must have a detection
        # one detection per camera, chosen to minimise the largest pairwise gap
        s = min(
            max(float(np.linalg.norm(p - q)) for p, q in itertools.combinations(choice, 2))
            for choice in itertools.product(*(pts[c] for c in cams))
        )
        if math.isnan(best[0]) or s < best[0]:
            best = (s, f - t)
    return best


def ground_check(mov, cam, cals, t, window=GROUND_WINDOW):
    """Is a bounce seen by camera cam alone on the ground? Compare with the other same-half cameras.

    Returns (gap, n): the smallest agreement spread between cam and any one other calibrated
    same-half camera over frames t +- window (NaN if none shares a frame with cam), and how many
    such cameras there were.
    """
    half = rig.half_of_camera(cam)
    gaps = []
    for o in sorted(cals):
        if o == cam or rig.half_of_camera(o) != half:
            continue
        s, _ = agreement(mov, [cam, o], cals, t, window)
        if not math.isnan(s):
            gaps.append(s)
    return (min(gaps) if gaps else math.nan), len(gaps)


def air_votes(mov, cam, cals, t, window=AIR_WINDOW):
    """Other calibrated same-half cameras whose detections within t +- window all lie above their
    horizon (no ground point there), so the ball they see is in the air."""
    half = rig.half_of_camera(cam)
    near = mov[(mov["frame"] >= t - window) & (mov["frame"] <= t + window)]
    votes = 0
    for o in sorted(cals):
        if o == cam or rig.half_of_camera(o) != half:
            continue
        uv = near.loc[near["camera_id"] == o, ["cx", "cy"]].to_numpy(float)
        if len(uv) and np.all(np.isnan(image_to_court(cals[o], uv)[:, 0])):
            votes += 1
    return votes


def event_entries(bounces, cals, w_group):
    """Grouped events [(t, group, x, z, spread, per_cam_xz)], sorted by t; groups no camera projects are dropped."""
    entries = []
    for g in group_bounces(bounces, w_group):
        x, z, spread, per = combine(g, cals)
        if not per:
            continue
        entries.append((float(np.median([b.t for b in g if b.camera_id in per])), g, x, z, spread, per))
    entries.sort(key=lambda e: e[0])
    return entries


def judge_event(
    n,
    t,
    g,
    x,
    z,
    spread,
    per,
    mov,
    rally,
    rally_start,
    cals,
    mode="singles",
    ground_gap_max=GROUND_GAP_MAX,
    air_votes_min=AIR_VOTES_MIN,
    fps=TUNED_FPS,
):
    """One event's call. rally: id (-1 if none); rally_start: first event of its rally."""
    w_agree = scale_window(5, fps)
    w_ground, w_air = scale_window(GROUND_WINDOW, fps), scale_window(AIR_WINDOW, fps)
    cams = sorted(per)
    flags = []
    if len(cams) == 1:
        flags.append("single_camera")
    if rally_start:
        flags.append("rally_start")
    if abs(z) < NEAR_NET_Z:
        flags.append("near_net")
    sd = court.signed_distance(x, z, mode)
    if sd > SUSPECT_OUTSIDE or spread > SUSPECT_SPREAD:
        flags.append("suspect_hit")
    if any("rms_above_target" in cals[c].flags for c in cams):
        flags.append("calib_flagged")
    if any("coarse_timing" in b.flags for b in g if b.camera_id in per):
        flags.append("coarse_timing")
    ms, off = agreement(mov, cams, cals, t, w_agree)
    gap, gn = ground_check(mov, cams[0], cals, t, w_ground) if len(cams) == 1 else (math.nan, 0)
    air = air_votes(mov, cams[0], cals, t, w_air) if len(cams) == 1 else 0
    rejected = next((f for f in REJECT_FLAGS if f in flags), "")
    if not rejected and (
        (ground_gap_max is not None and gap > ground_gap_max) or (air_votes_min is not None and air >= air_votes_min)
    ):
        rejected = "air_ball"
    return BounceCall(
        event=n,
        rally=rally,
        t=float(t),
        half=rig.half_of_camera(cams[0]),
        cams=cams,
        per_cam_xz=per,
        x=x,
        z=z,
        spread=spread,
        agree_min_spread=ms,
        agree_offset=off,
        signed_distance=sd,
        call="IN" if court.is_in(x, z, mode) else "OUT",
        flags=flags,
        mode=mode,
        rejected=rejected,
        ground_gap=gap,
        ground_n=gn,
        ground_air=air,
    )


def judge(
    bounces,
    mov,
    rallies,
    cals,
    mode="singles",
    ground_gap_max=GROUND_GAP_MAX,
    air_votes_min=AIR_VOTES_MIN,
    fps=TUNED_FPS,
):
    """Frame windows below are tuned at 30 fps; timebase converts them to `fps`."""
    court.half_width(mode)  # validate mode up front
    calls, seen_rallies = [], set()
    for n, (t, g, x, z, spread, per) in enumerate(event_entries(bounces, cals, scale_window(4.0, fps)), 1):
        rally = -1
        for r in rallies.itertuples():
            if r.start <= t < r.end:
                rally = int(r.rally)
                break
        first = rally not in seen_rallies
        seen_rallies.add(rally)
        calls.append(
            judge_event(n, t, g, x, z, spread, per, mov, rally, first, cals, mode, ground_gap_max, air_votes_min, fps)
        )
    return calls
