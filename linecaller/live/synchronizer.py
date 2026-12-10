"""Cross-camera frame synchronization keyed on capture_ns.

Each camera stamps every frame with a realtime capture timestamp (capture_ns,
injected via SEI by cameras_cpp, or derived from file position in simulation).
A synchronizer buffers recent frames per camera and, on demand, produces a
group of frames - one per camera - that correspond to the same real-world
instant, so downstream analysis sees the ball from every angle at the same
time.

Synchronization is pluggable via the `SyncStrategy` interface. Three strategies
ship here:

  - EagerLatestSynchronizer    - no sync; the latest frame per camera. Lowest
                                 latency, no alignment guarantee.
  - MedianTargetSynchronizer   - on each call, pick each camera's frame nearest
                                 the median of all cameras' latest capture_ns.
                                 Tick-paced; a camera farther than `max_delta_ns`
                                 reports None.
  - TimestampGridSynchronizer  - build a fixed-cadence grid over capture time
                                 and emit one group per grid slot once a
                                 watermark (now - delay) has passed. A missing
                                 frame for a slot is reported as None. Trades
                                 latency for exact per-instant alignment and
                                 explicit gap detection.

`get_synchronized_frames()` returns a *list* of groups: most strategies
produce one group per call, but the grid strategy may finalize several slots
between calls (e.g. after the tick loop lags) and returns all of them.
"""

import threading
import time
from abc import ABC, abstractmethod
from collections import deque
from typing import Any, Deque, Dict, List, Optional

# Frames whose capture_ns is more than this from the target moment are
# considered out of sync; the camera reports None (placeholder) that tick.
DEFAULT_MAX_DELTA_NS = 50_000_000  # 50 ms, ~1.5 slots at 30fps, ~3 at 60fps

# Grid strategy: default slot length (60fps) and watermark delay. The watermark
# matches the receivers' rtpjitterbuffer latency (400ms): after that much time
# a slot is guaranteed to have seen every frame that can still arrive.
DEFAULT_SLOT_DURATION_NS = 16_666_667  # 1/60 s
DEFAULT_WATERMARK_DELAY_NS = 400_000_000  # 400 ms, == rtpjitterbuffer latency

FrameObj = Optional[Any]
Group = Dict[int, FrameObj]


class SyncStrategy(ABC):
    """Interface for cross-camera frame-group strategies.

    Implementations are duck-typed on frames exposing `camera_id`, `capture_ns`
    and `data`.
    """

    name: str = "base"

    @abstractmethod
    def on_frame(self, frame) -> None:
        """Record one freshly received frame (called from the consume thread)."""

    @abstractmethod
    def get_synchronized_frames(self) -> List[Group]:
        """Return every group finalized since the last call (possibly empty)."""

    @abstractmethod
    def reset(self) -> None:
        """Clear all buffered state."""

    @abstractmethod
    def sync_status(self) -> Dict[str, Any]:
        """Read-only diagnostic snapshot."""

    @abstractmethod
    def flush(self) -> List[Group]:
        """Finalize and return any groups still buffered (end of stream)."""

    @property
    def output_fps(self) -> Optional[float]:
        """Rate at which groups are produced, if fixed by the strategy.

        None means groups are tick-paced (one per display tick), so the
        caller's tick rate is the output rate.
        """
        return None

    def debug_lines(self, frame_objs: Optional[Group], receiver) -> List[str]:
        """Human-readable diagnostic lines for --sync-debug."""
        return []


def _diag_line(receiver) -> str:
    diag = receiver.diag_info()
    parts = []
    for cid in sorted(diag):
        offset_ms, fps = diag[cid]
        off = f"{offset_ms / 1e3:+.1f}s" if offset_ms is not None else "?"
        parts.append(f"cam{cid} fps={fps:.0f} off={off}")
    return "[diag] " + " | ".join(parts)


class EagerLatestSynchronizer(SyncStrategy):
    """No synchronization: always the latest frame each receiver has seen.

    Frames are cached by the receiver itself, so `on_frame` is a no-op. This
    reproduces the historical "sync disabled" behaviour.
    """

    name = "eager"

    def __init__(self, receiver):
        self._receiver = receiver

    def on_frame(self, frame) -> None:
        pass

    def get_synchronized_frames(self) -> List[Group]:
        return [self._receiver.get_all_frame_objs()]

    def reset(self) -> None:
        pass

    def sync_status(self) -> Dict[str, Any]:
        return {}

    def flush(self) -> List[Group]:
        return []

    def debug_lines(self, frame_objs: Optional[Group], receiver) -> List[str]:
        return [_diag_line(receiver)]


class MedianTargetSynchronizer(SyncStrategy):
    """Buffers frames per camera and retrieves the group nearest a target time.

    The target is the median of every camera's latest capture_ns; each camera
    contributes the frame closest to it, or None when farther than
    `max_delta_ns` (stale or offline).
    """

    name = "median"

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

    def _compute_group(self) -> Group:
        frames: Group = {}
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

    def get_synchronized_frames(self) -> List[Group]:
        with self._lock:
            return [self._compute_group()]

    def flush(self) -> List[Group]:
        return []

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

    def debug_lines(self, frame_objs: Optional[Group], receiver) -> List[str]:
        report = self.sync_status()
        deltas = report["per_cam_delta_ns"]
        parts = " ".join(f"cam{c}={d / 1e6:+.1f}ms" for c, d in sorted(deltas.items()))
        buffered = set((frame_objs or {}).keys())
        no_frames = sorted(set(receiver.receivers.keys()) - buffered)
        no_frames += report["no_frames"]
        return [
            f"[sync] maxΔ={report['max_delta_ns'] / 1e6:.1f}ms "
            f"offline={report['offline'] or '[]'} "
            f"no_frames={no_frames or '[]'} {parts}",
            _diag_line(receiver),
        ]


class TimestampGridSynchronizer(SyncStrategy):
    """Align frames to a fixed capture-time grid and fill gaps explicitly.

    A slot is a fixed-length window over capture time (default 1/60s). For each
    slot, every camera contributes the frame whose capture_ns is nearest the
    slot midpoint and within `max_delta_ns`; that frame is *consumed* so no
    frame is ever reused across slots. A camera with no frame for a slot reports
    None (the recorder then writes a black frame).

    `max_delta_ns` defaults to half a slot, i.e. a frame can only fill the slot
    whose window contains its capture time. A wider tolerance lets a camera
    running slower than the grid (or with a gap) donate frames to the wrong
    slot, silently shifting its alignment.

    A slot is only finalized once `now - watermark_delay_ns` has passed its
    start, because until then a frame could still arrive (the jitterbuffer can
    hold a packet for its latency). `watermark_delay_ns` should match that
    latency, so a finalized slot is guaranteed complete.
    """

    name = "grid"

    def __init__(
        self,
        slot_duration_ns: int,
        watermark_delay_ns: int = DEFAULT_WATERMARK_DELAY_NS,
        max_delta_ns: Optional[int] = None,
        wall_clock: bool = True,
    ):
        self.slot_duration_ns = slot_duration_ns
        self.watermark_delay_ns = watermark_delay_ns
        # wall_clock=False (file playback): capture_ns is file time, not wall
        # time, so the watermark comes from the data - a slot is complete once
        # every camera has delivered a frame past its end.
        self.wall_clock = wall_clock
        self.max_delta_ns = (
            max_delta_ns if max_delta_ns is not None else slot_duration_ns // 2
        )
        self._buffers: Dict[int, Deque] = {}
        self._next_slot_ns: Optional[int] = None
        self._lock = threading.Lock()
        self.last_watermark_ns: Optional[int] = None
        self.slots_finalized = 0

    def on_frame(self, frame) -> None:
        if frame.capture_ns is None or frame.data is None:
            return
        with self._lock:
            buf = self._buffers.setdefault(frame.camera_id, deque())
            buf.append(frame)

    def reset(self) -> None:
        with self._lock:
            self._buffers.clear()
            self._next_slot_ns = None
            self.last_watermark_ns = None
            self.slots_finalized = 0

    def _seed(self) -> bool:
        """Set the first slot from the earliest buffered frame. Under lock."""
        first = min(
            (buf[0].capture_ns for buf in self._buffers.values() if buf),
            default=None,
        )
        if first is None:
            return False
        self._next_slot_ns = (first // self.slot_duration_ns) * self.slot_duration_ns
        return True

    def _finalize_until(self, up_to_ns: int, out: List[Group]) -> None:
        """Finalize all slots starting before `up_to_ns`. Under lock."""
        assert self._next_slot_ns is not None
        while self._next_slot_ns < up_to_ns:
            target = self._next_slot_ns + self.slot_duration_ns // 2
            group: Group = {}
            for camera_id, buf in self._buffers.items():
                # Frames older than the acceptance window can never be used by
                # this or a later slot - drop them so memory stays bounded.
                while buf and buf[0].capture_ns < target - self.max_delta_ns:
                    buf.popleft()
                if not buf:
                    group[camera_id] = None
                    continue
                idx = min(
                    range(len(buf)), key=lambda i: abs(buf[i].capture_ns - target)
                )
                if abs(buf[idx].capture_ns - target) <= self.max_delta_ns:
                    group[camera_id] = buf[idx]
                    del buf[idx]  # consume: a frame belongs to at most one slot
                else:
                    group[camera_id] = None
            out.append(group)
            self._next_slot_ns += self.slot_duration_ns
            self.slots_finalized += 1

    def get_synchronized_frames(self) -> List[Group]:
        out: List[Group] = []
        with self._lock:
            if self._next_slot_ns is None and not self._seed():
                return out
            if self.wall_clock:
                watermark = time.time_ns() - self.watermark_delay_ns
            else:
                latest = [buf[-1].capture_ns for buf in self._buffers.values() if buf]
                if len(latest) < len(self._buffers) or not latest:
                    return out  # some camera has nothing buffered past the cursor
                # Finalize slots whose end is <= the slowest camera's latest frame.
                watermark = min(latest) - self.slot_duration_ns + 1
            self.last_watermark_ns = watermark
            self._finalize_until(watermark, out)
        return out

    def flush(self) -> List[Group]:
        """Finalize every remaining slot (ignore the watermark)."""
        out: List[Group] = []
        with self._lock:
            if self._next_slot_ns is None and not self._seed():
                return out
            latest = max(
                (buf[-1].capture_ns for buf in self._buffers.values() if buf),
                default=None,
            )
            if latest is not None:
                # Stop at the slot that *contains* the latest frame, so we do
                # not emit trailing all-None slots past the real data.
                last_slot_ns = (latest // self.slot_duration_ns) * self.slot_duration_ns
                self._finalize_until(last_slot_ns + self.slot_duration_ns, out)
        return out

    @property
    def output_fps(self) -> float:
        return 1e9 / self.slot_duration_ns

    def sync_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "next_slot_ns": self._next_slot_ns,
                "watermark_ns": self.last_watermark_ns,
                "slots_finalized": self.slots_finalized,
                "buffer_depths": {
                    cam: len(buf) for cam, buf in self._buffers.items()
                },
            }

    def debug_lines(self, frame_objs: Optional[Group], receiver) -> List[str]:
        status = self.sync_status()
        wm = status["watermark_ns"]
        wm_str = "pending" if wm is None else f"+{(time.time_ns() - wm) / 1e6:.1f}ms"
        depths = " ".join(
            f"cam{cam}={depth}"
            for cam, depth in sorted(status["buffer_depths"].items())
        )
        return [
            f"[grid] watermark={wm_str} slots={status['slots_finalized']} "
            f"next_slot={status['next_slot_ns']} buffers=[{depths}]",
            _diag_line(receiver),
        ]


def make_sync_strategy(
    strategy: str, receiver, fps: Optional[float] = None, live: bool = True
) -> SyncStrategy:
    """Build a sync strategy by name.

    `receiver` is used by the eager strategy (it reads the receiver's frame
    cache) and to derive the grid slot length from the stream fps. `fps`
    overrides the receiver's fps for the grid slot length. `live=False`
    (file playback) makes the grid's watermark data-driven, not wall-clock.
    """
    if strategy == "eager":
        return EagerLatestSynchronizer(receiver)
    if strategy == "median":
        return MedianTargetSynchronizer()
    if strategy == "grid":
        fps = fps or receiver.get_fps()
        slot_ns = int(1e9 / fps) if fps and fps > 0 else DEFAULT_SLOT_DURATION_NS
        return TimestampGridSynchronizer(slot_duration_ns=slot_ns, wall_clock=live)
    raise ValueError(f"unknown sync strategy: {strategy!r}")
