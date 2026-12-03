#!/usr/bin/env python3
"""
Extract specific frame ranges from tennis recordings.

Reads a JSON config with camera-to-video mapping and per-camera frame ranges,
extracts every frame in each range via OpenCV seek, and writes JPEGs to the
output directory. No YOLO inference — pure frame extraction.

Output filename: {session}_frame_{NNNN:04d}.jpg
Existing files are skipped (idempotent re-runs).

Usage:
  python models/ball_detection/scripts/extract_frame_ranges.py \
    --config models/ball_detection/scripts/frame_ranges.json
"""

import argparse
import json
import sys
import time
from pathlib import Path

import cv2


def extract_range(cap, start: int, end: int, output_dir: Path, session: str) -> int:
    """Extract every frame in [start, end] inclusive. Returns count saved."""
    if start > end:
        print(f"  [WARN] start {start} > end {end}, skipping", flush=True)
        return 0

    cap.set(cv2.CAP_PROP_POS_FRAMES, start)
    saved = 0
    missing = 0

    for frame_idx in range(start, end + 1):
        ret, frame = cap.read()
        if not ret:
            missing += 1
            if missing <= 3:
                print(f"  [WARN] read failed at frame {frame_idx}", flush=True)
            continue

        filename = f"{session}_frame_{frame_idx:04d}.jpg"
        out_path = output_dir / filename

        if not out_path.exists():
            cv2.imwrite(str(out_path), frame)
            saved += 1

    if missing > 0:
        print(f"  [WARN] {missing} frames failed to read in range {start}-{end}", flush=True)

    return saved


def process_camera(
    camera: str,
    video_filename: str,
    ranges: list,
    recordings_dir: Path,
    output_dir: Path,
    session: str,
) -> tuple[int, int, int]:
    """Process all ranges for one camera. Returns (saved, skipped, total)."""
    video_path = recordings_dir / video_filename
    if not video_path.exists():
        print(f"  [ERROR] video not found: {video_path}", flush=True)
        return 0, 0, 0

    cam_output_dir = output_dir / camera
    cam_output_dir.mkdir(parents=True, exist_ok=True)

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        print(f"  [ERROR] could not open: {video_path}", flush=True)
        return 0, 0, 0

    total_frames_in_video = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    print(f"  video: {video_filename} ({total_frames_in_video} frames @ {fps:.0f}fps)", flush=True)

    total_saved = 0
    total_requested = 0

    for start, end in ranges:
        # clip end to video length
        if end >= total_frames_in_video:
            print(f"  [WARN] range {start}-{end} exceeds video length, clipping to {total_frames_in_video - 1}", flush=True)
            end = total_frames_in_video - 1
        if start >= total_frames_in_video:
            print(f"  [WARN] range {start}-{end} starts past video end, skipping", flush=True)
            continue

        requested = end - start + 1
        total_requested += requested
        print(f"  range {start}-{end} ({requested} frames)...", end=" ", flush=True)

        t0 = time.time()
        saved = extract_range(cap, start, end, cam_output_dir, session)
        elapsed = time.time() - t0
        skipped = requested - saved
        total_saved += saved
        print(f"saved {saved}, skipped {skipped}, {elapsed:.1f}s", flush=True)

    cap.release()
    return total_saved, total_requested - total_saved, total_requested


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract specific frame ranges from tennis recordings"
    )
    parser.add_argument(
        "--config", type=str, required=True,
        help="Path to JSON config file with frame ranges"
    )
    parser.add_argument(
        "--camera", type=str, default=None,
        help="Process only this camera (for testing). Default: all cameras."
    )
    args = parser.parse_args()

    config_path = Path(args.config)
    if not config_path.exists():
        print(f"Error: config not found: {config_path}")
        return 1

    with open(config_path) as f:
        config = json.load(f)

    recordings_dir = Path(config["recordings_dir"])
    output_dir = Path(config["output_dir"])
    session = config["session"]
    cameras = config["cameras"]
    ranges = config["ranges"]

    if not recordings_dir.exists():
        print(f"Error: recordings dir not found: {recordings_dir}")
        return 1

    output_dir.mkdir(parents=True, exist_ok=True)

    print(f"Config: {config_path}")
    print(f"Session: {session}")
    print(f"Recordings: {recordings_dir}")
    print(f"Output: {output_dir}")
    print()

    cameras_to_process = [args.camera] if args.camera else list(cameras.keys())
    grand_saved = grand_skipped = grand_total = 0

    t_start = time.time()
    for camera in cameras_to_process:
        if camera not in cameras:
            print(f"[SKIP] {camera} not in config")
            continue
        if camera not in ranges:
            print(f"[SKIP] {camera} has no ranges")
            continue

        print(f"=== {camera} ===")
        saved, skipped, total = process_camera(
            camera, cameras[camera], ranges[camera],
            recordings_dir, output_dir, session,
        )
        grand_saved += saved
        grand_skipped += skipped
        grand_total += total
        print(f"  -> {camera}: saved {saved}, skipped {skipped}, total {total}")
        print()

    elapsed = time.time() - t_start
    print("=" * 60)
    print("EXTRACTION COMPLETE")
    print("=" * 60)
    print(f"  Total saved   : {grand_saved}")
    print(f"  Total skipped : {grand_skipped} (already existed)")
    print(f"  Total frames  : {grand_total}")
    print(f"  Elapsed       : {elapsed:.1f}s")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
