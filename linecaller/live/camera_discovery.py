"""Camera discovery: find the Pis listed in cameras.json and check health.

Uses the broadcast "discover sync" status protocol (camera_status.py): Pis are
found on whatever network they're on, and their clocks follow this machine's
SNTP server. Commands go to the address each Pi answered from. Pis that don't
answer are pinged at their address hints, so old-firmware Pis are still found."""

import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from linecaller.live import camera_status as cs


@dataclass
class CameraInfo:
    """Represents a discovered camera."""

    id: int
    position: str
    ip: Optional[str]  # where the Pi answered from (else a hint); None = unknown
    hostname: str
    stream_port: int
    control_port: int
    available: bool = False
    health: Optional[cs.CameraHealth] = None


class CameraDiscovery:
    """Discovers the cameras in cameras.json by broadcast."""

    def __init__(
        self,
        config_path: str = "cameras.json",
        discovery_interval: float = 5.0,
        claim_clock: bool = True,
    ):
        """
        Initialize camera discovery.

        Args:
            config_path: Path to cameras.json (a legacy system_config.json works too)
            discovery_interval: Seconds between discovery checks when not streaming
            claim_clock: make the Pis' clocks follow this machine (set when this
                process serves SNTP on :4123, as main.py does)
        """
        self.config_path = Path(config_path)
        self.discovery_interval = discovery_interval
        self.claim_clock = claim_clock
        self.expected: List[cs.ExpectedCamera] = []
        self.all_cameras: List[CameraInfo] = []
        self.available_cameras: List[CameraInfo] = []
        self._discovery_thread: Optional[threading.Thread] = None
        self._stop_discovery = threading.Event()
        self._is_streaming = threading.Event()
        self._lock = threading.Lock()
        self._snapshot: dict = {"updated": 0, "cameras": []}

        self._load_config()

    def _load_config(self) -> None:
        """Load camera identities from the config file."""
        with open(self.config_path, "r") as f:
            config = json.load(f)
        default_control = config.get("control_port", cs.CONTROL_PORT)
        self.expected = cs.parse_expected(config)
        by_host = {c["hostname"]: c for c in config.get("cameras", [])}
        for e in self.expected:
            self.all_cameras.append(
                CameraInfo(
                    id=e.id,
                    position=e.position,
                    ip=e.ips[0] if e.ips else None,
                    hostname=e.hostname,
                    stream_port=e.stream_port or 0,
                    control_port=by_host[e.hostname].get("control_port", default_control),
                )
            )
        if not self.all_cameras:
            raise RuntimeError(f"no cameras in {self.config_path}")
        print(f"Loaded {len(self.all_cameras)} cameras from {self.config_path}")

    def discover(self) -> List[CameraInfo]:
        """One discovery pass: broadcast "discover sync", ping silent Pis.

        A camera is available if its program answered, or (old firmware) if the
        Pi answers ping. Its ip becomes the address it answered from.
        """
        health = cs.collect(self.expected, claim_clock=self.claim_clock)
        by_host = {h.hostname: h for h in health}
        available = []
        for camera in self.all_cameras:
            h = by_host.get(camera.hostname)
            camera.health = h
            if h and h.addr and (h.status is not None or h.pingable):
                camera.ip = h.addr
            camera.available = bool(h and camera.ip and (h.status is not None or h.pingable))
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
            self._discovery_thread = threading.Thread(target=self._discovery_loop, daemon=True)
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
