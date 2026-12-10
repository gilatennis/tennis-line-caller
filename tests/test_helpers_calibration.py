"""Synthetic-camera helpers shared by calibration tests (and later tasks)."""
import numpy as np

from linecaller.core import court
from linecaller.core.calibration import CameraCalibration, LineObs, PointObs

W, HT = 1280, 720
CENTER = (W / 2, HT / 2)


class SyntheticCamera:
    """Pinhole camera with radial k1 distortion; court plane is Y = 0."""

    def __init__(self, pos, target, f=500.0, k1=0.0, k2=0.0, dcenter=CENTER):
        pos = np.asarray(pos, float)
        fwd = np.asarray(target, float) - pos
        fwd /= np.linalg.norm(fwd)
        right = np.cross(fwd, [0.0, 1.0, 0.0])
        right /= np.linalg.norm(right)
        down = np.cross(fwd, right)
        self.R = np.vstack([right, down, fwd])
        self.t = -self.R @ pos
        self.K = np.array([[f, 0, CENTER[0]], [0, f, CENTER[1]], [0, 0, 1.0]])
        self.H = self.K @ np.column_stack([self.R[:, 0], self.R[:, 2], self.t])
        self.k1 = k1
        self.k2 = k2
        self.dcenter = dcenter

    def project(self, xz):
        """court (N,2) -> (distorted uv (N,2), depth (N,)); depth<=0 means behind camera."""
        xz = np.asarray(xz, float).reshape(-1, 2)
        p = np.column_stack([xz, np.ones(len(xz))]) @ self.H.T
        w = p[:, 2]
        with np.errstate(divide="ignore", invalid="ignore"):
            uv = p[:, :2] / w[:, None]
        c = np.array(self.dcenter, float)
        r2 = (np.sum((uv - c) ** 2, axis=1)) / W ** 2
        d = uv - c
        uv = c + d * (1 + self.k1 * r2 + self.k2 * r2 ** 2)[:, None]
        # guard against fold-back: NaN beyond the monotonic limit or 1.5x half-diagonal
        bad = ~(1 + 3 * self.k1 * r2 > 0) | ~(np.sqrt(r2) * W <= 1.5 * 0.5 * np.hypot(W, HT))
        uv[bad] = np.nan
        return uv, w

    def visible(self, xz):
        uv, w = self.project(xz)
        ok = (w > 0) & (uv[:, 0] >= 0) & (uv[:, 0] < W) & (uv[:, 1] >= 0) & (uv[:, 1] < HT)
        return uv, ok


def synthetic_camera(k1=-0.15):
    return SyntheticCamera((0.0, 3.5, 15.5), (0.0, 0.0, 0.0), 500.0, k1)


def net_camera(k1=-0.15):
    return SyntheticCamera((-5.635, 1.0, 0.5), (0.0, 0.0, -6.0), 500.0, k1)


def project_truth(xz, cam=None):
    """True distorted pixels of court points for the (default) synthetic camera."""
    cam = cam or synthetic_camera()
    return cam.project(xz)[0]


def make_obs(cam, sigma=0.5, seed=0, lines_per=3):
    rng = np.random.default_rng(seed)
    pts, lines = [], []
    for name, xz in court.KEY_POINTS.items():
        uv, ok = cam.visible(np.array([xz]))
        if ok[0]:
            u, v = uv[0] + rng.normal(0, sigma, 2)
            pts.append(PointObs(name, float(u), float(v)))
    for name, (a, b) in court.LINES.items():
        ts = np.linspace(0.05, 0.95, 40)
        samp = np.array(a)[None] + ts[:, None] * (np.array(b) - np.array(a))[None]
        uv, ok = cam.visible(samp)
        idx = np.flatnonzero(ok)
        if len(idx) < lines_per:
            continue
        pick = idx[np.linspace(0, len(idx) - 1, lines_per).round().astype(int)]
        for i in pick:
            u, v = uv[i] + rng.normal(0, sigma, 2)
            lines.append(LineObs(name, float(u), float(v)))
    return pts, lines


def synthetic_cal(k1=-0.15, camera_id=0, sigma=0.5, seed=0) -> CameraCalibration:
    """A fitted CameraCalibration of the synthetic camera."""
    from linecaller.core import calibration
    cam = synthetic_camera(k1)
    pts, lines = make_obs(cam, sigma, seed)
    return calibration.fit_calibration(camera_id, (W, HT), pts, lines)
