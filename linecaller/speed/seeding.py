"""Seed crops for a camera from other cameras' ball positions.

Two consistent rays from different cameras locate the ball in 3D: project it
into the target camera ("tri"). If no pair is consistent, each single ray is
sampled over plausible ball heights inside the court box and its projection
into the target is covered by crops ("ray").
"""

import math

import numpy as np

Seed = tuple  # (x: float, y: float, kind: str)
RAY_SAMPLES = 50


def _closest(o1, d1, o2, d2):
    """Midpoint and gap of the closest approach of two rays; None if behind either origin."""
    w = o1 - o2
    b = d1 @ d2
    denom = 1.0 - b * b
    if denom < 1e-12:
        return None
    s = (b * (d2 @ w) - (d1 @ w)) / denom
    t = ((d2 @ w) - b * (d1 @ w)) / denom
    if s <= 0 or t <= 0:
        return None
    p1, p2 = o1 + s * d1, o2 + t * d2
    return 0.5 * (p1 + p2), float(np.linalg.norm(p1 - p2))


class Seeder:
    def __init__(self, poses, crop=384, max_crops=3, max_gap_m=0.5, min_angle_deg=5.0,
                 h_range=(0.0, 4.0), court_box=(8.0, 15.0)):
        self.poses = poses
        self.crop = crop
        self.max_crops = max_crops
        self.max_gap_m = max_gap_m
        self.min_cos = math.cos(math.radians(min_angle_deg))
        self.h_range = h_range
        self.court_box = court_box

    def _in_box(self, X):
        return (self.h_range[0] <= X[1] <= self.h_range[1]
                and abs(X[0]) <= self.court_box[0] and abs(X[2]) <= self.court_box[1])

    def _rays(self, obs):
        rays = []  # (camera, origin, direction), every usable observation, once per set
        for c, pts in obs.items():
            if c not in self.poses:
                continue
            P = np.array([p for p in pts if p is not None and np.isfinite(p).all()], float).reshape(-1, 2)
            if len(P):
                o, D = self.poses[c].rays(P)
                rays += [(c, o, d) for d in D if np.isfinite(d).all()]  # undistort can fail off the image
        return rays

    def _pairs(self, rays):
        out = []  # (camera i, camera j, midpoint or None when outside the court box)
        for i in range(len(rays)):
            for j in range(i + 1, len(rays)):
                (ci, oi, di), (cj, oj, dj) = rays[i], rays[j]
                if ci == cj or abs(di @ dj) > self.min_cos:
                    continue
                r = _closest(oi, di, oj, dj)
                if r is None or not r[1] <= self.max_gap_m:  # NaN gap fails too
                    continue
                out.append((ci, cj, r[0] if self._in_box(r[0]) else None))
        return out

    def plan(self, obs, cams) -> dict:
        """seeds() for several target cameras from one set of observations, each target ignoring its
        own: rays and triangulations are computed once."""
        rays = self._rays(obs)
        pairs = self._pairs(rays)
        out = {}
        for cam in cams:
            target = self.poses[cam]
            mine = [X for ci, cj, X in pairs if cam not in (ci, cj)]
            if mine:  # the ball is located; out of the box or out of view means no seed
                pts = [X for X in mine if X is not None]
                uv = target.project(np.array(pts)) if pts else np.empty((0, 2))
                out[cam] = self._merge([p for p in uv if np.isfinite(p).all()])
            else:
                out[cam] = self._along_rays([r for r in rays if r[0] != cam], target)
        return out

    def seeds(self, obs, cam) -> list:
        return self.plan(obs, [cam])[cam]

    def _merge(self, pts):
        if not pts:
            return []
        P = np.array(pts)
        close = np.linalg.norm(P[:, None] - P[None], axis=2) < self.crop / 2
        order = np.argsort(-close.sum(axis=1), kind="stable")
        out = []
        for k in order:
            if all(np.hypot(*(P[k] - np.array(o[:2]))) >= self.crop / 2 for o in out):
                out.append((float(P[k, 0]), float(P[k, 1]), "tri"))
            if len(out) == self.max_crops:
                break
        return out

    def _ray_span(self, o, d):
        lo, hi = 0.0, math.inf
        bounds = [(1, *self.h_range), (0, -self.court_box[0], self.court_box[0]),
                  (2, -self.court_box[1], self.court_box[1])]
        for axis, a, b in bounds:
            if abs(d[axis]) < 1e-12:
                if not a <= o[axis] <= b:
                    return None
                continue
            t1, t2 = sorted(((a - o[axis]) / d[axis], (b - o[axis]) / d[axis]))
            lo, hi = max(lo, t1), min(hi, t2)
        return (lo, hi) if hi > lo else None

    def _along_rays(self, rays, target):
        out = []
        step = 0.75 * self.crop
        for _, o, d in rays:
            span = self._ray_span(o, d)
            if span is None:
                continue
            ts = np.linspace(span[0], span[1], RAY_SAMPLES)
            uv = target.project(o + ts[:, None] * d)
            uv = uv[np.isfinite(uv).all(axis=1)]
            if not len(uv):
                continue
            seg = np.linalg.norm(np.diff(uv, axis=0), axis=1)
            arc = np.concatenate([[0.0], np.cumsum(seg)])
            n = max(1, math.ceil(arc[-1] / step))
            if n > self.max_crops:
                continue
            for s in (np.arange(n) + 0.5) * arc[-1] / n:
                out.append((float(np.interp(s, arc, uv[:, 0])), float(np.interp(s, arc, uv[:, 1])), "ray"))
        return out[: self.max_crops]
