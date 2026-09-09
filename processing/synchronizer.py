"""Cross-camera frame synchronization keyed on capture_ns.

Each camera stamps every frame with a realtime capture timestamp (capture_ns,
injected via SEI by cameras_cpp, or derived from file position in simulation).
This module keeps a short per-camera buffer of recent frames and retrieves, on
demand, the frame from each camera that is closest to a shared target moment,
so downstream analysis sees the ball's position from every angle at the same
real-world instant.
"""

from collections import deque
import threading
from typing import Any, Deque, Dict, Optional

# Frames whose capture_ns is more than this from the target moment are
# considered out of sync; the camera reports None (placeholder) that tick.
DEFAULT_MAX_DELTA_NS = 50_000_000  # 50 ms, ~1 frame at 60fps, ~4.5 at 90fps


class FrameSynchronizer:
    """Buffers frames per camera and retrieves the group nearest a target time.

    Works with duck-typed frames exposing `camera_id`, `capture_ns`, and `data`.
    """

    def __init__(self, window_s: float = 1.0, max_delta_ns: int = DEFAULT_MAX_DELTA_NS):
        self.window_s = window_s
        self.max_delta_ns = max_delta_ns
        self._buffers: Dict[int, Deque] = {}
        self._lock = threading.Lock()
        self.last_target_ns: Optional[int] = None
        self.last_delta_ns: int = 0

    def on_frame(self, frame) -> None:
        """Record one frame from a camera, pruning frames outside the window."""
        if frame.capture_ns is None or frame.data is None:
            return
        with self._lock:
            buf = self._buffers.setdefault(frame.camera_id, deque())
            buf.append(frame)
            cutoff = frame.capture_ns - int(self.window_s * 1_000_000_000)
            while len(buf) > 1 and buf[0].capture_ns < cutoff:
                buf.popleft()

    def reset(self) -> None:
        with self._lock:
            self._buffers.clear()
            self.last_target_ns = None
            self.last_delta_ns = 0

    def get_synchronized_frame_objs(self) -> Dict[int, Optional[Any]]:
        """Return the camera->Frame group nearest the median latest capture_ns.

        Cameras without a frame within `max_delta_ns` of the target report
        None (their last frame is stale, or they are offline).
        """
        frames: Dict[int, Optional[Any]] = {}
        with self._lock:
            if not self._buffers:
                return frames

            latest = [
                buf[-1].capture_ns
                for buf in self._buffers.values()
                if buf and buf[-1].capture_ns is not None
            ]
            if not latest:
                return frames
            sorted_latest = sorted(latest)
            target = sorted_latest[len(sorted_latest) // 2]
            self.last_target_ns = target
            self.last_delta_ns = 0

            for camera_id, buf in self._buffers.items():
                if not buf:
                    frames[camera_id] = None
                    continue
                best = min(buf, key=lambda f: abs(f.capture_ns - target))
                delta = abs(best.capture_ns - target)
                if delta <= self.max_delta_ns:
                    frames[camera_id] = best
                    self.last_delta_ns = max(self.last_delta_ns, delta)
                else:
                    frames[camera_id] = None
            return frames

    def sync_status(self) -> Dict[str, Any]:
        """Read-only diagnostic report of the last sync computation.

        Returns target_ns, max_delta_ns, per-camera delta (ns) to the target,
        and the list of camera_ids outside the sync window.
        """
        status: Dict[str, Any] = {
            "target_ns": self.last_target_ns,
            "max_delta_ns": self.last_delta_ns,
            "per_cam_delta_ns": {},
            "offline": [],
            "no_frames": [],
        }
        with self._lock:
            if self.last_target_ns is None:
                return status
            for camera_id, buf in self._buffers.items():
                if not buf:
                    status["no_frames"].append(camera_id)
                    continue
                best = min(buf, key=lambda f: abs(f.capture_ns - self.last_target_ns))
                delta = abs(best.capture_ns - self.last_target_ns)
                status["per_cam_delta_ns"][camera_id] = delta
                if delta > self.max_delta_ns:
                    status["offline"].append(camera_id)
            return status