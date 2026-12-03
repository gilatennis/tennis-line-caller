"""Camera discovery: find the Pis listed in system_config.json and check health.

Uses the broadcast "discover" status protocol (camera_status.py); Pis that
don't answer are pinged, so old-firmware Pis are still found."""

import json
import threading
import time
from dataclasses import dataclass
from typing import List, Optional

import camera_status as cs
from pathlib import Path
import socket


@dataclass
class CameraInfo:
  """Represents a discovered camera."""

  id: int
  position: str
  ip: str
  hostname: str
  stream_port: int
  control_port: int
  available: bool = False
  health: Optional[cs.CameraHealth] = None


class CameraDiscovery:
  """Discovers cameras by pinging IPs from system config."""

  def __init__(
    self, config_path: str = "system_config.json", discovery_interval: float = 5.0
  ):
    """
    Initialize camera discovery.

    Args:
        config_path: Path to system_config.json
        discovery_interval: Seconds between discovery checks when not streaming
    """
    self.config_path = Path(config_path)
    self.discovery_interval = discovery_interval
    self.central_node_ip: Optional[str] = None
    self.all_cameras: List[CameraInfo] = []
    self.available_cameras: List[CameraInfo] = []
    self._discovery_thread: Optional[threading.Thread] = None
    self._stop_discovery = threading.Event()
    self._is_streaming = threading.Event()
    self._lock = threading.Lock()
    self._snapshot: dict = {"updated": 0, "cameras": []}

    self._load_config()

  def _load_config(self) -> None:
    """Load camera configuration from JSON file."""
    try:
      with open(self.config_path, "r") as f:
        config = json.load(f)

      # INFO: this should be this machine's IP running this script
      self.central_node_ip = config.get("central_node", {}).get("ip")

      # Validate central_node_ip matches interface that reaches cameras
      cameras = config.get("cameras", [])
      if not cameras:
        raise RuntimeError("No cameras in config to validate IP against")
      probe_ip = cameras[0]["ip"]
      s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
      s.connect((probe_ip, 1))
      local_ip_address = s.getsockname()[0]
      if local_ip_address != self.central_node_ip:
        raise RuntimeError(
          f"IP mismatch: config central_node_ip ({self.central_node_ip}) "
          f"does not match this machine's IP ({local_ip_address}). "
          f"Cameras central_node_ip is out of sync."
        )

      for cam in config.get("cameras", []):
        camera = CameraInfo(
          id=cam["id"],
          position=cam["position"],
          ip=cam["ip"],
          hostname=cam["hostname"],
          stream_port=cam["stream_port"],
          control_port=cam["control_port"],
        )
        self.all_cameras.append(camera)

      print(f"Loaded {len(self.all_cameras)} cameras from config")

    except Exception as e:
      print(f"Error loading config: {e}")
      raise

  def discover(self) -> List[CameraInfo]:
    """One discovery pass: broadcast "discover", ping silent Pis.

    A camera is available if its program answered, or (old firmware) if the
    Pi answers ping.
    """
    expected = [
      cs.ExpectedCamera(c.id, c.position, c.hostname, c.ip, c.stream_port)
      for c in self.all_cameras
    ]
    health = cs.collect(expected)
    by_host = {h.hostname: h for h in health}
    available = []
    for camera in self.all_cameras:
      h = by_host.get(camera.hostname)
      camera.health = h
      camera.available = bool(h and (h.status is not None or h.pingable))
      if camera.available:
        available.append(camera)

    self.available_cameras = available
    with self._lock:
      self._snapshot = {
        "updated": time.time(),
        "paused": self._is_streaming.is_set(),
        "cameras": [h.to_dict() for h in health],
      }
    return available

  def snapshot(self) -> dict:
    """Latest health snapshot (for the status web page)."""
    with self._lock:
      return dict(self._snapshot, paused=self._is_streaming.is_set())

  def _discovery_loop(self) -> None:
    """Background thread: periodically discover cameras when not streaming."""
    while not self._stop_discovery.is_set():
      if not self._is_streaming.is_set():
        self.discover()
        time.sleep(self.discovery_interval)
      else:
        # While streaming, wait but check stop event more frequently
        time.sleep(0.5)

  def start_periodic_discovery(self) -> None:
    """Start background discovery thread."""
    if self._discovery_thread is None or not self._discovery_thread.is_alive():
      self._stop_discovery.clear()
      self._discovery_thread = threading.Thread(
        target=self._discovery_loop, daemon=True
      )
      self._discovery_thread.start()
      print("Started periodic camera discovery")

  def stop_periodic_discovery(self) -> None:
    """Stop background discovery thread."""
    self._stop_discovery.set()
    if self._discovery_thread and self._discovery_thread.is_alive():
      self._discovery_thread.join(timeout=1.0)
      print("Stopped periodic camera discovery")

  def set_streaming_state(self, is_streaming: bool) -> None:
    """
    Notify discovery whether streaming is active.
    When streaming, discovery pauses to avoid network interference.

    Args:
        is_streaming: True if actively receiving streams
    """
    if is_streaming:
      self._is_streaming.set()
    else:
      self._is_streaming.clear()

  def get_camera_by_id(self, camera_id: int) -> Optional[CameraInfo]:
    """Get camera info by ID."""
    for cam in self.all_cameras:
      if cam.id == camera_id:
        return cam
    return None

  def print_status(self) -> None:
    """Print current discovery status."""
    health = [c.health for c in self.all_cameras if c.health is not None]
    print("\n--- Camera Status ---")
    print(cs.format_table(health) if health else "(no discovery pass yet)")
    print("---------------------\n")


if __name__ == "__main__":
  # Test discovery
  discovery = CameraDiscovery()

  print("Performing single discovery...")
  available = discovery.discover()
  discovery.print_status()

  print(f"\nFound {len(available)} available cameras")
  for cam in available:
    print(f"  - Camera {cam.id}: {cam.position} at {cam.ip}")
