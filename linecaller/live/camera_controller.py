"""Camera controller module - send UDP commands to cameras."""

import socket
from typing import List, Optional
from linecaller.live.camera_discovery import CameraInfo

GAIN_MIN = 1.0
GAIN_MAX = 15.5
EXPOSURE_MIN = 29
EXPOSURE_MAX = 11000


class CameraController:
  """Sends UDP control commands to cameras."""

  def __init__(self, timeout: float = 2.0):
    """
    Initialize camera controller.

    Args:
      timeout: Socket timeout in seconds for sending commands
    """
    self.timeout = timeout
    self._socket: Optional[socket.socket] = None
    self._init_socket()

  def _init_socket(self) -> None:
    """Initialize UDP socket."""
    self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    self._socket.settimeout(self.timeout)

  def send_command(self, camera: CameraInfo, command: str) -> bool:
    """
    Send a command to a single camera.

    Args:
      camera: Camera to send command to
      command: Command string ('play', 'stop', 'quit')

    Returns:
      True if command sent successfully
    """
    assert self._socket is not None
    if not camera.ip:
      print(f"Cannot send '{command}' to Camera {camera.id}: address unknown (not discovered)")
      return False
    try:
      message = command.encode("utf-8")
      self._socket.sendto(message, (camera.ip, camera.control_port))
      print(
        f"Sent '{command}' to Camera {camera.id} ({camera.hostname} @ {camera.ip}:{camera.control_port})"
      )
      return True
    except Exception as e:
      print(f"Failed to send '{command}' to Camera {camera.id}: {e}")
      return False

  def send_command_to_all(self, cameras: List[CameraInfo], command: str) -> int:
    """
    Send a command to all cameras in the list.

    Args:
      cameras: List of cameras to send command to
      command: Command string ('play', 'stop', 'quit')

    Returns:
      Number of cameras successfully reached
    """
    success_count = 0
    for camera in cameras:
      if self.send_command(camera, command):
        success_count += 1

    print(f"Command '{command}' sent to {success_count}/{len(cameras)} cameras")
    return success_count

  def start_streaming(self, cameras: List[CameraInfo]) -> int:
    """Send 'play' command to all cameras."""
    return self.send_command_to_all(cameras, "play")

  def stop_streaming(self, cameras: List[CameraInfo]) -> int:
    """Send 'stop' command to all cameras."""
    return self.send_command_to_all(cameras, "stop")

  def quit_cameras(self, cameras: List[CameraInfo]) -> int:
    """Send 'quit' command to all cameras."""
    return self.send_command_to_all(cameras, "quit")

  # NOTE: these two target the legacy C camera program protocol
  # (cameras/src/input/udp.c). cameras_cpp does not yet implement the
  # `gain=`/`exposure=` commands — future work. Until then the processing
  # UI keeps tuning disabled.
  def set_gain(self, camera: CameraInfo, value: float) -> bool:
    clamped = max(GAIN_MIN, min(GAIN_MAX, value))
    if clamped != value:
      print(
        f"  Warning: gain {value} clamped to {clamped} "
        f"(range {GAIN_MIN}-{GAIN_MAX})"
      )
    return self._send_with_retry(camera, f"gain={clamped}", f"gain {clamped}")

  def set_exposure(self, camera: CameraInfo, value: int) -> bool:
    clamped = max(EXPOSURE_MIN, min(EXPOSURE_MAX, value))
    if clamped != value:
      print(
        f"  Warning: exposure {value} clamped to {clamped} "
        f"(range {EXPOSURE_MIN}-{EXPOSURE_MAX})"
      )
    return self._send_with_retry(
      camera, f"exposure={clamped}", f"exposure {clamped}"
    )

  def _send_with_retry(self, camera: CameraInfo, cmd: str, label: str) -> bool:
    assert self._socket is not None
    try:
      data = cmd.encode("utf-8")
      self._socket.sendto(data, (camera.ip, camera.control_port))
      self._socket.sendto(data, (camera.ip, camera.control_port))
      print(f"Camera {camera.id} {label}")
      return True
    except Exception as e:
      print(f"Failed to set {label} on Camera {camera.id}: {e}")
      return False

  def close(self) -> None:
    """Close the UDP socket."""
    if self._socket:
      self._socket.close()
      self._socket = None
      print("Camera controller socket closed")

  def __enter__(self):
    """Context manager entry."""
    return self

  def __exit__(self, exc_type, exc_val, exc_tb):
    """Context manager exit."""
    self.close()


if __name__ == "__main__":
  # Test controller
  from linecaller.live.camera_discovery import CameraDiscovery

  discovery = CameraDiscovery()
  available = discovery.discover()

  if available:
    print(f"\nTesting controller with {len(available)} cameras...")

    with CameraController() as controller:
      # Test sending commands
      controller.start_streaming(available)
      import time

      time.sleep(2)
      controller.stop_streaming(available)
  else:
    print("No cameras available for testing")
