"""Per-camera 2D bounce detection.

Ball detections from one camera are linked into tracks with a constant-velocity
Kalman filter, then bounces are found as down->up flips of image y (image y
grows downward, so a bounce is a local MAXIMUM of v) with sub-frame timing from
the intersection of parabolas fitted either side of the flip.

Does not depend on court.py or calibration.py; uses timebase to scale its settings for
the take's fps.
"""
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
import pandas as pd

from linecaller.core.timebase import TUNED_FPS, scale_accel, scale_count, scale_rate

# Tuned on 2026-09-15/10-58-29 (30 fps), then frozen. Per-frame values are
# converted to the take's frame rate by timebase (see _params).
MEAS_SIGMA = 2.0      # px, detection noise
ACC_SIGMA_U = 3.0     # px/frame², process noise (white acceleration), u
ACC_SIGMA_V = 6.0     # px/frame², process noise, v
GATE_CHI2 = 16.0      # Mahalanobis d² gate for linking
MAX_GAP = 3           # frames a track may go unmatched before it ends
MIN_TRACK = 5         # points; shorter tracks are dropped
VY_MIN = 1.5          # px/frame, vertical speed needed either side of a flip
NIS_BREAK = 9.0       # NIS below this at the flip -> "weak_break"
FIT_POINTS = 6        # points per side for the sub-frame parabola fits

INIT_VEL_SIGMA = 40.0          # px/frame, prior on velocity of a new track
BOUNCE_RHOS = (0.4, 0.6, 0.8)  # restitution hypotheses for the bounce gate
JOIN_RADIUS = 60.0             # px, max end->start distance to join at a bounce

_F = np.array([[1, 0, 1, 0],
               [0, 1, 0, 1],
               [0, 0, 1, 0],
               [0, 0, 0, 1]], dtype=float)
_H = np.array([[1, 0, 0, 0],
               [0, 1, 0, 0]], dtype=float)
_R = np.eye(2) * MEAS_SIGMA ** 2


def _process_noise(fps=TUNED_FPS):
    q = np.zeros((4, 4))
    for pos, vel, sigma in ((0, 2, ACC_SIGMA_U), (1, 3, ACC_SIGMA_V)):
        s2 = scale_accel(sigma, fps) ** 2
        q[pos, pos] = s2 / 4
        q[pos, vel] = q[vel, pos] = s2 / 2
        q[vel, vel] = s2
    return q


@dataclass(frozen=True)
class _Params:
    """The frame-based settings above, converted to one frame rate."""
    Q: np.ndarray
    init_vel_sigma: float
    vy_min: float
    max_gap: int
    min_track: int
    fit_points: int
    d: int      # point offset for the in/out speed either side of a flip (2 at 30 fps)
    dv_k: int   # points for a track's start/end vertical speed (3 at 30 fps)


@lru_cache(maxsize=None)
def _params(fps=TUNED_FPS):
    return _Params(Q=_process_noise(fps),
                   init_vel_sigma=scale_rate(INIT_VEL_SIGMA, fps),
                   vy_min=scale_rate(VY_MIN, fps),
                   max_gap=scale_count(MAX_GAP, fps),
                   min_track=scale_count(MIN_TRACK, fps),
                   fit_points=scale_count(FIT_POINTS, fps),
                   d=scale_count(2, fps),
                   dv_k=scale_count(3, fps))


@dataclass
class Bounce2D:
    camera_id: int
    t: float          # sub-frame time, in frames
    u: float
    v: float
    strength: float   # velocity in - velocity out, px/frame
    flags: list[str] = field(default_factory=list)


class _Track:
    def __init__(self, frame, u, v, prm):
        self.prm = prm
        self.x = np.array([u, v, 0.0, 0.0])
        self.P = np.diag([MEAS_SIGMA ** 2, MEAS_SIGMA ** 2,
                          prm.init_vel_sigma ** 2, prm.init_vel_sigma ** 2])
        self.last = frame
        self.points = [(frame, u, v, 0.0)]

    def predict(self, frame, x=None):
        """Predicted (state, covariance) at `frame`, from state x (default: own)."""
        x = self.x if x is None else x
        P = self.P
        for _ in range(int(frame - self.last)):
            x = _F @ x
            P = _F @ P @ _F.T + self.prm.Q
        return x, P

    @staticmethod
    def gate(xp, Pp, z):
        y = z - _H @ xp
        S = _H @ Pp @ _H.T + _R
        return float(y @ np.linalg.solve(S, y)), y, S

    def update(self, frame, z, xp, Pp, nis):
        _, y, S = self.gate(xp, Pp, z)
        K = Pp @ _H.T @ np.linalg.inv(S)
        self.x = xp + K @ y
        self.P = (np.eye(4) - K @ _H) @ Pp
        self.last = frame
        self.points.append((frame, float(z[0]), float(z[1]), nis))


class TrackLinker:
    """Frame-by-frame track linker (the Kalman loop of link_tracks), usable live.

    feed() one frame of detections at a time, in frame order; snapshot() gives the
    junction-joined tracks so far; close() gives link_tracks' result.
    """

    def __init__(self, fps: float = TUNED_FPS):
        self.prm = _params(fps)
        self.active: list[_Track] = []
        self.done: list[_Track] = []

    def feed(self, frame, zs):
        zs = np.asarray(zs, dtype=float).reshape(-1, 2)
        # End tracks unmatched for more than MAX_GAP frames.
        still = []
        for tr in self.active:
            (self.done if frame - tr.last - 1 > self.prm.max_gap else still).append(tr)
        self.active = still

        preds = [tr.predict(frame) for tr in self.active]

        # Normal gate, greedy by d².
        pairs = []
        for ti, (xp, Pp) in enumerate(preds):
            for di, z in enumerate(zs):
                d2, _, _ = _Track.gate(xp, Pp, z)
                if d2 < GATE_CHI2:
                    pairs.append((d2, ti, di))
        pairs.sort()
        used_t, used_d = set(), set()
        for d2, ti, di in pairs:
            if ti in used_t or di in used_d:
                continue
            used_t.add(ti)
            used_d.add(di)
            xp, Pp = preds[ti]
            self.active[ti].update(frame, zs[di], xp, Pp, d2)

        # Bounce hypothesis for downward-moving tracks left unmatched.
        pairs = []
        for ti, tr in enumerate(self.active):
            if ti in used_t or tr.x[3] <= self.prm.vy_min:
                continue
            for rho in BOUNCE_RHOS:
                xh = tr.x.copy()
                xh[3] = -rho * tr.x[3]
                xp, Pp = tr.predict(frame, xh)
                for di, z in enumerate(zs):
                    if di in used_d:
                        continue
                    d2, _, _ = _Track.gate(xp, Pp, z)
                    if d2 < GATE_CHI2:
                        pairs.append((d2, ti, di, xp, Pp))
        pairs.sort(key=lambda p: p[0])
        for d2, ti, di, xp, Pp in pairs:
            if ti in used_t or di in used_d:
                continue
            used_t.add(ti)
            used_d.add(di)
            self.active[ti].update(frame, zs[di], xp, Pp, np.inf)

        # Unmatched detections start new tracks.
        for di, z in enumerate(zs):
            if di not in used_d:
                self.active.append(_Track(frame, float(z[0]), float(z[1]), self.prm))

    def snapshot(self) -> list[np.ndarray]:
        return _join_junctions([np.array(tr.points, dtype=float)
                                for tr in self.done + self.active], self.prm)

    def close(self) -> list[np.ndarray]:
        out = [a for a in self.snapshot() if len(a) >= self.prm.min_track]
        out.sort(key=lambda a: a[0, 0])
        return out


def link_tracks(dets: pd.DataFrame, fps: float = TUNED_FPS) -> list[np.ndarray]:
    """Link one camera's detections (columns frame, cx, cy) into tracks.

    Returns (N,4) arrays of (frame, u, v, nis), sorted by frame.
    """
    if dets is None or len(dets) == 0:
        return []
    df = dets[["frame", "cx", "cy"]].astype(float).sort_values("frame", kind="stable")
    linker = TrackLinker(fps)
    for frame, grp in df.groupby("frame", sort=True):
        linker.feed(frame, grp[["cx", "cy"]].to_numpy())
    return linker.close()


def _end_dv(a, n=3):
    """Measured vertical velocity over the last (up to) n points."""
    k = min(n, len(a))
    return (a[-1, 2] - a[-k, 2]) / (a[-1, 0] - a[-k, 0])


def _start_dv(a, n=3):
    """Measured vertical velocity over the first (up to) n points."""
    k = min(n, len(a))
    return (a[k - 1, 2] - a[0, 2]) / (a[k - 1, 0] - a[0, 0])


def _join_junctions(tracks: list[np.ndarray], prm=None) -> list[np.ndarray]:
    """Join a track that ends moving down to one that starts moving up within
    MAX_GAP+1 frames and JOIN_RADIUS px (a bounce the filter could not follow).
    Greedy by distance, one join per end/start; the first joined point gets
    nis = inf."""
    prm = prm or _params()
    tracks = [a for a in tracks if len(a) > 0]
    ends = [i for i, a in enumerate(tracks) if len(a) >= 2 and _end_dv(a, prm.dv_k) > prm.vy_min]
    starts = [j for j, a in enumerate(tracks)
              if len(a) >= 2 and _start_dv(a, prm.dv_k) < -prm.vy_min]
    pairs = []
    for i in ends:
        a = tracks[i]
        for j in starts:
            if i == j:
                continue
            b = tracks[j]
            gap = b[0, 0] - a[-1, 0]
            if not (0 < gap <= prm.max_gap + 1):
                continue
            dist = float(np.hypot(*(b[0, 1:3] - a[-1, 1:3])))
            if dist < JOIN_RADIUS:
                pairs.append((dist, i, j))
    pairs.sort()
    nxt, has_prev = {}, set()
    for _, i, j in pairs:
        if i in nxt or j in has_prev:
            continue
        nxt[i] = j
        has_prev.add(j)
    out = []
    for i in range(len(tracks)):
        if i in has_prev:
            continue
        parts, k = [tracks[i]], i
        while k in nxt:
            k = nxt[k]
            b = tracks[k].copy()
            b[0, 3] = np.inf
            parts.append(b)
        out.append(np.vstack(parts))
    return out


def _intersect(cb, ca, lo, hi):
    """Real roots of (cb - ca) polynomial within [lo, hi]; the one nearest the
    middle, or None."""
    diff = np.polysub(cb, ca)
    diff = np.trim_zeros(diff, "f")
    if len(diff) == 0:
        return None
    roots = np.roots(diff) if len(diff) > 1 else np.array([])
    real = [r.real for r in roots if abs(r.imag) < 1e-9 and lo <= r.real <= hi]
    if not real:
        return None
    mid = 0.5 * (lo + hi)
    return min(real, key=lambda r: abs(r - mid))


def detect_bounces(track: np.ndarray, camera_id: int, fps: float = TUNED_FPS) -> list[Bounce2D]:
    """Find down->up flips of image y along one track (N,4: frame, u, v, nis)."""
    return [b for _, b in _detect_bounces_at(track, camera_id, fps)]


def _detect_bounces_at(track, camera_id, fps=TUNED_FPS):
    """detect_bounces, each bounce paired with its flip index in the track."""
    prm = _params(fps)
    d, fp = prm.d, prm.fit_points
    track = np.asarray(track, dtype=float)
    n = len(track)
    if n < 2 * d + 1:
        return []
    f, u, v, nis = track[:, 0], track[:, 1], track[:, 2], track[:, 3]
    out = []
    for i in range(d, n - d):
        if not (v[i] >= v[i - 1] and v[i] >= v[i + 1]):
            continue
        vel_in = (v[i] - v[i - d]) / (f[i] - f[i - d])
        vel_out = (v[i + d] - v[i]) / (f[i + d] - f[i])
        if not (vel_in > prm.vy_min and vel_out < -prm.vy_min):
            continue
        flags = []
        if max(nis[i], nis[i + 1]) < NIS_BREAK:
            flags.append("weak_break")

        fi = f[i]
        bi = slice(max(0, i - fp), i)
        ai = slice(i + 1, min(n, i + 1 + fp))
        t_star = None
        if (bi.stop - bi.start) >= 3 and (ai.stop - ai.start) >= 3:
            tb, ta = f[bi] - fi, f[ai] - fi   # centred on the flip frame
            cb = np.polyfit(tb, v[bi], 2)
            ca = np.polyfit(ta, v[ai], 2)
            root = _intersect(cb, ca, -1.0, 1.0)
            if root is not None:
                t_star = fi + root
                lu = np.polyfit(tb, u[bi], 1)
                bu = float(np.polyval(lu, root))
                bv = float(np.polyval(cb, root))
        if t_star is None:
            t_star, bu, bv = fi, u[i], v[i]
            flags.append("coarse_timing")
        out.append((i, Bounce2D(camera_id, float(t_star), float(bu), float(bv),
                                float(vel_in - vel_out), flags)))
    return out


def final_bounces(tracks: list[np.ndarray], camera_id: int, now: float,
                  fps: float = TUNED_FPS) -> list[Bounce2D]:
    """Bounces of live tracks (TrackLinker.snapshot) that can no longer change.

    A bounce at flip index i is final once its track has fit_points points after i
    (the batch fit uses no more), or the track has ended: no detection for longer than
    a junction join can bridge (max_gap + 1 frames) plus the dv_k points a joined
    track's start needs.
    """
    prm = _params(fps)
    out = []
    for tr in tracks:
        if len(tr) < prm.min_track:
            continue
        ended = now - tr[-1, 0] > prm.max_gap + 1 + prm.dv_k
        for i, b in _detect_bounces_at(tr, camera_id, fps):
            if ended or len(tr) - 1 - i >= prm.fit_points:
                out.append(b)
    out.sort(key=lambda b: b.t)
    return out


def detect_camera_bounces(mov: pd.DataFrame, rallies: pd.DataFrame,
                          camera_id: int, fps: float = TUNED_FPS) -> list[Bounce2D]:
    """Link and detect bounces for one camera within each rally [start, end)."""
    if mov is None or len(mov) == 0 or rallies is None or len(rallies) == 0:
        return []
    cam = mov[mov["camera_id"].astype(int) == int(camera_id)]
    if len(cam) == 0:
        return []
    frames = cam["frame"].astype(float)
    out = []
    for start, end in zip(rallies["start"], rallies["end"]):
        dets = cam[(frames >= start) & (frames < end)]
        for tr in link_tracks(dets, fps):
            out.extend(detect_bounces(tr, camera_id, fps))
    out.sort(key=lambda b: b.t)
    return out
