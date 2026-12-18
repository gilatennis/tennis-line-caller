"""CPU motion pre-filter: small moving blobs per camera, as places to point detector crops.

Differences each grayscale frame with the camera's previous one on a downscaled image, and
keeps connected components of ball-like size. Players and shadows are too large to pass.
"""

import cv2
import numpy as np


class MotionPrefilter:
    def __init__(
        self,
        downscale: int = 2,
        diff_thresh: int = 25,
        min_area: int = 2,
        max_area: int = 150,
        max_candidates: int = 4,
    ):
        self.downscale, self.diff_thresh = downscale, diff_thresh
        self.min_area, self.max_area, self.max_candidates = min_area, max_area, max_candidates
        self._prev: dict[int, np.ndarray] = {}

    def push(self, cam: int, gray: np.ndarray) -> list[tuple[float, float]]:
        """Candidate centres in full-resolution pixels, largest blob first; [] on a camera's first frame."""
        d = self.downscale
        small = cv2.resize(gray, (gray.shape[1] // d, gray.shape[0] // d), interpolation=cv2.INTER_AREA)
        prev = self._prev.get(cam)
        self._prev[cam] = small
        if prev is None or prev.shape != small.shape:
            return []
        _, mask = cv2.threshold(cv2.absdiff(small, prev), self.diff_thresh, 255, cv2.THRESH_BINARY)
        n, _, stats, cents = cv2.connectedComponentsWithStats(mask, connectivity=8)
        blobs = [
            (int(stats[i, cv2.CC_STAT_AREA]), cents[i])
            for i in range(1, n)
            if self.min_area <= stats[i, cv2.CC_STAT_AREA] <= self.max_area
        ]
        blobs.sort(key=lambda b: -b[0])
        return [((c[0] + 0.5) * d - 0.5, (c[1] + 0.5) * d - 0.5) for _, c in blobs[: self.max_candidates]]
