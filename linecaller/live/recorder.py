"""Recording module - saves per-camera MP4 files organized by date/time.

Recording is driven by synchronized frame groups from the active sync
strategy (see synchronizer.py):
on each display/detector tick the pipeline hands the recorder one group (one
frame per camera, aligned to a shared capture moment). The recorder writes
frame *i* of every camera to that camera's MP4, so frame *i* in each file
corresponds to the same real-world instant.

Next to each MP4 a sidecar `<video>.capture_ns.csv` (frame_idx,capture_ns)
keeps every written frame's exact sensor capture time. Frames in a group can
still be up to half a grid slot apart, so precise triangulation interpolates
each camera's track to a common time using these values. Missing frames have
an empty capture_ns.

The MP4's fps should equal the group rate (the grid's slot rate), so playback
runs at real speed and frame index maps to time.

A camera that missed the tick (its frame is None or farther than the sync
tolerance) is handled by `missing_strategy`:
  - "black"  (default): write a zeroed frame. Safe for triangulation, because
    a stale ball position is never presented as if it were current.
  - "repeat": write the camera's last valid frame (zero-order hold), which
    keeps playback visually smooth.

All disk I/O happens on a background writer thread fed by a bounded queue, so
the live pipeline is never blocked.
"""

import os
import queue
import threading
import time
from datetime import datetime
from typing import Dict, Optional

import cv2
import numpy as np

from linecaller.live.camera_discovery import CameraInfo


class CameraRecorder:
    """Writes one camera's frames to an MP4, one frame per synchronized tick."""

    MISSING_REPEAT = "repeat"
    MISSING_BLACK = "black"

    def __init__(self, output_path: str, fps: float = 60.0, missing_strategy: str = MISSING_BLACK):
        self.output_path = output_path
        self.fps = fps
        self.missing_strategy = missing_strategy
        self.writer: Optional[cv2.VideoWriter] = None
        self.black_frame: Optional[np.ndarray] = None
        self.last_frame: Optional[np.ndarray] = None
        self.frame_count = 0
        self.missing_count = 0
        self.sidecar_path = os.path.splitext(output_path)[0] + ".capture_ns.csv"
        self._sidecar = None

    def open(self, shape: tuple) -> None:
        """Open the writer using the frame dimensions (h, w) from a real frame."""
        h, w = shape[0], shape[1]
        self.black_frame = np.zeros((h, w, 3), dtype=np.uint8)
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")  # type: ignore[attr-defined]
        self.writer = cv2.VideoWriter(self.output_path, fourcc, self.fps, (w, h))
        if not self.writer.isOpened():
            print(f"  WARNING: Failed to open writer for {self.output_path}")
            self.writer = None
            return
        self._sidecar = open(self.sidecar_path, "w", buffering=1 << 16)
        self._sidecar.write("frame_idx,capture_ns\n")

    def write_synced_frame(self, frame: Optional[np.ndarray], capture_ns: Optional[int] = None) -> None:
        """Write one frame for this tick, applying the missing-frame strategy.

        `capture_ns` is the frame's sensor capture time; it is ignored when
        `frame` is None (a filled frame has no capture time of its own).
        """
        if self.writer is None:
            return
        if frame is not None:
            self.writer.write(frame)
            self.last_frame = frame
        elif self.missing_strategy == self.MISSING_REPEAT and self.last_frame is not None:
            self.writer.write(self.last_frame)
        elif self.black_frame is not None:
            self.writer.write(self.black_frame)
        else:
            return
        if frame is None:
            self.missing_count += 1
            capture_ns = None
        if self._sidecar is not None:
            ts = "" if capture_ns is None else str(capture_ns)
            self._sidecar.write(f"{self.frame_count},{ts}\n")
        self.frame_count += 1

    def release(self) -> None:
        """Release the writer and close the sidecar."""
        if self.writer is not None:
            self.writer.release()
            self.writer = None
        if self._sidecar is not None:
            self._sidecar.close()
            self._sidecar = None


class RecordingManager:
    """Orchestrates synchronized recording of multiple cameras on a writer thread."""

    def __init__(self, base_dir: str = "recordings"):
        self.base_dir = base_dir
        self.recorders: Dict[int, CameraRecorder] = {}
        self.is_recording = False
        self.start_time: Optional[float] = None
        self.session_path: Optional[str] = None
        self._writers_opened = False
        self._write_queue: queue.Queue = queue.Queue(maxsize=600)
        self._writer_thread: Optional[threading.Thread] = None

    def start_recording(
        self,
        cameras: list[CameraInfo],
        fps: float = 60.0,
        missing_strategy: str = CameraRecorder.MISSING_BLACK,
    ) -> str:
        """Create session directory, initialize recorders, return session path.

        Writers are opened lazily on the writer thread, once the first real frame
        arrives, so the frame dimensions are known.
        """
        now = datetime.now()
        date_dir = now.strftime("%Y-%m-%d")
        time_dir = now.strftime("%H-%M-%S")
        self.session_path = os.path.join(self.base_dir, date_dir, time_dir)
        os.makedirs(self.session_path, exist_ok=True)

        for camera in cameras:
            filename = f"camera_{camera.id}_{camera.position}.mp4"
            output_path = os.path.join(self.session_path, filename)
            self.recorders[camera.id] = CameraRecorder(output_path, fps=fps, missing_strategy=missing_strategy)

        self.is_recording = True
        self.start_time = time.monotonic()
        self._writers_opened = False
        self._write_queue = queue.Queue(maxsize=600)
        self._writer_thread = threading.Thread(target=self._writer_loop, daemon=True)
        self._writer_thread.start()
        print(f"Recording started: {self.session_path}")
        return self.session_path

    def write_synced_group(self, frame_objs: Dict[int, Optional[object]]) -> None:
        """Queue one synchronized frame group (camera_id -> Frame or None)."""
        if not self.is_recording:
            return
        self._enqueue(frame_objs)

    def _enqueue(self, item) -> None:
        """Enqueue, dropping the oldest item if the bounded queue is full."""
        try:
            self._write_queue.put_nowait(item)
        except queue.Full:
            try:
                self._write_queue.get_nowait()
                self._write_queue.put_nowait(item)
            except (queue.Empty, queue.Full):
                pass

    def _open_writers(self, shape: tuple) -> None:
        for recorder in self.recorders.values():
            recorder.open(shape)
        self._writers_opened = True

    def _writer_loop(self) -> None:
        while True:
            item = self._write_queue.get()
            if item is None:
                break
            try:
                frame_objs = item
                if not self._writers_opened:
                    first = next((f for f in frame_objs.values() if f is not None), None)
                    if first is None:
                        continue
                    self._open_writers(first.data.shape[:2])

                for camera_id, recorder in self.recorders.items():
                    frame = frame_objs.get(camera_id)
                    if frame is None:
                        recorder.write_synced_frame(None)
                    else:
                        recorder.write_synced_frame(frame.data, getattr(frame, "capture_ns", None))
            except Exception as e:  # noqa: BLE001 - keep the thread alive
                print(f"  ERROR writing synchronized group: {e}")

    def stop_recording(self) -> Optional[str]:
        """Signal the writer thread, release all writers, print summary."""
        if not self.is_recording:
            return None

        self.is_recording = False
        self._enqueue(None)
        if self._writer_thread is not None and self._writer_thread.is_alive():
            self._writer_thread.join(timeout=10.0)

        elapsed = self.get_elapsed_time()
        total_frames = 0

        per_camera = []
        for camera_id, recorder in self.recorders.items():
            recorder.release()
            total_frames += recorder.frame_count
            per_camera.append((camera_id, recorder))

        print(f"Recording stopped: {elapsed:.1f}s, {total_frames} total frames")
        for camera_id, recorder in sorted(per_camera, key=lambda x: x[0]):
            n = recorder.frame_count
            missing_pct = 100.0 * recorder.missing_count / n if n else 0.0
            flag = "  <-- WARNING: high gap rate" if missing_pct > 10.0 else ""
            print(
                f"  cam{camera_id}: {n} frames @ {recorder.fps:.0f}fps, "
                f"{recorder.missing_count} missing ({missing_pct:.1f}%){flag}"
            )
        print(f"  Saved to: {self.session_path}")

        path = self.session_path
        self.recorders.clear()
        self._writers_opened = False
        self.start_time = None
        self.session_path = None
        self._writer_thread = None
        return path

    def get_elapsed_time(self) -> float:
        """Return seconds since recording started."""
        if self.start_time is None:
            return 0.0
        return time.monotonic() - self.start_time
