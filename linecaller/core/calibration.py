"""Court-plane calibration: homography (court -> undistorted px) + radial distortion."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import least_squares

from linecaller.core import court

STAGE2_MIN_GAIN = 0.5  # keep k2+centre fit only if rms2 <= this * rms1
STAGE2_MAX_CENTER_SHIFT = 0.1  # ... and centre within this fraction of image width of c0


@dataclass
class PointObs:
    name: str  # KEY_POINTS key
    u: float
    v: float


@dataclass
class LineObs:
    line: str  # LINES key; click lies anywhere on that line
    u: float
    v: float


@dataclass
class CameraCalibration:
    camera_id: int
    image_size: tuple
    H: np.ndarray
    k1: float
    k2: float
    center: tuple
    rms_px: float
    residuals: list
    flags: list
    points: list
    lines: list


def _distort(uv, k1, k2, c, w):
    c = np.asarray(c, float)
    d = np.asarray(uv, float) - c
    r2 = np.sum(d * d, axis=1, keepdims=True) / w**2
    return c + d * (1 + k1 * r2 + k2 * r2**2)


def _undistort(uv, k1, k2, c, w, iters=20):
    c = np.asarray(c, float)
    d = np.asarray(uv, float) - c
    u = d.copy()
    for _ in range(iters):
        r2 = np.sum(u * u, axis=1, keepdims=True) / w**2
        u = d / (1 + k1 * r2 + k2 * r2**2)
    return c + u


def undistort(cal, uv):
    return _undistort(np.atleast_2d(uv), cal.k1, cal.k2, cal.center, cal.image_size[0])


def _in_model_range(d, k1, k2, w, size_h=None):
    """True where the distortion model is monotonic and the point is a sane distance from the image.

    d: (N,2) undistorted offsets from the centre (px). Past the monotonic limit
    (1 + 3 k1 r^2 + 5 k2 r^4 <= 0) the model folds far-off points back into the frame.
    """
    r2 = np.sum(d * d, axis=1) / w**2
    mono = 1 + 3 * k1 * r2 + 5 * k2 * r2**2 > 0
    half_diag = 0.5 * np.hypot(w, w * 9 / 16 if size_h is None else size_h)
    return mono & (np.sqrt(r2) * w <= 1.5 * half_diag)


def _project(H, k1, k2, c, w, xz, size_h=None):
    xz = np.atleast_2d(np.asarray(xz, float))
    p = np.column_stack([xz, np.ones(len(xz))]) @ H.T
    wv = p[:, 2]
    good = wv > 0
    out = np.full((len(xz), 2), np.nan)
    und = p[good, :2] / wv[good, None]
    dist = _distort(und, k1, k2, c, w)
    dist[~_in_model_range(und - np.asarray(c, float), k1, k2, w, size_h)] = np.nan
    out[good] = dist
    return out


def court_to_image(cal, xz):
    return _project(cal.H, cal.k1, cal.k2, cal.center, cal.image_size[0], xz, cal.image_size[1])


def image_to_court(cal, uv):
    und = undistort(cal, uv)
    Hi = np.linalg.inv(cal.H)
    # w of the homography at the court point = 1 / (Hi row 3 . (u,v,1)) up to scale of Hi
    p = np.column_stack([und, np.ones(len(und))]) @ Hi.T
    # H maps court->image with positive w; the image point has w>0 iff
    # (court_w) = p[:,2] has the same sign as the det-normalised inverse.
    # Recover w directly: for x = Hi y, y = H x / s with s = 1/p2 (since x3 = 1).
    # w_img(H x) = s where s * (Hi y)_3 = 1  =>  s = 1 / p[:,2]
    with np.errstate(divide="ignore", invalid="ignore"):
        s = 1.0 / p[:, 2]
        xz = p[:, :2] / p[:, 2:3]
    xz[~(s > 0)] = np.nan
    return xz


def weight_of(cal):
    return 0.3 if "rms_above_target" in cal.flags else 1.0


# ---------------------------------------------------------------- fitting


def _line_samples(name):
    a, b = court.LINES[name]
    t = np.linspace(0, 1, 200)[:, None]
    return np.array(a)[None] + t * (np.array(b) - np.array(a))[None]


def _dist_to_runs(p, poly):
    """Distance from p to a polyline given as list of contiguous (M,2) runs."""
    best = np.inf
    for run in poly:
        if len(run) == 1:
            best = min(best, float(np.linalg.norm(p - run[0])))
            continue
        a, b = run[:-1], run[1:]
        ab = b - a
        L2 = np.maximum(np.sum(ab * ab, axis=1), 1e-12)
        t = np.clip(np.sum((p - a) * ab, axis=1) / L2, 0, 1)
        proj = a + t[:, None] * ab
        best = min(best, float(np.min(np.linalg.norm(proj - p, axis=1))))
    return best


_PENALTY = 1000.0


def _residual_parts(H, k1, k2, c, size, points, lines, line_cache):
    w = size[0]
    out = []  # per point: 2 comps; per line: 1 comp
    if points:
        xz = np.array([court.KEY_POINTS[p.name] for p in points])
        proj = _project(H, k1, k2, c, w, xz, size[1])
        obs = np.array([[p.u, p.v] for p in points])
        d = proj - obs
        d[np.isnan(d)] = _PENALTY
        out.append(d)
    lres = []
    margin = 0.5 * np.array(size, float)
    lo, hi = -margin, np.array(size, float) + margin
    polys = {}
    for l in lines:
        if l.line not in polys:
            uv = _project(H, k1, k2, c, w, line_cache[l.line], size[1])
            ok = ~np.isnan(uv).any(axis=1) & np.all((uv >= lo) & (uv <= hi), axis=1)
            idx = np.flatnonzero(ok)
            runs = [uv[g] for g in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1) if len(g)] if len(idx) else []
            polys[l.line] = runs
        runs = polys[l.line]
        lres.append(_dist_to_runs(np.array([l.u, l.v]), runs) if runs else _PENALTY)
    return out, np.array(lres)


def _evaluate(H, k1, k2, c, size, points, lines, cache):
    pd, ld = _residual_parts(H, k1, k2, c, size, points, lines, cache)
    per_obs = []
    if points:
        per_obs.extend(np.linalg.norm(pd[0], axis=1).tolist())
    per_obs.extend(ld.tolist())
    return per_obs


def _flat(H, k1, k2, c, size, points, lines, cache):
    pd, ld = _residual_parts(H, k1, k2, c, size, points, lines, cache)
    parts = [pd[0].ravel()] if points else []
    parts.append(ld)
    return np.concatenate(parts)


def fit_calibration(camera_id, image_size, points, lines, target_rms=5.0):
    image_size = (int(image_size[0]), int(image_size[1]))
    court_xz = np.array([court.KEY_POINTS[p.name] for p in points], float).reshape(-1, 2)
    if len(points) < 4 or np.linalg.matrix_rank(court_xz - court_xz.mean(axis=0)) < 2:
        raise ValueError(f"need >= 4 non-collinear named points, got {len(points)}")
    uv = np.array([[p.u, p.v] for p in points], float)
    cache = {n: _line_samples(n) for n in {l.line for l in lines}}
    c0 = (image_size[0] / 2.0, image_size[1] / 2.0)

    def init_h(k):
        """Homography from points undistorted with trial k1; sign-normalised, H22 = +-1."""
        und = _undistort(uv, k, 0.0, c0, image_size[0])
        H0, _ = cv2.findHomography(court_xz, und, 0)
        if H0 is None or not np.all(np.isfinite(H0)) or abs(H0[2, 2]) < 1e-12:
            return None
        if np.median(np.column_stack([court_xz, np.ones(len(court_xz))]) @ H0[2]) < 0:
            H0 = -H0
        return H0 / abs(H0[2, 2])

    best = None
    for k in np.linspace(-0.4, 0.4, 17):
        H0 = init_h(k)
        if H0 is None:
            continue
        cost = float(np.sum(_flat(H0, k, 0.0, c0, image_size, points, lines, cache) ** 2))
        if best is None or cost < best[0]:
            best = (cost, H0, k)
    if best is None:
        raise ValueError(f"need >= 4 non-collinear named points, got {len(points)}")
    _, H0, k_init = best
    sgn = 1.0 if H0[2, 2] >= 0 else -1.0

    def unpack_h(x):
        H = np.empty(9)
        H[:8] = x[:8]
        H[8] = sgn
        return H.reshape(3, 3)

    def f1(x):
        return _flat(unpack_h(x), x[8], 0.0, c0, image_size, points, lines, cache)

    x0 = np.concatenate([H0.ravel()[:8], [k_init]])
    r1 = least_squares(f1, x0, x_scale="jac", method="trf")
    H, k1, k2, c = unpack_h(r1.x), float(r1.x[8]), 0.0, c0

    def rms(H, k1, k2, c):
        v = np.array(_evaluate(H, k1, k2, c, image_size, points, lines, cache))
        return float(np.sqrt(np.mean(v**2))), v

    cur_rms, per_obs = rms(H, k1, k2, c)

    def f2(x):
        return _flat(unpack_h(x), x[8], x[9], (x[10], x[11]), image_size, points, lines, cache)

    x2 = np.concatenate([r1.x, [0.0, c0[0], c0[1]]])
    r2 = least_squares(f2, x2, x_scale="jac", method="trf")
    H2, k1b, k2b, cb = unpack_h(r2.x), float(r2.x[8]), float(r2.x[9]), (float(r2.x[10]), float(r2.x[11]))
    rms2, per2 = rms(H2, k1b, k2b, cb)
    shift = float(np.hypot(cb[0] - c0[0], cb[1] - c0[1]))
    if rms2 <= STAGE2_MIN_GAIN * cur_rms and shift <= STAGE2_MAX_CENTER_SHIFT * image_size[0]:
        H, k1, k2, c, cur_rms, per_obs = H2, k1b, k2b, cb, rms2, per2
        flags = ["k1_k2_center"]
    else:
        flags = ["k1"]
    if cur_rms > target_rms:
        flags.append("rms_above_target")

    return CameraCalibration(
        camera_id=camera_id,
        image_size=image_size,
        H=H,
        k1=k1,
        k2=k2,
        center=(float(c[0]), float(c[1])),
        rms_px=cur_rms,
        residuals=[float(v) for v in per_obs],
        flags=flags,
        points=list(points),
        lines=list(lines),
    )


# ---------------------------------------------------------------- persistence


def save_calibration(cal, path):
    d = {
        "camera_id": cal.camera_id,
        "image_size": list(cal.image_size),
        "H": np.asarray(cal.H).tolist(),
        "k1": cal.k1,
        "k2": cal.k2,
        "center": list(cal.center),
        "rms_px": cal.rms_px,
        "residuals": list(cal.residuals),
        "flags": list(cal.flags),
        "points": [vars(p) for p in cal.points],
        "lines": [vars(l) for l in cal.lines],
    }
    Path(path).write_text(json.dumps(d, indent=2))


def load_calibration(path):
    d = json.loads(Path(path).read_text())
    return CameraCalibration(
        camera_id=d["camera_id"],
        image_size=tuple(d["image_size"]),
        H=np.array(d["H"], float),
        k1=d["k1"],
        k2=d["k2"],
        center=tuple(d["center"]),
        rms_px=d["rms_px"],
        residuals=list(d["residuals"]),
        flags=list(d["flags"]),
        points=[PointObs(**p) for p in d["points"]],
        lines=[LineObs(**l) for l in d["lines"]],
    )
