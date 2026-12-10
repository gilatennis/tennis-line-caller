"""Drawing the calibrated court onto camera frames (shared by the tools and the app)."""

import cv2
import numpy as np

from linecaller.core import court
from linecaller.core.calibration import CameraCalibration, court_to_image

LINE_COLOR = (0, 255, 0)
CLICK_COLOR = (0, 0, 255)


def draw_court_overlay(img: np.ndarray, cal: CameraCalibration, show_clicks: bool = True) -> np.ndarray:
    """Copy of img with all court lines projected in green; clicks (red) with residual px."""
    out = img.copy()
    h, w = out.shape[:2]
    for name, ((x0, z0), (x1, z1)) in court.LINES.items():
        t = np.linspace(0, 1, 200)[:, None]
        xz = np.array([x0, z0]) * (1 - t) + np.array([x1, z1]) * t
        uv = court_to_image(cal, xz)
        ok = ~np.isnan(uv).any(axis=1) & (uv[:, 0] >= 0) & (uv[:, 0] < w) & (uv[:, 1] >= 0) & (uv[:, 1] < h)
        idx = np.flatnonzero(ok)
        for g in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1):
            if len(g) >= 2:
                cv2.polylines(
                    out, [np.round(uv[g]).astype(np.int32).reshape(-1, 1, 2)], False, LINE_COLOR, 2, cv2.LINE_AA
                )
    if show_clicks:
        obs = list(cal.points) + list(cal.lines)
        for o, r in zip(obs, cal.residuals):
            p = (int(round(o.u)), int(round(o.v)))
            cv2.circle(out, p, 5, CLICK_COLOR, -1, cv2.LINE_AA)
            cv2.putText(
                out, f"{r:.1f}", (p[0] + 7, p[1] - 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, CLICK_COLOR, 1, cv2.LINE_AA
            )
    return out
