"""Downscaled JPEG previews of a take's camera videos, about 10 per second per camera."""

from pathlib import Path

import cv2

LONG_SIDE = 640
JPEG_QUALITY = 80


def preview_every(fps: float) -> int:
    return max(1, round(fps / 10))


def encode_preview(img) -> bytes | None:
    """A JPEG of img with its long side cut to LONG_SIDE; None if encoding fails."""
    h, w = img.shape[:2]
    if max(h, w) > LONG_SIDE:
        s = LONG_SIDE / max(h, w)
        img = cv2.resize(img, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    return buf.tobytes() if ok else None


class PreviewReader:
    """frame(f) must be called with increasing f. Cameras come from the take's camera_*.mp4
    files; a video shorter than the take stops producing previews for its camera."""

    def __init__(self, take_dir, fps: float, every: int | None = None):
        self.every = preview_every(fps) if every is None else int(every)
        self._caps: dict[int, cv2.VideoCapture] = {}
        self._pos: dict[int, int] = {}  # cam -> index of the frame the next grab/read returns
        for v in sorted(Path(take_dir).glob("camera_*.mp4")):
            cam = int(v.name.split("_")[1])
            self._caps[cam] = cv2.VideoCapture(str(v))
            self._pos[cam] = 0

    def frame(self, f: int) -> dict[int, bytes]:
        if f % self.every:
            return {}
        out = {}
        for cam, cap in list(self._caps.items()):
            if f < self._pos[cam]:
                continue
            ok = True
            while ok and self._pos[cam] < f:
                ok = cap.grab()
                self._pos[cam] += 1
            img = None
            if ok:
                ok, img = cap.read()
                self._pos[cam] += 1
            if not ok or img is None:
                cap.release()
                del self._caps[cam]
                continue
            jpeg = encode_preview(img)
            if jpeg is not None:
                out[cam] = jpeg
        return out

    def close(self) -> None:
        for cap in self._caps.values():
            cap.release()
        self._caps.clear()
