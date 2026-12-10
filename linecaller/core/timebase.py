"""Convert settings tuned on 30 fps takes to a take's real frame rate.

Every frame-based setting in the offline pipeline keeps the value it was
tuned with at TUNED_FPS. Stages convert it for the take's fps with one ratio
r = TUNED_FPS / fps: frame counts and windows scale by 1/r, px/frame speeds
by r, px/frame^2 accelerations by r^2. At 30 fps r is exactly 1.0, so every
value is unchanged.
"""

import math
import sys
from pathlib import Path

TUNED_FPS = 30


def ratio(fps):
    """TUNED_FPS / fps. Raises ValueError unless fps is a finite number above 0."""
    try:
        f = float(fps)
    except (TypeError, ValueError):
        raise ValueError(f"invalid fps: {fps!r}") from None
    if not math.isfinite(f) or f <= 0:
        raise ValueError(f"invalid fps: {fps!r}")
    return TUNED_FPS / f


def scale_count(n, fps):
    """A whole number of frames tuned at 30 fps, at `fps` (never below 1).

    Uses Python's round, which rounds .5 to even: scale_count(3, 25) == 2."""
    return max(1, round(n / ratio(fps)))


def scale_window(w, fps):
    """A frame window (may be fractional) tuned at 30 fps, at `fps`."""
    return w / ratio(fps)


def scale_rate(v, fps):
    """A per-frame speed (e.g. px/frame) tuned at 30 fps, at `fps`."""
    return v * ratio(fps)


def scale_accel(a, fps):
    """A per-frame^2 acceleration tuned at 30 fps, at `fps`."""
    return a * ratio(fps) ** 2


def take_fps(take_dir):
    """The common frame rate of a take's camera_*.mp4 videos, rounded.

    Falls back to TUNED_FPS (with a warning on stderr) when there are no
    videos or the metadata is unusable. Raises ValueError when the cameras'
    frame rates differ by more than 0.5 fps."""
    import cv2

    videos = sorted(Path(take_dir).glob("camera_*.mp4"))
    if not videos:
        print(f"warning: no camera_*.mp4 in {take_dir}; assuming {TUNED_FPS} fps", file=sys.stderr)
        return float(TUNED_FPS)
    rates = {}
    for v in videos:
        cap = cv2.VideoCapture(str(v))
        f = cap.get(cv2.CAP_PROP_FPS)
        cap.release()
        if f and math.isfinite(f) and f > 0:
            rates[v.name] = f
        else:
            print(f"warning: {v.name} has no usable frame rate", file=sys.stderr)
    if not rates:
        print(f"warning: no usable frame rate in {take_dir}; assuming {TUNED_FPS} fps", file=sys.stderr)
        return float(TUNED_FPS)
    if max(rates.values()) - min(rates.values()) > 0.5:
        listing = ", ".join(f"{n} {f:g} fps" for n, f in rates.items())
        raise ValueError(f"cameras recorded at different frame rates: {listing}")
    return float(round(sum(rates.values()) / len(rates)))
