"""Recording: save each camera's received H.264 stream, untouched.

`start_recording` creates `<base>/<date>/<time>/raw/` and tells every camera
receiver to append its access units to `camera_{id}_{pos}.h264`, with a
`camera_{id}_{pos}.capture_ns.csv` row per frame (exact SEI capture time, or
empty). Nothing is decoded or re-encoded, so recording costs almost no CPU
and keeps the camera's image quality; the live view can drop frames without
affecting the recording.

After stop, `python -m linecaller.tools.align_take <take>` places the frames
on the shared 1/60 s grid and writes the aligned `camera_{id}_{pos}.mp4`
files (frame i = same instant in every camera) that the offline tools read.
"""

import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from linecaller.live.camera_discovery import CameraInfo
from linecaller.live.raw_recorder import RawStats


class RecordingManager:
    """Starts and stops raw recording on every camera receiver."""

    def __init__(self, base_dir: str = "recordings"):
        self.base_dir = base_dir
        self.is_recording = False
        self.session_path: Optional[str] = None
        self.start_time: Optional[float] = None
        self._cameras: list[CameraInfo] = []
        self._receiver = None

    def start_recording(self, cameras: list[CameraInfo], receiver) -> str:
        """Start raw recording on each camera's receiver; return the take path.

        `receiver` is the MultiStreamReceiver (its `receivers` maps camera id
        to a receiver with start_recording/stop_recording).
        """
        now = datetime.now()
        self.session_path = str(Path(self.base_dir) / now.strftime("%Y-%m-%d") / now.strftime("%H-%M-%S"))
        raw = Path(self.session_path) / "raw"
        raw.mkdir(parents=True, exist_ok=True)
        self._cameras = list(cameras)
        self._receiver = receiver
        for camera in self._cameras:
            r = receiver.receivers.get(camera.id)
            if r is None or not hasattr(r, "start_recording"):
                print(f"  cam{camera.id}: no live receiver, not recorded")
                continue
            name = f"camera_{camera.id}_{camera.position}"
            r.start_recording(raw / f"{name}.h264", raw / f"{name}.capture_ns.csv")
        self.is_recording = True
        self.start_time = time.monotonic()
        print(f"Recording started: {self.session_path}")
        return self.session_path

    def stop_recording(self) -> Optional[str]:
        """Close every camera's files, print a per-camera summary, return the take path."""
        if not self.is_recording:
            return None
        elapsed = self.get_elapsed_time()
        self.is_recording = False
        print(f"Recording stopped: {elapsed:.1f}s")
        for camera in self._cameras:
            r = self._receiver.receivers.get(camera.id) if self._receiver else None
            if r is None or not hasattr(r, "stop_recording"):
                continue
            print(f"  cam{camera.id}: {_describe(r.stop_recording())}")
        print(f"  Saved to: {self.session_path}")
        path = self.session_path
        self.session_path = None
        self.start_time = None
        self._cameras = []
        self._receiver = None
        return path

    def get_elapsed_time(self) -> float:
        """Return seconds since recording started."""
        if self.start_time is None:
            return 0.0
        return time.monotonic() - self.start_time


def _describe(stats: RawStats) -> str:
    if stats.frames == 0:
        return "0 frames  <-- WARNING: nothing recorded"
    text = f"{stats.frames} frames"
    if stats.first_capture_ns is not None and stats.last_capture_ns is not None and stats.frames > 1:
        span = stats.last_capture_ns - stats.first_capture_ns
        if span > 0:
            text += f", {(stats.frames - 1) * 1e9 / span:.1f} fps"
    if stats.missing_capture_ns:
        text += f", {stats.missing_capture_ns} without capture_ns  <-- WARNING"
    if stats.skipped_before_keyframe:
        text += f", {stats.skipped_before_keyframe} skipped before first keyframe"
    return text
