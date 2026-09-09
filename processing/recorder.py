"""Recording module - saves per-camera MP4 files organized by date/time.

Recording happens on a background writer thread so the live pipeline is never
blocked by disk/encode work. Frames are deduplicated by their SEI capture
timestamp (the pipeline may re-read the same frame on a tick) and each file's
fps is calibrated from the capture timestamps so playback matches real time.
"""

import cv2
import os
import queue
import statistics
import threading
import time
from collections import deque
from datetime import datetime
from typing import Dict, Optional

from camera_discovery import CameraInfo


class CameraRecorder:
  """Wraps cv2.VideoWriter for a single camera, lazily initialized once the
  stream's fps has been calibrated from capture timestamps."""

  CALIBRATE_SAMPLES = 15

  def __init__(self, output_path: str, fps: float = 60.0):
    self.output_path = output_path
    self.fps = fps
    self.writer: Optional[cv2.VideoWriter] = None
    self.frame_count = 0
    self.last_capture_ns: Optional[int] = None
    self._samples: deque = deque(maxlen=self.CALIBRATE_SAMPLES)
    self._open_tried = False

  def write_frame(self, frame, capture_ns: Optional[int]) -> None:
    """Write a frame, calibrating fps and deduplicating by capture_ns."""
    if self.writer is not None:
      if capture_ns is not None and self.last_capture_ns is not None:
        if capture_ns <= self.last_capture_ns:
          return
      self.writer.write(frame)
      self.last_capture_ns = capture_ns
      self.frame_count += 1
      return

    if self._open_tried:
      return

    if capture_ns is None:
      return

    self._samples.append(capture_ns)
    if len(self._samples) < self.CALIBRATE_SAMPLES:
      return

    self._open(frame, self._measured_fps())
    if self.writer is not None:
      self.writer.write(frame)
      self.last_capture_ns = capture_ns
      self.frame_count += 1

  def _measured_fps(self) -> float:
    """Stream fps from the median capture_ns delta of the calibration window."""
    samples = list(self._samples)
    deltas = [b - a for a, b in zip(samples, samples[1:]) if b > a]
    if not deltas:
      return self.fps
    median_delta = statistics.median(deltas)
    if median_delta <= 0:
      return self.fps
    return round(1_000_000_000 / median_delta)

  def _open(self, frame, fps: float) -> None:
    h, w = frame.shape[:2]
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")  # type: ignore[attr-defined]
    self.writer = cv2.VideoWriter(self.output_path, fourcc, fps, (w, h))
    self.fps = fps
    if not self.writer.isOpened():
      print(f"  WARNING: Failed to open writer for {self.output_path}")
      self.writer = None
    self._open_tried = True

  def release(self) -> None:
    """Release the writer."""
    if self.writer is not None:
      self.writer.release()
      self.writer = None


class RecordingManager:
  """Orchestrates recording of multiple camera streams on a writer thread."""

  def __init__(self, base_dir: str = "recordings"):
    self.base_dir = base_dir
    self.recorders: Dict[int, CameraRecorder] = {}
    self.is_recording = False
    self.start_time: Optional[float] = None
    self.session_path: Optional[str] = None
    self._write_queue: queue.Queue = queue.Queue(maxsize=600)
    self._writer_thread: Optional[threading.Thread] = None

  def start_recording(self, cameras: list[CameraInfo], fps: float = 60.0) -> str:
    """Create session directory, initialize recorders, return session path."""
    now = datetime.now()
    date_dir = now.strftime("%Y-%m-%d")
    time_dir = now.strftime("%H-%M-%S")
    self.session_path = os.path.join(self.base_dir, date_dir, time_dir)
    os.makedirs(self.session_path, exist_ok=True)

    for camera in cameras:
      filename = f"camera_{camera.id}_{camera.position}.mp4"
      output_path = os.path.join(self.session_path, filename)
      self.recorders[camera.id] = CameraRecorder(output_path, fps=fps)

    self.is_recording = True
    self.start_time = time.monotonic()
    self._write_queue = queue.Queue(maxsize=600)
    self._writer_thread = threading.Thread(target=self._writer_loop, daemon=True)
    self._writer_thread.start()
    print(f"Recording started: {self.session_path}")
    return self.session_path

  def write_frames(self, frame_objs) -> None:
    """Queue frames (Frame objects with .data and .capture_ns) for the writer.

    Recording state is the caller's responsibility; this only writes.
    """
    for camera_id, frame in frame_objs.items():
      if frame is None or camera_id not in self.recorders:
        continue
      self._enqueue((camera_id, frame.data, frame.capture_ns))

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

  def _writer_loop(self) -> None:
    while True:
      item = self._write_queue.get()
      if item is None:
        break
      camera_id, frame, capture_ns = item
      try:
        self.recorders[camera_id].write_frame(frame, capture_ns)
      except Exception as e:  # noqa: BLE001 - keep the thread alive
        print(f"  ERROR writing camera {camera_id}: {e}")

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

    for camera_id, recorder in self.recorders.items():
      recorder.release()
      total_frames += recorder.frame_count

    print(f"Recording stopped: {elapsed:.1f}s, {total_frames} total frames")
    print(f"  Saved to: {self.session_path}")

    path = self.session_path
    self.recorders.clear()
    self.start_time = None
    self.session_path = None
    self._writer_thread = None
    return path

  def get_elapsed_time(self) -> float:
    """Return seconds since recording started."""
    if self.start_time is None:
      return 0.0
    return time.monotonic() - self.start_time