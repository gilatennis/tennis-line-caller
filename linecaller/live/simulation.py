"""Simulate mode: video file discovery and receiver setup."""

import sys
from pathlib import Path

from linecaller.live.camera_discovery import CameraInfo
from linecaller.live.stream_receiver import MultiStreamReceiver, VideoFileStreamReceiver


def discover_video_files(session: str) -> list[CameraInfo]:
    session_path = Path("recordings") / session
    if not session_path.exists():
        print(f"Error: Session directory not found: {session_path}")
        parent = session_path.parent
        if parent.exists():
            print("Available sessions:")
            for d in sorted(parent.iterdir()):
                if d.is_dir():
                    print(f"  {d.name}")
        sys.exit(1)

    cameras = []
    for f in sorted(session_path.glob("camera_*.mp4")):
        parts = f.stem.split("_", 2)
        if len(parts) < 3 or parts[0] != "camera":
            continue
        cam_id = int(parts[1])
        position = parts[2]
        cameras.append(
            CameraInfo(
                id=cam_id,
                position=position,
                ip="127.0.0.1",
                hostname=f"sim-{cam_id}",
                stream_port=0,
                control_port=0,
            )
        )

    if not cameras:
        print(f"Error: No camera video files found in {session_path}")
        sys.exit(1)

    print(f"Found {len(cameras)} simulated cameras in session '{session}'")
    for cam in cameras:
        print(f"  Camera {cam.id}: {cam.position}")
    return cameras


def create_receivers(cameras: list[CameraInfo], session: str) -> MultiStreamReceiver:
    receiver = MultiStreamReceiver()
    for cam in cameras:
        path = Path("recordings") / session / f"camera_{cam.id}_{cam.position}.mp4"
        recv = VideoFileStreamReceiver(cam, str(path))
        receiver.add_receiver(cam.id, recv)
    return receiver
