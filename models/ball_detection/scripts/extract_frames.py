#!/usr/bin/env python3
"""Extract frames from video recordings for ball detection dataset creation."""

import argparse
import os
import re
import shutil
from pathlib import Path
from collections import defaultdict

import cv2


def get_session_from_path(video_path: Path) -> str:
    """Extract session timestamp from path.
    
    Path format: recordings/2026-02-23/12-59-45/camera_0_BASELINE_NEAR.mp4
    Returns: '12-59-45'
    """
    # The session directory is the parent of the video file
    return video_path.parent.name


def get_camera_position_from_filename(filename: str) -> str:
    """Extract camera position from filename.
    
    Filename format: camera_0_BASELINE_NEAR.mp4
    Returns: 'BASELINE_NEAR'
    """
    # Remove extension and 'camera_N_' prefix
    base = filename.replace('.mp4', '')
    # Pattern: camera_X_POSITION
    match = re.match(r'camera_\d+_(.+)', base)
    if match:
        return match.group(1)
    return base


def extract_frames_from_video(
    video_path: Path,
    output_dir: Path,
    sample_rate: int,
    session_prefix: str
) -> int:
    """Extract frames from a video file.
    
    Args:
        video_path: Path to the MP4 video file
        output_dir: Directory to save extracted frames
        sample_rate: Extract every Nth frame
        session_prefix: Session timestamp prefix for filename
        
    Returns:
        Number of frames extracted
    """
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        print(f"Error: Could not open video {video_path}")
        return 0
    
    frame_count = 0
    extracted_count = 0
    
    # Create output directory if it doesn't exist
    output_dir.mkdir(parents=True, exist_ok=True)
    
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        
        # Extract every Nth frame
        if frame_count % sample_rate == 0:
            filename = f"{session_prefix}_frame_{frame_count:04d}.jpg"
            output_path = output_dir / filename
            cv2.imwrite(str(output_path), frame)
            extracted_count += 1
        
        frame_count += 1
    
    cap.release()
    return extracted_count


def main():
    parser = argparse.ArgumentParser(
        description="Extract frames from tennis recordings for ball detection training"
    )
    parser.add_argument(
        "--recordings-dir",
        type=str,
        default="recordings/2026-02-23",
        help="Directory containing session subdirectories with MP4 files"
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default="models/ball_detection/datasets/raw_frames",
        help="Output directory for extracted frames"
    )
    parser.add_argument(
        "--sample-rate",
        type=int,
        default=10,
        help="Extract every Nth frame (default: 10)"
    )
    parser.add_argument(
        "--clear-output",
        action="store_true",
        help="Clear output directory before extraction"
    )
    
    args = parser.parse_args()
    
    recordings_dir = Path(args.recordings_dir)
    output_dir = Path(args.output_dir)
    
    # Validate recordings directory
    if not recordings_dir.exists():
        print(f"Error: Recordings directory not found: {recordings_dir}")
        return 1
    
    # Clear output directory if requested
    if args.clear_output and output_dir.exists():
        print(f"Clearing output directory: {output_dir}")
        shutil.rmtree(output_dir)
    
    # Find all MP4 files in session subdirectories
    video_files = sorted(recordings_dir.rglob("*.mp4"))
    
    if not video_files:
        print(f"No MP4 files found in {recordings_dir}")
        return 1
    
    print(f"Found {len(video_files)} video files")
    print(f"Sample rate: every {args.sample_rate}th frame")
    print(f"Output directory: {output_dir}")
    print()
    
    # Track extraction stats per camera position
    camera_stats = defaultdict(int)
    total_extracted = 0
    
    # Process each video
    for video_path in video_files:
        session_prefix = get_session_from_path(video_path)
        camera_position = get_camera_position_from_filename(video_path.name)
        
        camera_output_dir = output_dir / camera_position
        
        print(f"Processing: {video_path}")
        print(f"  Session: {session_prefix}")
        print(f"  Camera: {camera_position}")
        
        extracted = extract_frames_from_video(
            video_path,
            camera_output_dir,
            args.sample_rate,
            session_prefix
        )
        
        camera_stats[camera_position] += extracted
        total_extracted += extracted
        
        print(f"  Extracted: {extracted} frames")
        print()
    
    # Print summary
    print("=" * 50)
    print("EXTRACTION SUMMARY")
    print("=" * 50)
    print()
    print("Frames extracted per camera:")
    for camera, count in sorted(camera_stats.items()):
        print(f"  {camera}: {count}")
    print()
    print(f"Total frames extracted: {total_extracted}")
    print()
    
    return 0


if __name__ == "__main__":
    exit(main())
