"""Camera discovery module - ping cameras from system_config.json periodically."""

import json
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import List, Optional
from pathlib import Path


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


class CameraDiscovery:
    """Discovers cameras by pinging IPs from system config."""
    
    def __init__(self, config_path: str = "system_config.json", 
                 discovery_interval: float = 5.0):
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
        
        self._load_config()
    
    def _load_config(self) -> None:
        """Load camera configuration from JSON file."""
        try:
            with open(self.config_path, 'r') as f:
                config = json.load(f)
            
            self.central_node_ip = config.get('central_node', {}).get('ip')
            
            for cam in config.get('cameras', []):
                camera = CameraInfo(
                    id=cam['id'],
                    position=cam['position'],
                    ip=cam['ip'],
                    hostname=cam['hostname'],
                    stream_port=cam['stream_port'],
                    control_port=cam['control_port']
                )
                self.all_cameras.append(camera)
            
            print(f"Loaded {len(self.all_cameras)} cameras from config")
            
        except Exception as e:
            print(f"Error loading config: {e}")
            raise
    
    def _ping_camera(self, camera: CameraInfo) -> bool:
        """Ping a single camera and return True if reachable."""
        try:
            result = subprocess.run(
                ['ping', '-c', '1', '-W', '1', camera.ip],
                capture_output=True,
                text=True,
                timeout=2
            )
            return result.returncode == 0
        except (subprocess.TimeoutExpired, Exception):
            return False
    
    def discover(self) -> List[CameraInfo]:
        """
        Perform one discovery pass and return available cameras.
        
        Returns:
            List of cameras that responded to ping
        """
        available = []
        
        for camera in self.all_cameras:
            camera.available = self._ping_camera(camera)
            if camera.available:
                available.append(camera)
        
        self.available_cameras = available
        return available
    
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
                target=self._discovery_loop,
                daemon=True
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
        print("\n--- Camera Discovery Status ---")
        print(f"Total cameras in config: {len(self.all_cameras)}")
        print(f"Available cameras: {len(self.available_cameras)}")
        
        for cam in self.all_cameras:
            status = "✓ ONLINE" if cam.available else "✗ OFFLINE"
            print(f"  Camera {cam.id} ({cam.hostname} @ {cam.ip}): {status}")
        
        print("------------------------------\n")


if __name__ == "__main__":
    # Test discovery
    discovery = CameraDiscovery()
    
    print("Performing single discovery...")
    available = discovery.discover()
    discovery.print_status()
    
    print(f"\nFound {len(available)} available cameras")
    for cam in available:
        print(f"  - Camera {cam.id}: {cam.position} at {cam.ip}")
