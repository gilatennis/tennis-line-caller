"""Stream receiver module - GStreamer pipeline per camera."""

from abc import ABC, abstractmethod
import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstApp", "1.0")
from gi.repository import Gst, GstApp
import cv2
import numpy as np
import threading
import queue
import time
from typing import Optional, Callable, cast
from dataclasses import dataclass
from camera_discovery import CameraInfo


@dataclass
class Frame:
  """Represents a video frame."""

  camera_id: int
  data: np.ndarray
  timestamp: float


class StreamReceiver(ABC):
  """Abstract base for stream receivers."""

  def __init__(
    self, camera: CameraInfo, frame_callback: Optional[Callable[[Frame], None]] = None
  ):
    self.camera = camera
    self.frame_callback = frame_callback
    self.frame_queue: queue.Queue = queue.Queue(maxsize=5)
    self.is_running = False
    self._frame_count = 0

  @abstractmethod
  def read_next_frame(self) -> Optional[np.ndarray]:
    ...

  @abstractmethod
  def start(self) -> None: ...

  @abstractmethod
  def stop(self) -> None: ...

  def set_paused(self, paused: bool) -> None:
    pass

  def step_forward(self) -> None:
    pass

  def step_backward(self) -> None:
    pass

  def step_forward_n(self, n: int) -> None:
    pass

  def step_backward_n(self, n: int) -> None:
    pass

  def get_frame(self, timeout: float = 0.1) -> Optional[Frame]:
    """Get the latest frame from the queue."""
    try:
      return self.frame_queue.get(timeout=timeout)
    except queue.Empty:
      return None

  def get_frame_count(self) -> int:
    """Get total number of frames received."""
    return self._frame_count

  def __enter__(self):
    """Context manager entry."""
    self.start()
    return self

  def __exit__(self, exc_type, exc_val, exc_tb):
    """Context manager exit."""
    self.stop()


class CameraStreamReceiver(StreamReceiver):
  """Receives RTP/H264 stream from a single camera using GStreamer."""

  def __init__(
    self, camera: CameraInfo, frame_callback: Optional[Callable[[Frame], None]] = None
  ):
    super().__init__(camera, frame_callback)
    self.pipeline: Optional[Gst.Pipeline] = None
    self.appsink: Optional[GstApp.AppSink] = None
    self._pipeline_thread: Optional[threading.Thread] = None
    self._pipeline_running = False

    Gst.init(None)
    self._build_pipeline()

  def _build_pipeline(self) -> None:
    """Build GStreamer pipeline for RTP/H264 reception."""
    pipeline_str = (
      f"udpsrc port={self.camera.stream_port} ! "
      "application/x-rtp,encoding-name=H264,payload=96 ! "
      "rtph264depay ! "
      "avdec_h264 ! "
      "videoconvert ! "
      "video/x-raw,format=BGR ! "
      "appsink name=sink emit-signals=true max-buffers=2 drop=true"
    )

    self.pipeline = cast(Gst.Pipeline, Gst.parse_launch(pipeline_str))
    if not self.pipeline:
      raise RuntimeError(f"Failed to create pipeline for camera {self.camera.id}")

    self.appsink = cast(GstApp.AppSink, self.pipeline.get_by_name("sink"))
    if not self.appsink:
      raise RuntimeError(f"Failed to get appsink for camera {self.camera.id}")

    self.appsink.connect("new-sample", self._on_new_sample)

  def _on_new_sample(self, appsink: GstApp.AppSink) -> Gst.FlowReturn:
    """Callback when new frame is available from appsink."""
    try:
      sample = appsink.pull_sample()
      if not sample:
        return Gst.FlowReturn.ERROR

      buffer = sample.get_buffer()
      caps = sample.get_caps()

      if not buffer or not caps:
        return Gst.FlowReturn.ERROR

      success, mapinfo = buffer.map(Gst.MapFlags.READ)
      if not success:
        return Gst.FlowReturn.ERROR

      try:
        structure = caps.get_structure(0)
        width = structure.get_value("width")
        height = structure.get_value("height")
        if width is None or height is None:
          return Gst.FlowReturn.ERROR

        width = int(width)
        height = int(height)

        frame_data = np.frombuffer(mapinfo.data, dtype=np.uint8)
        frame_data = frame_data.reshape((height, width, 3))

        frame = Frame(
          camera_id=self.camera.id,
          data=frame_data.copy(),
          timestamp=Gst.CLOCK_TIME_NONE,
        )

        try:
          self.frame_queue.put_nowait(frame)
        except queue.Full:
          try:
            self.frame_queue.get_nowait()
            self.frame_queue.put_nowait(frame)
          except queue.Empty:
            pass

        if self.frame_callback:
          self.frame_callback(frame)

        self._frame_count += 1

      finally:
        buffer.unmap(mapinfo)

      return Gst.FlowReturn.OK

    except Exception as e:
      print(f"Error processing frame from camera {self.camera.id}: {e}")
      return Gst.FlowReturn.ERROR

  def _run_pipeline(self) -> None:
    """Run the GStreamer pipeline in a separate thread."""
    assert self.pipeline is not None
    self.pipeline.set_state(Gst.State.PLAYING)

    bus = self.pipeline.get_bus()
    self._pipeline_running = True

    while self._pipeline_running and self.is_running:
      msg = bus.timed_pop_filtered(
        100 * Gst.MSECOND, Gst.MessageType.ERROR | Gst.MessageType.EOS
      )
      if msg:
        if msg.type == Gst.MessageType.ERROR:
          err, debug = msg.parse_error()
          print(f"Camera {self.camera.id} GStreamer error: {err}")
          break
        elif msg.type == Gst.MessageType.EOS:
          print(f"Camera {self.camera.id} end of stream")
          break

  def start(self) -> None:
    """Start receiving stream."""
    if self.is_running:
      return

    self.is_running = True
    self._pipeline_thread = threading.Thread(target=self._run_pipeline, daemon=True)
    self._pipeline_thread.start()

    print(
      f"Started stream receiver for Camera {self.camera.id} "
      f"(port {self.camera.stream_port})"
    )

  def stop(self) -> None:
    """Stop receiving stream."""
    if not self.is_running:
      return

    self.is_running = False
    self._pipeline_running = False

    if self.pipeline:
      self.pipeline.set_state(Gst.State.NULL)

    if self._pipeline_thread and self._pipeline_thread.is_alive():
      self._pipeline_thread.join(timeout=2.0)

    while not self.frame_queue.empty():
      try:
        self.frame_queue.get_nowait()
      except queue.Empty:
        break

    print(
      f"Stopped stream receiver for Camera {self.camera.id} "
      f"(received {self._frame_count} frames)"
    )

  def read_next_frame(self) -> Optional[np.ndarray]:
    frame = self.get_frame(timeout=0)
    return frame.data if frame else None


class VideoFileStreamReceiver(StreamReceiver):
  """Reads video file synchronously. One frame per read_next_frame call."""

  def __init__(
    self,
    camera: CameraInfo,
    video_path: str,
    frame_callback: Optional[Callable[[Frame], None]] = None,
  ):
    super().__init__(camera, frame_callback)
    self.video_path = video_path
    self.cap: Optional[cv2.VideoCapture] = cv2.VideoCapture(video_path)
    self.fps: float = self.cap.get(cv2.CAP_PROP_FPS) if self.cap.isOpened() else 30.0
    self.paused: bool = False
    self._step_frame: Optional[np.ndarray] = None

  def start(self) -> None:
    if self.is_running:
      return
    if self.cap is None or not self.cap.isOpened():
      print(f"Error: Could not open video file: {self.video_path}")
      return
    self.is_running = True
    print(
      f"Started VideoFileStreamReceiver for Camera {self.camera.id} "
      f"({self.video_path}) @ {self.fps:.1f}fps"
    )

  def read_next_frame(self) -> Optional[np.ndarray]:
    if self._step_frame is not None:
      f = self._step_frame
      self._step_frame = None
      return f
    if self.paused:
      return None
    if self.cap is None or not self.cap.isOpened():
      return None
    ret, frame = self.cap.read()
    if not ret:
      return None
    self._frame_count += 1
    return frame.copy()

  def set_paused(self, paused: bool) -> None:
    self.paused = paused

  def step_forward(self) -> None:
    if not self.paused or self.cap is None:
      return
    ret, frame = self.cap.read()
    if ret:
      self._step_frame = frame.copy()
      self._frame_count += 1

  def step_backward(self) -> None:
    if not self.paused or self.cap is None:
      return
    pos = self.cap.get(cv2.CAP_PROP_POS_FRAMES)
    if pos < 2:
      return
    target = pos - 2
    self.cap.set(cv2.CAP_PROP_POS_FRAMES, target)
    ret, frame = self.cap.read()
    if ret:
      self._step_frame = frame.copy()
      self._frame_count += 1

  def stop(self) -> None:
    if not self.is_running:
      return
    self.is_running = False
    if self.cap:
      self.cap.release()
    while not self.frame_queue.empty():
      try:
        self.frame_queue.get_nowait()
      except queue.Empty:
        break
    print(
      f"Stopped VideoFileStreamReceiver for Camera {self.camera.id} "
      f"(played {self._frame_count} frames)"
    )

  def step_forward_n(self, n: int) -> None:
    if not self.paused or self.cap is None:
      return
    pos = self.cap.get(cv2.CAP_PROP_POS_FRAMES)
    total = self.cap.get(cv2.CAP_PROP_FRAME_COUNT)
    target = int(min(pos + n - 1, total - 1))
    if target < pos:
      return
    self.cap.set(cv2.CAP_PROP_POS_FRAMES, target)
    ret, frame = self.cap.read()
    if ret:
      self._step_frame = frame.copy()
      self._frame_count += 1

  def step_backward_n(self, n: int) -> None:
    if not self.paused or self.cap is None:
      return
    pos = self.cap.get(cv2.CAP_PROP_POS_FRAMES)
    target = int(pos - n - 1)
    if target < 0:
      return
    self.cap.set(cv2.CAP_PROP_POS_FRAMES, target)
    ret, frame = self.cap.read()
    if ret:
      self._step_frame = frame.copy()
      self._frame_count += 1


class MultiStreamReceiver:
  """Manages multiple stream receivers for multiple cameras."""

  def __init__(self):
    """Initialize multi-stream receiver."""
    self.receivers: dict[int, StreamReceiver] = {}
    self._frames: dict[int, Optional[np.ndarray]] = {}

  def add_camera(self, camera: CameraInfo) -> CameraStreamReceiver:
    """Add a camera and create its stream receiver."""
    receiver = CameraStreamReceiver(camera)
    self.receivers[camera.id] = receiver
    self._frames[camera.id] = None
    return receiver

  def add_receiver(self, camera_id: int, receiver: StreamReceiver) -> None:
    """Add a pre-built receiver instance."""
    self.receivers[camera_id] = receiver
    self._frames[camera_id] = None

  def add_cameras(self, cameras: list[CameraInfo]) -> None:
    """Add multiple cameras."""
    for camera in cameras:
      self.add_camera(camera)

  def start_all(self) -> None:
    """Start all stream receivers."""
    for receiver in self.receivers.values():
      receiver.start()

  def stop_all(self) -> None:
    """Stop all stream receivers."""
    for receiver in self.receivers.values():
      receiver.stop()
    self.receivers.clear()
    self._frames.clear()

  def update_frames(self) -> None:
    """Update internal frame cache from all receivers."""
    for camera_id, receiver in self.receivers.items():
      frame_data = receiver.read_next_frame()
      if frame_data is not None:
        self._frames[camera_id] = frame_data

  def get_frame(self, camera_id: int) -> Optional[np.ndarray]:
    """Get the latest frame for a specific camera."""
    return self._frames.get(camera_id)

  def get_all_frames(self) -> dict[int, Optional[np.ndarray]]:
    """Get all latest frames."""
    return self._frames.copy()

  def get_camera_count(self) -> int:
    """Get number of cameras being received."""
    return len(self.receivers)

  def set_paused(self, paused: bool) -> None:
    for receiver in self.receivers.values():
      receiver.set_paused(paused)

  def step_forward(self) -> None:
    for receiver in self.receivers.values():
      receiver.step_forward()

  def step_backward(self) -> None:
    for receiver in self.receivers.values():
      receiver.step_backward()

  def step_forward_n(self, n: int) -> None:
    for receiver in self.receivers.values():
      receiver.step_forward_n(n)

  def step_backward_n(self, n: int) -> None:
    for receiver in self.receivers.values():
      receiver.step_backward_n(n)


if __name__ == "__main__":
  # Test stream receiver
  from camera_discovery import CameraDiscovery
  import time

  discovery = CameraDiscovery()
  available = discovery.discover()

  if available:
    print(f"\nTesting stream receiver with {len(available)} cameras...")

    # Create receivers for all available cameras
    receivers = MultiStreamReceiver()
    receivers.add_cameras(available)

    # Start all
    receivers.start_all()

    # Collect frames for 5 seconds
    start_time = time.time()
    while time.time() - start_time < 5:
      receivers.update_frames()
      frames = receivers.get_all_frames()
      print(
        f"\rFrames received: "
        + " | ".join(
          [f"Cam{k}: {'✓' if v is not None else '✗'}" for k, v in frames.items()]
        ),
        end="",
      )
      time.sleep(0.1)

    print("\n\nStopping receivers...")
    receivers.stop_all()
    print("Done!")
  else:
    print("No cameras available for testing")
