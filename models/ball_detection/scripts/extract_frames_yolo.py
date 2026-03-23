#!/usr/bin/env python3
"""
Smart Frame Extraction using YOLO Ball Detection

Scans videos for frames where YOLO detects a tennis ball, then extracts
a dynamically-sized window of frames around each detection. Windows expand
outward from each seed detection until ball confidence drops near zero,
producing tighter windows with fewer ball-absent frames.

Algorithm:
  Pass 1 — Scan every Nth frame with YOLO, record seed frame indices.
  Pass 2 — Scan all candidate frames (within max-window of any seed),
            record per-frame max confidence → frame_confs dict.
  Expand  — For each seed, expand backward/forward using frame_confs until
             confidence drops below min-conf (with miss-tolerance for brief
             occlusions). Hard cap at max-window frames from seed.
  Merge   — Combine overlapping/nearby windows.
  Pass 3  — Extract all frames within merged windows (with stride).

Usage:
  python extract_frames_yolo.py [options]

Example:
  python models/ball_detection/scripts/extract_frames_yolo.py \\
    --model models/ball_detection/weights/best.pt \\
    --conf 0.2 \\
    --scan-step 5 \\
    --max-window 45
"""

import argparse
import re
import sys
from pathlib import Path

import cv2
import torch
from ultralytics import YOLO


# ── Detection helpers ──────────────────────────────────────────────────────────

def get_max_conf(result) -> float:
    """Extract the max confidence value from a YOLO result. Returns 0.0 if no boxes."""
    if result.boxes is None or len(result.boxes) == 0:
        return 0.0
    return float(result.boxes.conf.max())


# ── Window helpers ─────────────────────────────────────────────────────────────

def expand_window(
    seed: int,
    frame_confs: dict[int, float],
    max_window: int,
    min_conf: float,
    miss_tolerance: int,
    total_frames: int,
) -> tuple[int, int]:
    """
    Expand a window outward from seed using per-frame confidences.

    Walks backward then forward from seed, stopping when consecutive
    low-confidence frames exceed miss_tolerance or max_window is reached.

    Returns (start, end) inclusive frame indices.
    """
    def walk(direction: int) -> int:
        last_good = seed
        misses = 0
        pos = seed + direction
        while 0 <= pos < total_frames and abs(pos - seed) <= max_window:
            conf = frame_confs.get(pos, 0.0)
            if conf >= min_conf:
                last_good = pos
                misses = 0
            else:
                misses += 1
                if misses > miss_tolerance:
                    break
            pos += direction
        return last_good

    start = walk(-1)
    end = walk(1)
    return (start, end)


def build_windows(intervals: list[tuple[int, int]], merge_gap: int) -> list[tuple[int, int]]:
    """
    Merge overlapping or nearby (start, end) intervals.

    Returns a sorted list of (start, end) inclusive frame index pairs.
    """
    if not intervals:
        return []

    sorted_intervals = sorted(intervals)
    merged = [sorted_intervals[0]]
    for start, end in sorted_intervals[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end + merge_gap:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))

    return merged


def frames_to_extract(windows: list[tuple[int, int]], stride: int = 1) -> set[int]:
    result = set()
    for start, end in windows:
        result.update(range(start, end + 1, stride))
    return result


# ── Per-video processing ───────────────────────────────────────────────────────

def process_video(
    video_path: Path,
    output_dir: Path,
    model: YOLO,
    conf: float,
    scan_step: int,
    max_window: int,
    merge_gap: int,
    stride: int,
    min_conf: float,
    miss_tolerance: int,
    device: str,
) -> tuple[int, int, int]:
    """
    Process a single video. Returns (detections, windows_found, frames_saved).
    """
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        print(f"  [ERROR] Could not open {video_path.name}")
        return 0, 0, 0

    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    print(f"  {video_path.name}: {total_frames} frames @ {fps:.0f}fps")

    # ── Pass 1: Scan for seed detections ─────────────────────────────────────
    detection_indices = []
    frame_idx = 0

    while True:
        ret = cap.grab()
        if not ret:
            break

        if frame_idx % scan_step == 0:
            ret, frame = cap.retrieve()
            if not ret:
                break

            # Monochrome → BGR for YOLO
            if len(frame.shape) == 2 or frame.shape[2] == 1:
                frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)

            results = model(frame, conf=conf, device=device, verbose=False)
            for result in results:
                if result.boxes is not None and len(result.boxes):
                    detection_indices.append(frame_idx)
                    break

        frame_idx += 1

    print(f"    Pass 1: {len(detection_indices)} seed detections in {frame_idx} frames scanned")

    if not detection_indices:
        cap.release()
        return 0, 0, 0

    # ── Pass 2: Scan candidate frames and record per-frame confidence ─────────
    # Build set of candidate frames: all frames within max_window of any seed
    candidates: set[int] = set()
    for seed in detection_indices:
        for i in range(max(0, seed - max_window), min(total_frames, seed + max_window + 1)):
            candidates.add(i)

    frame_confs: dict[int, float] = {}
    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
    frame_idx = 0

    while True:
        ret = cap.grab()
        if not ret:
            break

        if frame_idx in candidates:
            ret, frame = cap.retrieve()
            if ret:
                if len(frame.shape) == 2 or frame.shape[2] == 1:
                    frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
                results = model(frame, conf=0.01, device=device, verbose=False)
                max_c = max((get_max_conf(r) for r in results), default=0.0)
                frame_confs[frame_idx] = max_c

        frame_idx += 1

    print(f"    Pass 2: scored {len(frame_confs)} candidate frames")

    # ── Expand windows from seeds ─────────────────────────────────────────────
    intervals = [
        expand_window(seed, frame_confs, max_window, min_conf, miss_tolerance, total_frames)
        for seed in detection_indices
    ]

    windows = build_windows(intervals, merge_gap)
    needed = frames_to_extract(windows, stride)
    needed = {i for i in needed if i < total_frames}

    sizes = [end - start + 1 for start, end in windows]
    size_info = f"min={min(sizes)} max={max(sizes)} avg={sum(sizes)//len(sizes)}" if sizes else ""
    print(f"    Expanded into {len(windows)} windows ({size_info}) → {len(needed)} frames to extract")

    # ── Pass 3: Extract needed frames ─────────────────────────────────────────
    output_dir.mkdir(parents=True, exist_ok=True)
    session = video_path.parent.name  # e.g. "12-59-45" from recordings/.../12-59-45/camera_0_BASELINE_NEAR.mp4

    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
    frame_idx = 0
    saved = 0

    while True:
        ret = cap.grab()
        if not ret:
            break

        if frame_idx in needed:
            ret, frame = cap.retrieve()
            if ret:
                filename = f"{session}_frame_{frame_idx:04d}.jpg"
                out_path = output_dir / filename
                if not out_path.exists():
                    cv2.imwrite(str(out_path), frame)
                    saved += 1

        frame_idx += 1

    cap.release()
    print(f"    Pass 3: saved {saved} frames")
    return len(detection_indices), len(windows), saved


# ── Main ───────────────────────────────────────────────────────────────────────

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract frames around YOLO ball detections from tennis recordings"
    )
    parser.add_argument(
        "--model", type=str, default="models/ball_detection/weights/best.pt",
        help="Path to YOLO weights (default: models/ball_detection/weights/best.pt)"
    )
    parser.add_argument(
        "--recordings-dir", type=str, default="recordings/2026-02-23",
        help="Directory containing MP4 recordings (default: recordings/2026-02-23)"
    )
    parser.add_argument(
        "--output-dir", type=str, default="models/ball_detection/datasets/raw_frames_yolo",
        help="Output directory for extracted frames (default: models/ball_detection/datasets/raw_frames_yolo)"
    )
    parser.add_argument(
        "--conf", type=float, default=0.2,
        help="YOLO confidence threshold for seed detection scan (default: 0.2 — low for recall)"
    )
    parser.add_argument(
        "--scan-step", type=int, default=5,
        help="Scan every Nth frame with YOLO during pass 1 (default: 5)"
    )
    parser.add_argument(
        "--max-window", type=int, default=45,
        help="Hard cap on expansion: max frames from seed in each direction (default: 45 = 0.5s @ 90fps)"
    )
    parser.add_argument(
        "--min-conf", type=float, default=0.05,
        help="Stop expanding when confidence drops below this (default: 0.05)"
    )
    parser.add_argument(
        "--miss-tolerance", type=int, default=3,
        help="Consecutive low-conf frames allowed before stopping expansion (default: 3)"
    )
    parser.add_argument(
        "--merge-gap", type=int, default=10,
        help="Merge windows within this many frames of each other (default: 10)"
    )
    parser.add_argument(
        "--stride", type=int, default=3,
        help="Extract every Nth frame within each window (default: 3 — reduces output ~3×)"
    )
    parser.add_argument(
        "--device", type=str, default=None,
        help="Inference device: cuda, cpu, mps (default: auto)"
    )
    args = parser.parse_args()

    recordings_dir = Path(args.recordings_dir)
    output_dir = Path(args.output_dir)
    model_path = Path(args.model)

    if not recordings_dir.exists():
        print(f"Error: Recordings directory not found: {recordings_dir}")
        return 1
    if not model_path.exists():
        print(f"Error: Model not found: {model_path}")
        return 1

    device = args.device or ("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Loading model: {model_path}")
    model = YOLO(str(model_path))
    print(f"Device: {device}")
    print()
    print(f"Settings:")
    print(f"  Scan step      : every {args.scan_step} frames")
    print(f"  Max window     : ±{args.max_window} frames (hard cap)")
    print(f"  Min conf       : {args.min_conf} (stop expanding below this)")
    print(f"  Miss tolerance : {args.miss_tolerance} consecutive low-conf frames")
    print(f"  Merge gap      : merge windows within {args.merge_gap} frames")
    print(f"  Stride         : every {args.stride} frames within windows")
    print(f"  Confidence     : {args.conf} (seed detection threshold)")
    print()

    videos = sorted(recordings_dir.rglob("*.mp4"))
    if not videos:
        print(f"Error: No MP4 files found in {recordings_dir}")
        return 1

    total_detections = total_windows = total_saved = 0

    for video_path in videos:
        # Derive camera position from filename (e.g. "camera_0_BASELINE_NEAR.mp4" → "BASELINE_NEAR")
        match = re.match(r'camera_\d+_(.+)', video_path.stem)
        camera = match.group(1) if match else video_path.stem
        cam_output_dir = output_dir / camera

        print(f"--- {camera} ---")
        det, wins, saved = process_video(
            video_path, cam_output_dir, model,
            args.conf, args.scan_step, args.max_window, args.merge_gap, args.stride,
            args.min_conf, args.miss_tolerance, device,
        )
        total_detections += det
        total_windows += wins
        total_saved += saved
        print()

    print("=" * 50)
    print("EXTRACTION COMPLETE")
    print("=" * 50)
    print(f"  Total detections : {total_detections}")
    print(f"  Total windows    : {total_windows}")
    print(f"  Total frames     : {total_saved}")
    print(f"  Output dir       : {output_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
