"""Camera poses fitted to the court calibration.

The court calibration is a homography H (court (x, z) -> undistorted pixels)
plus radial distortion about `center`. A pinhole camera with square pixels and
its principal point at `center` has one unknown left, the focal length f; for
each f on a grid, solvePnP (IPPE, planar) gives R, t from court-plane points,
and the f with the lowest median reprojection error wins.

World frame: court metres (x, h, z), h = height above the court (up
positive). Depending on the calibration's handedness solvePnP puts the camera
at negative y; R is stored with that axis flipped so that R @ (x, h, z) + t
is the camera frame either way (R may then have det -1).
"""

from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import cv2
import numpy as np

from linecaller.core.calibration import (
    CameraCalibration,
    _distort,
    _in_model_range,
    image_to_court,
    load_calibration,
    undistort,
)

GRID = (25, 15)
COURT_BOX = (12.0, 25.0)


@dataclass
class CameraPose:
    camera_id: int
    f: float
    R: np.ndarray  # (3, 3) world (x, h, z) -> camera
    t: np.ndarray  # (3,)
    cal: CameraCalibration
    plane_rms_px: float

    @property
    def K(self) -> np.ndarray:
        cx, cy = self.cal.center
        return np.array([[self.f, 0.0, cx], [0.0, self.f, cy], [0.0, 0.0, 1.0]])

    @property
    def centre(self) -> np.ndarray:
        return -self.R.T @ self.t

    @cached_property
    def _back(self) -> np.ndarray:
        return self.R.T @ np.linalg.inv(self.K)  # homogeneous undistorted pixel -> world direction

    def rays(self, uv) -> tuple[np.ndarray, np.ndarray]:
        """(origin (3,), unit directions (N, 3)) in world coordinates through distorted pixels (N, 2)."""
        und = undistort(self.cal, np.asarray(uv, float).reshape(-1, 2))
        d = np.column_stack([und, np.ones(len(und))]) @ self._back.T
        return self.centre, d / np.linalg.norm(d, axis=1, keepdims=True)

    def ray(self, uv):
        """(origin, unit direction) in world coordinates through one distorted pixel."""
        o, d = self.rays(uv)
        return o, d[0]

    def project(self, X) -> np.ndarray:
        """Distorted pixels for world points (N, 3); NaN behind the camera or outside the image."""
        X = np.atleast_2d(np.asarray(X, float))
        Xc = X @ self.R.T + self.t
        out = np.full((len(X), 2), np.nan)
        front = Xc[:, 2] > 1e-6
        if not front.any():
            return out
        p = Xc[front] @ self.K.T
        und = p[:, :2] / p[:, 2:3]
        w, h = self.cal.image_size
        c = np.asarray(self.cal.center, float)
        ok = _in_model_range(und - c, self.cal.k1, self.cal.k2, w, h)
        uv = _distort(und, self.cal.k1, self.cal.k2, c, w)
        inside = ok & (uv[:, 0] >= 0) & (uv[:, 0] < w) & (uv[:, 1] >= 0) & (uv[:, 1] < h)
        idx = np.flatnonzero(front)[inside]
        out[idx] = uv[inside]
        return out


def _plane_samples(cal):
    w, h = cal.image_size
    us, vs = np.meshgrid(np.linspace(0, w - 1, GRID[0]), np.linspace(0, h - 1, GRID[1]))
    uv = np.column_stack([us.ravel(), vs.ravel()])
    xz = image_to_court(cal, uv)
    keep = np.isfinite(xz).all(axis=1) & (np.abs(xz[:, 0]) < COURT_BOX[0]) & (np.abs(xz[:, 1]) < COURT_BOX[1])
    obj = np.column_stack([xz[keep, 0], np.zeros(keep.sum()), xz[keep, 1]])
    return obj, undistort(cal, uv[keep])


def _solve(obj, img, f, c):
    K = np.array([[f, 0.0, c[0]], [0.0, f, c[1]], [0.0, 0.0, 1.0]])
    ok, rvec, tvec = cv2.solvePnP(obj, img, K, None, flags=cv2.SOLVEPNP_IPPE)
    if not ok:
        return None
    proj, _ = cv2.projectPoints(obj, rvec, tvec, K, None)
    err = np.linalg.norm(proj.reshape(-1, 2) - img, axis=1)
    return np.median(err), cv2.Rodrigues(rvec)[0], tvec.ravel()


def fit_pose(cal: CameraCalibration, f_range=(450, 1300)) -> CameraPose:
    obj, img = _plane_samples(cal)
    c = np.asarray(cal.center, float)
    best = None
    for f in np.arange(f_range[0], f_range[1] + 1e-9, 5.0):
        r = _solve(obj, img, f, c)
        if r is not None and (best is None or r[0] < best[1][0]):
            best = (f, r)
    f0 = best[0]
    for f in np.arange(f0 - 5.0, f0 + 5.0 + 1e-9, 0.5):
        r = _solve(obj, img, f, c)
        if r is not None and r[0] < best[1][0]:
            best = (f, r)
    f, (med, R, t) = best
    if (-R.T @ t)[1] < 0:  # camera below y = 0: world h is -y
        R = R @ np.diag([1.0, -1.0, 1.0])
    return CameraPose(camera_id=cal.camera_id, f=float(f), R=R, t=t, cal=cal, plane_rms_px=float(med))


def load_poses(session_dir) -> dict[int, CameraPose]:
    poses = {}
    for p in sorted(Path(session_dir).glob("cam[0-9]*.json")):
        cal = load_calibration(p)
        poses[cal.camera_id] = fit_pose(cal)
    return poses
