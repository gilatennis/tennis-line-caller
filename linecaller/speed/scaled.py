"""Full-frame search at reduced input size: shrink, detect, map back to full-resolution pixels."""

import inspect

import cv2
import numpy as np

Dets = list[tuple[float, float, float]]


class ScaledDetector:
    """Wraps a detector so each image is resized to `width` (aspect kept, cv2.INTER_AREA) before
    detection; detections come back in the original image's pixels. Images no wider than `width`
    pass through untouched."""

    def __init__(self, det, width: int):
        self.det = det
        self.width = int(width)

    def _size(self, h: int, w: int) -> tuple[int, int]:
        return round(h * self.width / w), self.width

    def detect(self, images: list[np.ndarray]) -> list[Dets]:
        if not images:
            return []
        h, w = images[0].shape[:2]
        if self.width >= w:
            return self.det.detect(images)
        sh, sw = self._size(h, w)
        if "resize" in inspect.signature(self.det.detect).parameters:  # BatchDetector: shrink on the GPU
            dets = self.det.detect(images, resize=(sh, sw))
        else:
            dets = self.det.detect([cv2.resize(im, (sw, sh), interpolation=cv2.INTER_AREA) for im in images])
        fx, fy = w / sw, h / sh
        return [[(x * fx, y * fy, c) for x, y, c in d] for d in dets]

    def warmup(self, image_shape: tuple[int, int]) -> None:
        h, w = image_shape
        if self.width >= w:
            self.det.warmup(image_shape)
            return
        self.det.warmup(self._size(h, w))
        self.detect([np.zeros((h, w, 3), np.uint8)])  # builds the GPU resize weights outside timing
