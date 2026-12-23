"""Stream receiver module - GStreamer pipeline per camera."""

import queue
import threading
import time
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, cast

import cv2
import gi
import numpy as np

from linecaller.live.camera_discovery import CameraInfo
from linecaller.live.raw_recorder import RawStats, RawStreamWriter
from linecaller.live.sei_timestamp import CaptureTimestampExtractor
from linecaller.live.synchronizer import SyncStrategy

gi.require_version("Gst", "1.0")
gi.require_version("GstApp", "1.0")
from gi.repository import Gst, GstApp  # noqa: E402  (after gi.require_version)

# Must match the fps cameras_cpp streams at (cameras_cpp/src/main.cpp).
DEFAULT_LIVE_FPS = 60.0


UDP_BUFFER_BYTES = 4 * 1024 * 1024


@dataclass
class Frame:
    """Represents a video frame.

    capture_ns: realtime wall-clock capture timestamp (nanoseconds) carried by
    the camera's H.264 SEI NAL. Falls back to arrival time when unavailable.
    """

    camera_id: int
    data: np.ndarray
    timestamp: float
    capture_ns: Optional[int] = None


class StreamReceiver(ABC):
    """Abstract base for stream receivers."""

    def __init__(self, camera: CameraInfo):
        self.camera = camera
        self.frame_queue: queue.Queue = queue.Queue(maxsize=5)
        self.is_running = False
        self._frame_count = 0
        self._offset_samples: deque = deque(maxlen=30)
        self._diag_fps_start: Optional[float] = None
        self._diag_fps_count: int = 0
        # Live cameras stream at cameras_cpp's rate (60fps, cameras_cpp/src/main.cpp).
        # The timestamp grid sizes its slots from this; override with --stream-fps.
        # File receivers override it with the file's fps.
        self.fps: float = DEFAULT_LIVE_FPS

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

    def diag_info(self) -> tuple[Optional[float], float]:
        """Return (median_clock_offset_ms, fps) for diagnostics.

        median_clock_offset_ms = median of (capture_ns - arrival_ns) over recent
        frames, in ms. A synced camera shows roughly -400ms (jitterbuffer latency);
        an unsynced camera shows its true clock skew. Returns None for offset when
        no SEI-derived samples are available.
        """
        offset = None
        if self._offset_samples:
            offset = float(sorted(self._offset_samples)[len(self._offset_samples) // 2])
        now = time.time()
        if self._diag_fps_start is None:
            self._diag_fps_start = now
            self._diag_fps_count = self._frame_count
            fps = 0.0
        else:
            elapsed = now - self._diag_fps_start
            if elapsed >= 0.5:
                fps = (self._frame_count - self._diag_fps_count) / elapsed
                self._diag_fps_start = now
                self._diag_fps_count = self._frame_count
            else:
                fps = 0.0
        return (offset, fps)

    def __enter__(self):
        """Context manager entry."""
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        self.stop()


class CameraStreamReceiver(StreamReceiver):
    """Receives RTP/H264 stream from a single camera using GStreamer."""

    def __init__(self, camera: CameraInfo):
        super().__init__(camera)
        self.pipeline: Optional[Gst.Pipeline] = None
        self.appsink: Optional[GstApp.AppSink] = None
        self._pipeline_thread: Optional[threading.Thread] = None
        self._pipeline_running = False
        self.extractor = CaptureTimestampExtractor()
        self._writer: Optional[RawStreamWriter] = None
        self._writer_lock = threading.Lock()

        Gst.init(None)
        self._build_pipeline()

    def _build_pipeline(self) -> None:
        """Build GStreamer pipeline for RTP/H264 reception."""
        pipeline_str = (
            # A keyframe arrives as a burst of ~100 packets (140 KB at 1400 B each). The kernel's
            # default socket buffer (212 KB, ~90 packets after per-packet overhead) overflowed on
            # it, and the decoder lost frames until it recovered. 4 MB; Linux caps it at rmem_max.
            f"udpsrc port={self.camera.stream_port} buffer-size={UDP_BUFFER_BYTES} ! "
            # No payload= in caps: the camera (uvgRTP) uses dynamic payload type 106.
            # Hardcoding 96 broke negotiation and delivered 0 frames.
            "application/x-rtp,encoding-name=H264 ! "
            # rtpjitterbuffer absorbs Wi-Fi latency spikes so frame delivery stays
            # smooth. Latency is a constant per-camera delay; cross-camera sync is
            # keyed on the SEI capture_ns and is unaffected. Raise if blinks persist.
            "rtpjitterbuffer latency=400 ! "
            "rtph264depay name=depay ! "
            "tee name=t "
            # Display/detection branch: may drop frames, never affects recording.
            "t. ! queue leaky=downstream max-size-buffers=4 ! "
            "avdec_h264 ! "
            "videoconvert ! "
            "video/x-raw,format=BGR ! "
            "appsink name=sink emit-signals=true sync=false max-buffers=2 drop=true "
            # Record branch: whole access units, saved as received (no re-encode).
            # Unbounded queue so a slow disk write never stalls the display branch.
            "t. ! queue max-size-buffers=0 max-size-time=0 max-size-bytes=0 ! "
            "h264parse config-interval=-1 ! "
            "video/x-h264,stream-format=byte-stream,alignment=au ! "
            "appsink name=rec emit-signals=true sync=false drop=false"
        )

        self.pipeline = cast(Gst.Pipeline, Gst.parse_launch(pipeline_str))
        if not self.pipeline:
            raise RuntimeError(f"Failed to create pipeline for camera {self.camera.id}")

        self.appsink = cast(GstApp.AppSink, self.pipeline.get_by_name("sink"))
        if not self.appsink:
            raise RuntimeError(f"Failed to get appsink for camera {self.camera.id}")

        self.appsink.connect("new-sample", self._on_new_sample)

        rec = cast(GstApp.AppSink, self.pipeline.get_by_name("rec"))
        rec.connect("new-sample", self._on_record_sample)

        depay = cast(Gst.Element, self.pipeline.get_by_name("depay"))
        if depay is not None:
            depay_pad = depay.get_static_pad("src")
            self.extractor.attach(depay_pad)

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

                now_ns = time.time_ns()
                capture_ns = self.extractor.capture_ns_for(buffer.pts) or now_ns
                if capture_ns != now_ns:
                    self._offset_samples.append(capture_ns - now_ns)
                frame = Frame(
                    camera_id=self.camera.id,
                    data=frame_data.copy(),
                    timestamp=now_ns,
                    capture_ns=capture_ns,
                )

                try:
                    self.frame_queue.put_nowait(frame)
                except queue.Full:
                    try:
                        self.frame_queue.get_nowait()
                        self.frame_queue.put_nowait(frame)
                    except queue.Empty:
                        pass

                self._frame_count += 1

            finally:
                buffer.unmap(mapinfo)

            return Gst.FlowReturn.OK

        except Exception as e:
            print(f"Error processing frame from camera {self.camera.id}: {e}")
            return Gst.FlowReturn.ERROR

    def _on_record_sample(self, appsink: GstApp.AppSink) -> Gst.FlowReturn:
        """Record branch: hand each access unit to the writer, if recording."""
        sample = appsink.pull_sample()
        if not sample:
            return Gst.FlowReturn.OK
        with self._writer_lock:
            writer = self._writer
            if writer is None:
                return Gst.FlowReturn.OK
            buffer = sample.get_buffer()
            success, mapinfo = buffer.map(Gst.MapFlags.READ)
            if not success:
                return Gst.FlowReturn.OK
            try:
                pts = buffer.pts if buffer.pts != Gst.CLOCK_TIME_NONE else None
                keyframe = not buffer.has_flags(Gst.BufferFlags.DELTA_UNIT)
                writer.write_au(bytes(mapinfo.data), pts, keyframe)
            except Exception as e:  # never let a write error kill the stream
                print(f"Camera {self.camera.id} record error: {e}")
            finally:
                buffer.unmap(mapinfo)
        return Gst.FlowReturn.OK

    def start_recording(self, h264_path: Path, sidecar_path: Path) -> None:
        """Start saving this camera's H.264 (from the next keyframe)."""
        with self._writer_lock:
            if self._writer is not None:
                self._writer.close()
            self._writer = RawStreamWriter(h264_path, sidecar_path, self.extractor.capture_ns_exact)

    def stop_recording(self) -> RawStats:
        """Stop saving; return what was written."""
        with self._writer_lock:
            writer, self._writer = self._writer, None
        if writer is None:
            return RawStats(0, 0, 0, None, None)
        return writer.close()

    def _run_pipeline(self) -> None:
        """Run the GStreamer pipeline in a separate thread."""
        assert self.pipeline is not None
        self.pipeline.set_state(Gst.State.PLAYING)

        bus = self.pipeline.get_bus()
        self._pipeline_running = True

        while self._pipeline_running and self.is_running:
            msg = bus.timed_pop_filtered(100 * Gst.MSECOND, Gst.MessageType.ERROR | Gst.MessageType.EOS)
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

        print(f"Started stream receiver for Camera {self.camera.id} (port {self.camera.stream_port})")

    def stop(self) -> None:
        """Stop receiving stream."""
        if not self.is_running:
            return

        self.is_running = False
        self._pipeline_running = False
        self.stop_recording()  # closes the files if a take is still open

        if self.pipeline:
            self.pipeline.set_state(Gst.State.NULL)

        if self._pipeline_thread and self._pipeline_thread.is_alive():
            self._pipeline_thread.join(timeout=2.0)

        while not self.frame_queue.empty():
            try:
                self.frame_queue.get_nowait()
            except queue.Empty:
                break

        print(f"Stopped stream receiver for Camera {self.camera.id} (received {self._frame_count} frames)")


class VideoFileStreamReceiver(StreamReceiver):
    """Reads a video file synchronously: one frame per get_frame call."""

    def __init__(
        self,
        camera: CameraInfo,
        video_path: str,
    ):
        super().__init__(camera)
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
        print(f"Started VideoFileStreamReceiver for Camera {self.camera.id} ({self.video_path}) @ {self.fps:.1f}fps")

    def get_frame(self, timeout: float = 0.1) -> Optional[Frame]:
        """Read the next frame (honoring pause/stepping) as a Frame."""
        return self._next_frame()

    def _next_frame(self) -> Optional[Frame]:
        data = None
        if self._step_frame is not None:
            data = self._step_frame
            self._step_frame = None
        elif not self.paused and self.cap is not None and self.cap.isOpened():
            ret, frame = self.cap.read()
            if ret:
                data = frame.copy()
                self._frame_count += 1
        if data is None:
            return None
        return Frame(
            camera_id=self.camera.id,
            data=data,
            timestamp=time.time_ns(),
            capture_ns=self._capture_ns(),
        )

    def _capture_ns(self) -> int:
        """Realtime capture timestamp (ns) for the current frame.

        Derived from the file-relative position (CAP_PROP_POS_MSEC). Recordings
        are written frame-aligned per camera, so frame *i* in every file is the
        same real-world instant.
        """
        if self.cap is None:
            return time.time_ns()
        pos_ms = self.cap.get(cv2.CAP_PROP_POS_MSEC)
        # The first frame sits at 0ms; it must not fall back to wall-clock time,
        # or the grid synchronizer seeds there and drops every later frame.
        if pos_ms is not None and pos_ms >= 0:
            return int(pos_ms * 1_000_000)
        return time.time_ns()

    def set_paused(self, paused: bool) -> None:
        self.paused = paused

    def step_forward(self) -> None:
        if self.cap is None:
            return
        self._step_at(int(self.cap.get(cv2.CAP_PROP_POS_FRAMES)))

    def step_backward(self) -> None:
        if self.cap is None:
            return
        self._step_at(int(self.cap.get(cv2.CAP_PROP_POS_FRAMES)) - 2)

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
        print(f"Stopped VideoFileStreamReceiver for Camera {self.camera.id} (played {self._frame_count} frames)")

    def step_forward_n(self, n: int) -> None:
        if self.cap is None:
            return
        pos = int(self.cap.get(cv2.CAP_PROP_POS_FRAMES))
        total = int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT))
        self._step_at(min(pos + n - 1, total - 1))

    def step_backward_n(self, n: int) -> None:
        if self.cap is None:
            return
        self._step_at(int(self.cap.get(cv2.CAP_PROP_POS_FRAMES)) - n - 1)

    def _step_at(self, target: int) -> None:
        if not self.paused or self.cap is None or target < 0:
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
        self._frame_objs: dict[int, Optional[Frame]] = {}

    def add_camera(self, camera: CameraInfo) -> CameraStreamReceiver:
        """Add a camera and create its stream receiver."""
        receiver = CameraStreamReceiver(camera)
        self.receivers[camera.id] = receiver
        self._frame_objs[camera.id] = None
        return receiver

    def add_receiver(self, camera_id: int, receiver: StreamReceiver) -> None:
        """Add a pre-built receiver instance."""
        self.receivers[camera_id] = receiver
        self._frame_objs[camera_id] = None

    def add_cameras(self, cameras: list[CameraInfo]) -> None:
        """Add multiple cameras."""
        for camera in cameras:
            self.add_camera(camera)

    def start_all(self) -> None:
        """Start all stream receivers."""
        for receiver in self.receivers.values():
            receiver.start()

    def stop_all(self) -> None:
        """Stop all stream receivers; one that fails does not keep the others running."""
        for camera_id, receiver in self.receivers.items():
            try:
                receiver.stop()
            except Exception as e:
                print(f"Camera {camera_id}: could not stop its receiver: {e!r}")
        self.receivers.clear()
        self._frame_objs.clear()

    def update_frames(self, synchronizer: Optional[SyncStrategy] = None) -> list[Frame]:
        """Pull available frames into the cache and feed an optional synchronizer.

        Returns the frames pulled this call (new arrivals), so callers can record
        or process each incoming frame exactly once.
        """
        pulled: list[Frame] = []
        for camera_id, receiver in self.receivers.items():
            frame = receiver.get_frame(timeout=0)
            if frame is not None:
                self._frame_objs[camera_id] = frame
                pulled.append(frame)
                if synchronizer is not None:
                    synchronizer.on_frame(frame)
        return pulled

    def get_all_frame_objs(self) -> dict[int, Optional[Frame]]:
        """Get the latest Frame per camera (None if none seen yet)."""
        return self._frame_objs.copy()

    def get_fps(self) -> float:
        """Stream fps of the first receiver that reports one, else DEFAULT_LIVE_FPS."""
        for receiver in self.receivers.values():
            fps = getattr(receiver, "fps", None)
            if fps:
                return float(fps)
        return DEFAULT_LIVE_FPS

    def diag_info(self) -> dict[int, tuple[Optional[float], float]]:
        """Per-camera (median_clock_offset_ms, fps) diagnostic info."""
        info = {}
        for camera_id, receiver in self.receivers.items():
            if hasattr(receiver, "diag_info"):
                info[camera_id] = receiver.diag_info()
        return info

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
    import time

    from linecaller.live.camera_discovery import CameraDiscovery
    from linecaller.live.synchronizer import MedianTargetSynchronizer

    discovery = CameraDiscovery()
    available = discovery.discover()

    if available:
        print(f"\nTesting stream receiver with {len(available)} cameras...")

        # Create receivers for all available cameras
        receivers = MultiStreamReceiver()
        receivers.add_cameras(available)
        synchronizer = MedianTargetSynchronizer()

        # Start all
        receivers.start_all()

        # Collect frames for 5 seconds
        start_time = time.time()
        while time.time() - start_time < 5:
            receivers.update_frames(synchronizer)
            frames = receivers.get_all_frame_objs()
            print(
                "\rFrames received: "
                + " | ".join([f"Cam{k}: {'✓' if v is not None else '✗'}" for k, v in frames.items()]),
                end="",
            )
            time.sleep(0.1)

        print("\n\nStopping receivers...")
        receivers.stop_all()
        print("Done!")
    else:
        print("No cameras available for testing")
