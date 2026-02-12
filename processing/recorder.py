"""Recording module - saves per-camera MP4 files organized by date/time."""

import cv2
import numpy as np
import os
import time
from datetime import datetime
from typing import Dict, Optional

from camera_discovery import CameraInfo


class CameraRecorder:
  """Wraps cv2.VideoWriter for a single camera, lazily initialized on first frame."""

  def __init__(self, output_path: str, fps: float = 30.0):
    self.output_path = output_path
    self.fps = fps
    self.writer: Optional[cv2.VideoWriter] = None
    self.frame_count = 0

  def write_frame(self, frame: np.ndarray) -> None:
    """Write a frame, initializing the writer on first call."""
    if self.writer is None:
      h, w = frame.shape[:2]
      fourcc = cv2.VideoWriter_fourcc(*'mp4v')  # type: ignore[attr-defined]
      self.writer = cv2.VideoWriter(self.output_path, fourcc, self.fps, (w, h))
      if not self.writer.isOpened():
        print(f"  WARNING: Failed to open writer for {self.output_path}")
        return
    self.writer.write(frame)
    self.frame_count += 1

  def release(self) -> None:
    """Release the writer."""
    if self.writer is not None:
      self.writer.release()
      self.writer = None


class RecordingManager:
  """Orchestrates recording of multiple camera streams."""

  def __init__(self, base_dir: str = "recordings"):
    self.base_dir = base_dir
    self.recorders: Dict[int, CameraRecorder] = {}
    self.is_recording = False
    self.start_time: Optional[float] = None
    self.session_path: Optional[str] = None

  def start_recording(self, cameras: list[CameraInfo], fps: float = 30.0) -> str:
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
    print(f"Recording started: {self.session_path}")
    return self.session_path

  def write_frames(self, frames: Dict[int, Optional[np.ndarray]]) -> None:
    """Write frames from all cameras to their respective recorders."""
    if not self.is_recording:
      return
    for camera_id, frame in frames.items():
      if frame is not None and camera_id in self.recorders:
        self.recorders[camera_id].write_frame(frame)

  def stop_recording(self) -> Optional[str]:
    """Release all writers, print summary, return session path."""
    if not self.is_recording:
      return None

    self.is_recording = False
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
    return path

  def get_elapsed_time(self) -> float:
    """Return seconds since recording started."""
    if self.start_time is None:
      return 0.0
    return time.monotonic() - self.start_time
