"""Stream receiver module - GStreamer pipeline per camera."""

import gi
gi.require_version('Gst', '1.0')
gi.require_version('GstApp', '1.0')
from gi.repository import Gst, GstApp
import numpy as np
import threading
import queue
from typing import Optional, Callable
from dataclasses import dataclass
from camera_discovery import CameraInfo


@dataclass
class Frame:
    """Represents a video frame."""
    camera_id: int
    data: np.ndarray
    timestamp: float


class StreamReceiver:
    """Receives RTP/H264 stream from a single camera using GStreamer."""
    
    def __init__(self, camera: CameraInfo, 
                 frame_callback: Optional[Callable[[Frame], None]] = None):
        """
        Initialize stream receiver for a camera.
        
        Args:
            camera: CameraInfo object
            frame_callback: Optional callback for each frame
        """
        self.camera = camera
        self.frame_callback = frame_callback
        self.frame_queue: queue.Queue = queue.Queue(maxsize=5)
        self.is_running = False
        self.pipeline: Optional[Gst.Pipeline] = None
        self.appsink: Optional[GstApp.AppSink] = None
        self._pipeline_thread: Optional[threading.Thread] = None
        self._frame_count = 0
        
        # Initialize GStreamer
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
        
        self.pipeline = Gst.parse_launch(pipeline_str)
        if not self.pipeline:
            raise RuntimeError(f"Failed to create pipeline for camera {self.camera.id}")
        
        self.appsink = self.pipeline.get_by_name("sink")
        if not self.appsink:
            raise RuntimeError(f"Failed to get appsink for camera {self.camera.id}")
        
        # Connect to new-sample signal
        self.appsink.connect("new-sample", self._on_new_sample)
    
    def _on_new_sample(self, appsink: GstApp.AppSink) -> Gst.FlowReturn:
        """Callback when new frame is available from appsink."""
        try:
            sample = appsink.pull_sample()
            if not sample:
                return Gst.FlowReturn.ERROR
            
            buffer = sample.get_buffer()
            caps = sample.get_caps()
            
            # Get buffer data
            success, mapinfo = buffer.map(Gst.MapFlags.READ)
            if not success:
                return Gst.FlowReturn.ERROR
            
            try:
                # Get frame dimensions from caps
                structure = caps.get_structure(0)
                width = structure.get_value("width")
                height = structure.get_value("height")
                
                # Convert to numpy array
                frame_data = np.frombuffer(mapinfo.data, dtype=np.uint8)
                frame_data = frame_data.reshape((height, width, 3))
                
                # Create Frame object
                frame = Frame(
                    camera_id=self.camera.id,
                    data=frame_data.copy(),  # Copy to avoid buffer issues
                    timestamp=Gst.CLOCK_TIME_NONE
                )
                
                # Add to queue (drop old frames if full)
                try:
                    self.frame_queue.put_nowait(frame)
                except queue.Full:
                    try:
                        self.frame_queue.get_nowait()  # Drop oldest
                        self.frame_queue.put_nowait(frame)
                    except queue.Empty:
                        pass
                
                # Call callback if provided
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
        self.pipeline.set_state(Gst.State.PLAYING)
        
        # Run GLib main loop for this pipeline
        from gi.repository import GLib
        loop = GLib.MainLoop()
        
        # Connect bus messages
        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        
        def on_message(bus, message):
            if message.type == Gst.MessageType.ERROR:
                err, debug = message.parse_error()
                print(f"Camera {self.camera.id} GStreamer error: {err}")
                loop.quit()
            elif message.type == Gst.MessageType.EOS:
                print(f"Camera {self.camera.id} end of stream")
                loop.quit()
        
        bus.connect("message", on_message)
        
        # Store loop reference so we can quit it
        self._main_loop = loop
        
        try:
            loop.run()
        except Exception as e:
            print(f"Pipeline loop error for camera {self.camera.id}: {e}")
    
    def start(self) -> None:
        """Start receiving stream."""
        if self.is_running:
            return
        
        self.is_running = True
        self._pipeline_thread = threading.Thread(target=self._run_pipeline, daemon=True)
        self._pipeline_thread.start()
        
        print(f"Started stream receiver for Camera {self.camera.id} "
              f"(port {self.camera.stream_port})")
    
    def stop(self) -> None:
        """Stop receiving stream."""
        if not self.is_running:
            return
        
        self.is_running = False
        
        # Stop the main loop
        if hasattr(self, '_main_loop'):
            self._main_loop.quit()
        
        # Stop pipeline
        if self.pipeline:
            self.pipeline.set_state(Gst.State.NULL)
        
        # Wait for thread
        if self._pipeline_thread and self._pipeline_thread.is_alive():
            self._pipeline_thread.join(timeout=2.0)
        
        # Clear queue
        while not self.frame_queue.empty():
            try:
                self.frame_queue.get_nowait()
            except queue.Empty:
                break
        
        print(f"Stopped stream receiver for Camera {self.camera.id} "
              f"(received {self._frame_count} frames)")
    
    def get_frame(self, timeout: float = 0.1) -> Optional[Frame]:
        """
        Get the latest frame from the queue.
        
        Args:
            timeout: Maximum time to wait for a frame
            
        Returns:
            Frame object or None if no frame available
        """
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


class MultiStreamReceiver:
    """Manages multiple stream receivers for multiple cameras."""
    
    def __init__(self):
        """Initialize multi-stream receiver."""
        self.receivers: dict[int, StreamReceiver] = {}
        self._frames: dict[int, Optional[np.ndarray]] = {}
    
    def add_camera(self, camera: CameraInfo) -> StreamReceiver:
        """Add a camera and create its stream receiver."""
        receiver = StreamReceiver(camera)
        self.receivers[camera.id] = receiver
        self._frames[camera.id] = None
        return receiver
    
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
            frame = receiver.get_frame(timeout=0)
            if frame is not None:
                self._frames[camera_id] = frame.data
    
    def get_frame(self, camera_id: int) -> Optional[np.ndarray]:
        """Get the latest frame for a specific camera."""
        return self._frames.get(camera_id)
    
    def get_all_frames(self) -> dict[int, Optional[np.ndarray]]:
        """Get all latest frames."""
        return self._frames.copy()
    
    def get_camera_count(self) -> int:
        """Get number of cameras being received."""
        return len(self.receivers)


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
            print(f"\rFrames received: " + 
                  " | ".join([f"Cam{k}: {'✓' if v is not None else '✗'}" 
                             for k, v in frames.items()]), end="")
            time.sleep(0.1)
        
        print("\n\nStopping receivers...")
        receivers.stop_all()
        print("Done!")
    else:
        print("No cameras available for testing")
