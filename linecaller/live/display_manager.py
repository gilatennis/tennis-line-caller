"""Display manager module - OpenCV or pygame grid layout for multiple streams."""

import time
from abc import ABC, abstractmethod
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

from linecaller.detect.detection_types import Detection
from linecaller.live.camera_discovery import CameraInfo


class DisplayManager(ABC):
    """Abstract base for display managers."""

    def __init__(
        self,
        window_name: str = "Tennis Line Caller",
        target_width: int = 1920,
        target_height: int = 1080,
    ):
        self.window_name = window_name
        self.target_width = target_width
        self.target_height = target_height
        self.is_running = False

        self.cameras: Dict[int, CameraInfo] = {}
        self.camera_positions: Dict[int, Tuple[int, int]] = {}

        self.grid_rows = 0
        self.grid_cols = 0
        self.cell_width = 0
        self.cell_height = 0

        self.text_color = (255, 255, 255)
        self.bg_color = (0, 0, 0)
        self.online_color = (0, 255, 0)
        self.offline_color = (0, 0, 255)

        self._placeholder = None
        self._frame_count = 0
        self.is_recording = False
        self._recording_blink_counter = 0

        self._last_frame: Dict[int, np.ndarray] = {}
        self._last_seen_ns: Dict[int, int] = {}
        self._stale_grace_ns = 500_000_000  # show last frame instead of OFFLINE

        self._init_window()

    @abstractmethod
    def _init_window(self) -> None:
        """Create and initialize the display window."""
        ...

    @abstractmethod
    def _display_grid(self, grid: np.ndarray) -> int:
        """Blit grid to screen, pump events, return key code (255 = no key)."""
        ...

    @abstractmethod
    def close(self) -> None:
        """Destroy the display window."""
        ...

    def add_cameras(self, cameras: List[CameraInfo]) -> None:
        """Add cameras and calculate grid layout."""
        self.cameras.clear()
        self.camera_positions.clear()
        self._last_frame.clear()
        self._last_seen_ns.clear()

        for i, camera in enumerate(cameras):
            self.cameras[camera.id] = camera

            if len(cameras) <= 2:
                row, col = 0, i
                self.grid_rows = 1
                self.grid_cols = len(cameras)
            elif len(cameras) <= 4:
                row, col = i // 2, i % 2
                self.grid_rows = 2
                self.grid_cols = 2
            else:
                row, col = i // 3, i % 3
                self.grid_rows = 2
                self.grid_cols = 3

            self.camera_positions[camera.id] = (row, col)

        if self.grid_rows > 0 and self.grid_cols > 0:
            self.cell_width = self.target_width // self.grid_cols
            self.cell_height = self.target_height // self.grid_rows

        self._placeholder = np.zeros((self.cell_height, self.cell_width, 3), dtype=np.uint8)

        print(f"Display grid: {self.grid_rows}x{self.grid_cols} (cell: {self.cell_width}x{self.cell_height})")

    def set_recording_state(self, is_recording: bool) -> None:
        """Update recording state for UI indicator."""
        self.is_recording = is_recording
        self._recording_blink_counter = 0

    def _create_placeholder(self, camera_id: int, position: str) -> np.ndarray:
        assert self._placeholder is not None
        img = self._placeholder.copy()

        text_lines = [f"Camera {camera_id}", f"({position})", "OFFLINE"]
        y_offset = self.cell_height // 2 - 40
        for i, line in enumerate(text_lines):
            color = self.offline_color if i == 2 else self.text_color
            font_scale = 0.7 if i < 2 else 1.0
            thickness = 2
            (text_width, _), _ = cv2.getTextSize(line, cv2.FONT_HERSHEY_SIMPLEX, font_scale, thickness)
            x = (self.cell_width - text_width) // 2
            y = y_offset + i * 40
            cv2.putText(img, line, (x, y), cv2.FONT_HERSHEY_SIMPLEX, font_scale, color, thickness)

        return img

    def _mark_stale(self, frame: np.ndarray, camera: CameraInfo) -> np.ndarray:
        """Dim a last-known frame and label it STALE (brief sync jitter)."""
        img = self._resize_frame(frame)
        img = (img * 0.75).astype(np.uint8)
        text = "STALE"
        font = cv2.FONT_HERSHEY_SIMPLEX
        (text_width, text_height), _ = cv2.getTextSize(text, font, 0.9, 2)
        x = (img.shape[1] - text_width) // 2
        y = img.shape[0] - 30
        cv2.rectangle(img, (x - 8, y - text_height - 12), (x + text_width + 8, y + 8), (0, 0, 0), -1)
        cv2.putText(img, text, (x, y), font, 0.9, (0, 255, 255), 2)
        return img

    def _resize_frame(self, frame: np.ndarray) -> np.ndarray:
        h, w = frame.shape[:2]
        scale = min(self.cell_width / w, self.cell_height / h)
        new_w, new_h = int(w * scale), int(h * scale)
        resized = cv2.resize(frame, (new_w, new_h))

        result = np.zeros((self.cell_height, self.cell_width, 3), dtype=np.uint8)
        y_off = (self.cell_height - new_h) // 2
        x_off = (self.cell_width - new_w) // 2
        result[y_off : y_off + new_h, x_off : x_off + new_w] = resized
        return result

    def _add_overlay(self, frame: np.ndarray, camera: CameraInfo, is_streaming: bool) -> np.ndarray:
        overlay = frame.copy()
        cv2.rectangle(overlay, (0, 0), (self.cell_width, 35), self.bg_color, -1)
        cv2.addWeighted(overlay, 0.7, frame, 0.3, 0, frame)

        status_text = "LIVE" if is_streaming else "WAITING"
        status_color = self.online_color if is_streaming else (0, 165, 255)  # noqa: F841
        text = f"Camera {camera.id} - {camera.position} [{status_text}]"
        cv2.putText(frame, text, (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.6, self.text_color, 2)
        return frame

    def _draw_detections(self, cell: np.ndarray, detections: list[Detection], orig_w: int, orig_h: int) -> np.ndarray:
        if not detections:
            return cell
        scale = min(self.cell_width / orig_w, self.cell_height / orig_h)
        new_w = int(orig_w * scale)
        new_h = int(orig_h * scale)
        x_off = (self.cell_width - new_w) // 2
        y_off = (self.cell_height - new_h) // 2

        for d in detections:
            x1 = int(d.bbox_xyxy[0] * scale + x_off)
            y1 = int(d.bbox_xyxy[1] * scale + y_off)
            x2 = int(d.bbox_xyxy[2] * scale + x_off)
            y2 = int(d.bbox_xyxy[3] * scale + y_off)

            if d.status == "coasting":
                color = (255, 255, 0)
            elif d.status == "tentative":
                color = (0, 165, 255)
            else:
                color = (0, 255, 0)

            if d.status == "coasting":
                self._draw_dashed_rect(cell, (x1, y1), (x2, y2), color, 2)
            else:
                cv2.rectangle(cell, (x1, y1), (x2, y2), color, 2)

            parts = [f"#{d.track_id}"] if d.track_id >= 0 else []
            parts.append(f"{d.confidence:.2f}")
            if d.status == "coasting":
                parts.append(f"v={d.vy:.0f}")
            label = " ".join(parts)

            (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
            cv2.rectangle(cell, (x1, y1 - th - 4), (x1 + tw + 4, y1), color, -1)
            cv2.putText(cell, label, (x1 + 2, y1 - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1)
        return cell

    def _draw_dashed_rect(
        self,
        img: np.ndarray,
        pt1: tuple[int, int],
        pt2: tuple[int, int],
        color: tuple[int, int, int],
        thickness: int = 1,
        dash_len: int = 6,
    ) -> None:
        x1, y1 = pt1
        x2, y2 = pt2
        for x in range(x1, x2, dash_len * 2):
            xe = min(x + dash_len, x2)
            cv2.line(img, (x, y1), (xe, y1), color, thickness)
            cv2.line(img, (x, y2), (xe, y2), color, thickness)
        for y in range(y1, y2, dash_len * 2):
            ye = min(y + dash_len, y2)
            cv2.line(img, (x1, y), (x1, ye), color, thickness)
            cv2.line(img, (x2, y), (x2, ye), color, thickness)

    def _draw_recording_indicator(self, grid: np.ndarray, elapsed: float) -> None:
        self._recording_blink_counter += 1
        show_dot = (self._recording_blink_counter % 30) < 20

        minutes = int(elapsed) // 60
        seconds = int(elapsed) % 60
        rec_text = f"REC {minutes:02d}:{seconds:02d}"

        (text_width, text_height), _ = cv2.getTextSize(rec_text, cv2.FONT_HERSHEY_SIMPLEX, 0.8, 2)
        x = self.target_width - text_width - 50
        y = 35

        cv2.rectangle(grid, (x - 30, y - text_height - 10), (x + text_width + 10, y + 10), (0, 0, 0), -1)
        if show_dot:
            cv2.circle(grid, (x - 15, y - text_height // 2), 8, (0, 0, 255), -1)
        cv2.putText(grid, rec_text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)

    def _show_focus_for_keyboard_hint(self, grid: np.ndarray) -> None:
        hint_text = "CLICK WINDOW FOR KEYBOARD FOCUS"
        (text_width, text_height), _ = cv2.getTextSize(hint_text, cv2.FONT_HERSHEY_SIMPLEX, 1.0, 2)
        x = (self.target_width - text_width) // 2
        y = self.target_height - 50
        cv2.rectangle(grid, (x - 10, y - text_height - 10), (x + text_width + 10, y + 10), (0, 0, 0), -1)
        cv2.putText(grid, hint_text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 255, 255), 2)
        self._frame_count += 1

    def render(
        self,
        frames: Dict[int, Optional[np.ndarray]],
        recording_elapsed: Optional[float] = None,
        detections: Optional[Dict[int, list[Detection]]] = None,
    ) -> np.ndarray:
        grid = np.zeros((self.target_height, self.target_width, 3), dtype=np.uint8)

        now_ns = time.monotonic_ns()
        for camera_id, camera in self.cameras.items():
            row, col = self.camera_positions[camera_id]
            frame = frames.get(camera_id)
            if frame is not None:
                self._last_frame[camera_id] = frame
                self._last_seen_ns[camera_id] = now_ns
                cell_image = self._resize_frame(frame)
                cell_image = self._add_overlay(cell_image, camera, is_streaming=True)
                if detections and camera_id in detections:
                    h, w = frame.shape[:2]
                    cell_image = self._draw_detections(cell_image, detections[camera_id], w, h)
            elif (
                camera_id in self._last_frame and now_ns - self._last_seen_ns.get(camera_id, 0) <= self._stale_grace_ns
            ):
                cell_image = self._mark_stale(self._last_frame[camera_id], camera)
            else:
                cell_image = self._create_placeholder(camera_id, camera.position)

            if cell_image.shape[0] != self.cell_height or cell_image.shape[1] != self.cell_width:
                cell_image = cv2.resize(cell_image, (self.cell_width, self.cell_height))

            y_start = row * self.cell_height
            x_start = col * self.cell_width
            grid[y_start : y_start + self.cell_height, x_start : x_start + self.cell_width] = cell_image

        for row in range(1, self.grid_rows):
            y = row * self.cell_height
            cv2.line(grid, (0, y), (self.target_width, y), (128, 128, 128), 2)
        for col in range(1, self.grid_cols):
            x = col * self.cell_width
            cv2.line(grid, (x, 0), (x, self.target_height), (128, 128, 128), 2)

        if self._frame_count < 150:
            self._show_focus_for_keyboard_hint(grid)

        if self.is_recording and recording_elapsed is not None:
            self._draw_recording_indicator(grid, recording_elapsed)

        return grid

    def render_and_poll_key(
        self,
        frames: Dict[int, Optional[np.ndarray]],
        recording_elapsed: Optional[float] = None,
        detections: Optional[Dict[int, list[Detection]]] = None,
    ) -> int:
        grid = self.render(frames, recording_elapsed=recording_elapsed, detections=detections)
        return self._display_grid(grid)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


class PygameDisplayManager(DisplayManager):
    """Pygame/SDL2-based display — Wayland-native, no Qt dependency."""

    def __init__(self, *args, **kwargs):
        import pygame

        self._pygame = pygame
        self._screen = None
        self._hold_ctr = 0
        self._HOLD_THROTTLE = 1
        super().__init__(*args, **kwargs)

    def _init_window(self) -> None:
        self._pygame.init()
        self._screen = self._pygame.display.set_mode((self.target_width, self.target_height))
        self._pygame.display.set_caption(self.window_name)
        self.is_running = True
        print(f"Pygame display window created: {self.window_name}")

    def _display_grid(self, grid: np.ndarray) -> int:
        assert self._screen is not None
        # BGR (cv2) → RGB (pygame)
        rgb = cv2.cvtColor(grid, cv2.COLOR_BGR2RGB)
        surface = self._pygame.image.frombuffer(rgb.tobytes(), (rgb.shape[1], rgb.shape[0]), "RGB")
        self._screen.blit(surface, (0, 0))
        self._pygame.display.flip()

        key = 255
        for event in self._pygame.event.get():
            if event.type == self._pygame.QUIT:
                key = ord("q")
            elif event.type == self._pygame.KEYDOWN:
                key = ord(event.unicode) if event.unicode else event.key

        # Held key → continuous step. Only fire when no KEYDOWN this tick
        # (avoids overriding shift+period/comma → >/< 10-frame skip).
        pressed = self._pygame.key.get_pressed()
        held = (
            self._pygame.K_PERIOD
            if pressed[self._pygame.K_PERIOD]
            else self._pygame.K_COMMA
            if pressed[self._pygame.K_COMMA]
            else None
        )
        if held is not None and key == 255:
            self._hold_ctr = (self._hold_ctr + 1) % self._HOLD_THROTTLE
            if self._hold_ctr == 0:
                key = held
        else:
            self._hold_ctr = 0

        return key

    def close(self) -> None:
        if self.is_running:
            self._pygame.quit()
            self.is_running = False
            print("Pygame display window closed")


if __name__ == "__main__":
    import time

    test_cameras = [
        CameraInfo(
            id=0,
            position="BASELINE_NEAR",
            ip="192.168.1.200",
            hostname="pi-0",
            stream_port=5000,
            control_port=6000,
        ),
        CameraInfo(
            id=1,
            position="BASELINE_FAR",
            ip="192.168.1.201",
            hostname="pi-1",
            stream_port=5001,
            control_port=6000,
        ),
    ]

    print("Testing PygameDisplayManager (press 'q' to exit)...")

    with PygameDisplayManager() as display:
        display.add_cameras(test_cameras)
        frames = {}
        frame_count = 0

        while True:
            frames[0] = np.random.randint(0, 255, (480, 640, 3), dtype=np.uint8)
            frames[1] = None

            key = display.render_and_poll_key(frames)
            if key == ord("q"):
                break

            time.sleep(0.033)
            frame_count += 1

    print(f"Displayed {frame_count} frames")
