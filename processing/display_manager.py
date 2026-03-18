"""Display manager module - OpenCV grid layout for multiple streams."""

import cv2
import numpy as np
from typing import Dict, List, Optional, Tuple
from camera_discovery import CameraInfo


class DisplayManager:
  """Manages display of multiple camera streams in a grid layout."""
  
  def __init__(self, window_name: str = "Tennis Line Caller",
        target_width: int = 1920, target_height: int = 1080):
    """
    Initialize display manager.
    
    Args:
      window_name: Name of the OpenCV window
      target_width: Target window width
      target_height: Target window height
    """
    self.window_name = window_name
    self.target_width = target_width
    self.target_height = target_height
    self.is_running = False
    
    # Camera info storage
    self.cameras: Dict[int, CameraInfo] = {}
    self.camera_positions: Dict[int, Tuple[int, int]] = {}  # Grid position (row, col)
    
    # Grid layout
    self.grid_rows = 0
    self.grid_cols = 0
    self.cell_width = 0
    self.cell_height = 0
    
    # Colors for overlays
    self.text_color = (255, 255, 255)
    self.bg_color = (0, 0, 0)
    self.online_color = (0, 255, 0)
    self.offline_color = (0, 0, 255)
    
    # Placeholder for offline cameras
    self._placeholder = None
    
    # Frame counter for showing focus hint
    self._frame_count = 0

    # Recording state
    self.is_recording = False
    self._recording_blink_counter = 0
    
    self._init_window()
  
  def _init_window(self) -> None:
    """Initialize OpenCV window."""
    cv2.namedWindow(self.window_name, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(self.window_name, self.target_width, self.target_height)
    # Try to bring window to front for keyboard focus
    try:
      cv2.setWindowProperty(self.window_name, cv2.WND_PROP_TOPMOST, 1)
      cv2.setWindowProperty(self.window_name, cv2.WND_PROP_TOPMOST, 0)
    except Exception:
      pass
    self.is_running = True
    print(f"Display window created: {self.window_name}")
  
  def add_cameras(self, cameras: List[CameraInfo]) -> None:
    """
    Add cameras to display and calculate grid layout.
    
    Args:
      cameras: List of cameras to display
    """
    self.cameras.clear()
    self.camera_positions.clear()
    
    for i, camera in enumerate(cameras):
      self.cameras[camera.id] = camera
      
      # Calculate grid position
      if len(cameras) <= 2:
        # 1x2 or 1x1 layout
        row, col = 0, i
        self.grid_rows = 1
        self.grid_cols = len(cameras)
      elif len(cameras) <= 4:
        # 2x2 layout
        row, col = i // 2, i % 2
        self.grid_rows = 2
        self.grid_cols = 2
      else:
        # 2x3 layout for 5-6 cameras
        row, col = i // 3, i % 3
        self.grid_rows = 2
        self.grid_cols = 3
      
      self.camera_positions[camera.id] = (row, col)
    
    # Calculate cell dimensions
    if self.grid_rows > 0 and self.grid_cols > 0:
      self.cell_width = self.target_width // self.grid_cols
      self.cell_height = self.target_height // self.grid_rows
    
    # Create placeholder image
    self._placeholder = np.zeros((self.cell_height, self.cell_width, 3), dtype=np.uint8)
    
    print(f"Display grid: {self.grid_rows}x{self.grid_cols} "
      f"(cell: {self.cell_width}x{self.cell_height})")
  
  def _create_placeholder(self, camera_id: int, position: str) -> np.ndarray:
    """Create placeholder image for offline camera."""

    assert self._placeholder is not None
    img = self._placeholder.copy()
    
    # Add text
    text_lines = [
      f"Camera {camera_id}",
      f"({position})",
      "OFFLINE"
    ]
    
    y_offset = self.cell_height // 2 - 40
    for i, line in enumerate(text_lines):
      color = self.offline_color if i == 2 else self.text_color
      font_scale = 0.7 if i < 2 else 1.0
      thickness = 2
      
      (text_width, text_height), _ = cv2.getTextSize(
        line, cv2.FONT_HERSHEY_SIMPLEX, font_scale, thickness
      )
      
      x = (self.cell_width - text_width) // 2
      y = y_offset + i * 40
      
      cv2.putText(img, line, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 
          font_scale, color, thickness)
    
    return img
  
  def _resize_frame(self, frame: np.ndarray) -> np.ndarray:
    """Resize frame to fit cell while maintaining aspect ratio."""
    h, w = frame.shape[:2]
    
    # Calculate scale to fit in cell
    scale_w = self.cell_width / w
    scale_h = self.cell_height / h
    scale = min(scale_w, scale_h)
    
    new_w = int(w * scale)
    new_h = int(h * scale)
    
    resized = cv2.resize(frame, (new_w, new_h))
    
    # Center in cell with black padding
    result = np.zeros((self.cell_height, self.cell_width, 3), dtype=np.uint8)
    y_offset = (self.cell_height - new_h) // 2
    x_offset = (self.cell_width - new_w) // 2
    result[y_offset:y_offset+new_h, x_offset:x_offset+new_w] = resized
    
    return result
  
  def _add_overlay(self, frame: np.ndarray, camera: CameraInfo, 
          is_streaming: bool) -> np.ndarray:
    """Add info overlay to frame."""
    # Add semi-transparent background for text
    overlay = frame.copy()
    cv2.rectangle(overlay, (0, 0), (self.cell_width, 35), self.bg_color, -1)
    cv2.addWeighted(overlay, 0.7, frame, 0.3, 0, frame)
    
    # Add camera info text
    status_text = "LIVE" if is_streaming else "WAITING"
    status_color = self.online_color if is_streaming else (0, 165, 255)
    
    text = f"Camera {camera.id} - {camera.position} [{status_text}]"
    cv2.putText(frame, text, (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 
        0.6, self.text_color, 2)
    
    return frame

  def set_recording_state(self, is_recording: bool) -> None:
    """Update the recording state for the UI indicator."""
    self.is_recording = is_recording
    self._recording_blink_counter = 0

  def _draw_recording_indicator(self, grid: np.ndarray, elapsed: float) -> None:
    """Draw blinking red dot + REC + elapsed time at top-right of grid."""
    self._recording_blink_counter += 1
    show_dot = (self._recording_blink_counter % 30) < 20  # blink pattern

    minutes = int(elapsed) // 60
    seconds = int(elapsed) % 60
    rec_text = f"REC {minutes:02d}:{seconds:02d}"

    (text_width, text_height), _ = cv2.getTextSize(
      rec_text, cv2.FONT_HERSHEY_SIMPLEX, 0.8, 2
    )

    x = self.target_width - text_width - 50
    y = 35

    # Background
    cv2.rectangle(grid, (x - 30, y - text_height - 10),
            (x + text_width + 10, y + 10), (0, 0, 0), -1)

    # Blinking red dot
    if show_dot:
      cv2.circle(grid, (x - 15, y - text_height // 2), 8, (0, 0, 255), -1)

    # REC text
    cv2.putText(grid, rec_text, (x, y), cv2.FONT_HERSHEY_SIMPLEX,
          0.8, (0, 0, 255), 2)

  def _show_focus_for_keyboard_hint(self, grid):
    hint_text = "CLICK WINDOW FOR KEYBOARD FOCUS"
    (text_width, text_height), _ = cv2.getTextSize(
      hint_text, cv2.FONT_HERSHEY_SIMPLEX, 1.0, 2
    )
    x = (self.target_width - text_width) // 2
    y = self.target_height - 50
    # Draw background rectangle
    cv2.rectangle(grid, (x - 10, y - text_height - 10), 
            (x + text_width + 10, y + 10), (0, 0, 0), -1)
    cv2.putText(grid, hint_text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 
          1.0, (0, 255, 255), 2)
    self._frame_count += 1

  def render(self, frames: Dict[int, Optional[np.ndarray]],
        recording_elapsed: Optional[float] = None) -> np.ndarray:
    """
    Render all frames in grid layout.

    Args:
      frames: Dictionary mapping camera_id to frame (or None)
      recording_elapsed: If recording, seconds elapsed (draws indicator)

    Returns:
      Combined grid image
    """
    # Create blank grid
    grid = np.zeros((self.target_height, self.target_width, 3), dtype=np.uint8)
    
    for camera_id, camera in self.cameras.items():
      # Get grid position
      row, col = self.camera_positions[camera_id]
      
      # Get frame or placeholder
      frame = frames.get(camera_id)
      if frame is not None:
        cell_image = self._resize_frame(frame)
        cell_image = self._add_overlay(cell_image, camera, is_streaming=True)
      else:
        cell_image = self._create_placeholder(camera_id, camera.position)
      
      # Ensure cell image is correct size
      if cell_image.shape[0] != self.cell_height or cell_image.shape[1] != self.cell_width:
        cell_image = cv2.resize(cell_image, (self.cell_width, self.cell_height))
      
      # Place in grid
      y_start = row * self.cell_height
      x_start = col * self.cell_width
      grid[y_start:y_start+self.cell_height, x_start:x_start+self.cell_width] = cell_image
    
    # Draw grid lines
    for row in range(1, self.grid_rows):
      y = row * self.cell_height
      cv2.line(grid, (0, y), (self.target_width, y), (128, 128, 128), 2)
    
    for col in range(1, self.grid_cols):
      x = col * self.cell_width
      cv2.line(grid, (x, 0), (x, self.target_height), (128, 128, 128), 2)
    
    # Show focus hint for first 5 seconds (at 30fps = 150 frames)
    if self._frame_count < 150:
      self._show_focus_for_keyboard_hint(grid)

    # Recording indicator
    if self.is_recording and recording_elapsed is not None:
      self._draw_recording_indicator(grid, recording_elapsed)

    return grid
  
  def show(self, frames: Dict[int, Optional[np.ndarray]],
       recording_elapsed: Optional[float] = None) -> int:
    """
    Render and display frames. Returns key pressed.

    Args:
      frames: Dictionary mapping camera_id to frame
      recording_elapsed: If recording, seconds elapsed (draws indicator)

    Returns:
      Key code from cv2.waitKey
    """
    grid = self.render(frames, recording_elapsed=recording_elapsed)
    cv2.imshow(self.window_name, grid)
    return cv2.waitKey(1) & 0xFF
  
  def close(self) -> None:
    """Close display window."""
    if self.is_running:
      cv2.destroyWindow(self.window_name)
      self.is_running = False
      print("Display window closed")
  
  def __enter__(self):
    """Context manager entry."""
    return self
  
  def __exit__(self, exc_type, exc_val, exc_tb):
    """Context manager exit."""
    self.close()


if __name__ == "__main__":
  # Test display manager
  import time
  from camera_discovery import CameraInfo
  
  # Create dummy cameras
  test_cameras = [
    CameraInfo(id=0, position="BASELINE_NEAR", ip="192.168.1.200", 
        hostname="pi-0", stream_port=5000, control_port=6000),
    CameraInfo(id=1, position="BASELINE_FAR", ip="192.168.1.201",
        hostname="pi-1", stream_port=5001, control_port=6000),
    CameraInfo(id=2, position="NET_NEAR", ip="192.168.1.202",
        hostname="pi-2", stream_port=5002, control_port=6000),
    CameraInfo(id=3, position="NET_FAR", ip="192.168.1.203",
        hostname="pi-3", stream_port=5003, control_port=6000),
  ]
  
  print("Testing display manager (press 'q' to exit)...")
  
  with DisplayManager() as display:
    display.add_cameras(test_cameras)
    
    # Simulate frames
    frames = {}
    frame_count = 0
    
    while True:
      # Simulate some cameras having frames, others not
      for cam_id in [0, 1]:
        # Create test pattern
        frame = np.random.randint(0, 255, (480, 640, 3), dtype=np.uint8)
        frames[cam_id] = frame
      
      # Cameras 2 and 3 have no frames (simulating offline)
      frames[2] = None
      frames[3] = None
      
      key = display.show(frames)
      
      if key == ord('q'):
        break
      
      time.sleep(0.033)  # ~30 FPS
      frame_count += 1
  
  print(f"Displayed {frame_count} frames")
