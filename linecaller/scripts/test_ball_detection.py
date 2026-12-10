#!/usr/bin/env python3
"""
Tennis Ball Detection - Video Testing Tool

CLI tool to test tennis ball detection on video files.
Loads video, runs YOLO detection, displays results with navigation controls.

Usage:
  # Interactive (step frame by frame)
  python test_ball_detection.py <video_path> [options]

  # Playback (continuous, optionally save annotated video)
  python test_ball_detection.py <video_path> --mode playback --output out.mp4

Controls (interactive mode):
  .           Next frame
  ,           Previous frame
  q / ESC     Quit
  r           Re-run detection on current frame

Example:
  python scripts/test_ball_detection.py ../recordings/2026-02-23/13-06-41/camera_0_BASELINE_NEAR.mp4 \
    --model models/ball_detection/weights/best.pt --imgsz 1280
"""

import argparse
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np
import torch
from ultralytics import YOLO


def parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(description="Test tennis ball detection on video files")
    parser.add_argument("video_path", type=str, help="Path to input video file")
    parser.add_argument(
        "--model",
        type=str,
        default="models/ball_detection/weights/best.pt",
        help="Path to YOLO model weights (default: models/ball_detection/weights/best.pt relative to project root)",
    )
    parser.add_argument("--conf", type=float, default=0.7, help="Confidence threshold (default: 0.5)")
    # - Lower IoU (0.5): More aggressive NMS, removes more boxes (risk: might merge close balls)
    # - Higher IoU (0.9): Less aggressive, keeps more boxes (risk: duplicate detections)
    parser.add_argument("--iou", type=float, default=0.7, help="IoU threshold for NMS (default: 0.7)")
    parser.add_argument(
        "--device",
        type=str,
        default=None,
        help="Device for inference: cuda, cpu, or mps (default: auto)",
    )
    parser.add_argument(
        "--imgsz",
        type=int,
        default=1280,
        help="Inference image size (default: 1280 to match training — critical for small-ball recall)",
    )
    parser.add_argument(
        "--mode",
        type=str,
        choices=["interactive", "playback"],
        default="interactive",
        help="interactive: step frame-by-frame; playback: continuous playback (default: interactive)",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Path to save annotated video (playback mode only). E.g. out.mp4",
    )
    parser.add_argument("--start-frame", type=int, default=0, help="Frame index to start at (default: 0)")
    parser.add_argument("--max-frames", type=int, default=None, help="Max frames to process (default: all)")
    return parser.parse_args()


class BallDetector:
    """Simple YOLO-based tennis ball detector with caching."""

    def __init__(
        self,
        model_path: str,
        conf: float,
        iou: float,
        imgsz: int = 1280,
        device: Optional[str] = None,
    ):
        """
        Initialize detector.

        Args:
          model_path: Path to YOLO weights
          conf: Confidence threshold
          iou: IoU threshold for NMS
          imgsz: Inference image size
          device: Inference device (cuda/cpu/mps)
        """
        self.conf = conf
        self.iou = iou
        self.imgsz = imgsz

        # Resolve device
        if device:
            self.device = device
        elif torch.cuda.is_available():
            self.device = "cuda"
        else:
            self.device = "cpu"

        # Load model
        print(f"Loading model from {model_path}...")
        self.model = YOLO(model_path)
        self.model.to(self.device)
        print(f"Model loaded. Using device: {self.device}, imgsz: {self.imgsz}")

        # Simple cache: frame_idx -> detections
        self._cache: Dict[int, List[Tuple[float, float, float, float, float]]] = {}

    def detect(
        self, frame: np.ndarray, frame_idx: int, force: bool = False
    ) -> List[Tuple[float, float, float, float, float]]:
        """
        Run detection on frame.

        Args:
          frame: Input image (BGR)
          frame_idx: Frame index for caching
          force: If True, ignore cache and re-run detection

        Returns:
          List of detections: (x1, y1, x2, y2, confidence)
        """
        # Check cache
        if not force and frame_idx in self._cache:
            return self._cache[frame_idx]

        # Run inference
        results = self.model(
            frame,
            conf=self.conf,
            iou=self.iou,
            imgsz=self.imgsz,
            device=self.device,
            verbose=False,
        )

        # Extract detections
        detections = []
        for result in results:
            if result.boxes is not None:
                boxes = result.boxes.xyxy.cpu().numpy()
                confs = result.boxes.conf.cpu().numpy()

                for box, conf in zip(boxes, confs):
                    x1, y1, x2, y2 = box
                    detections.append((float(x1), float(y1), float(x2), float(y2), float(conf)))

        # Cache result
        self._cache[frame_idx] = detections

        return detections


def draw_detections(frame: np.ndarray, detections: List[Tuple[float, float, float, float, float]]) -> np.ndarray:
    """
    Draw bounding boxes on frame.

    Args:
      frame: Input image
      detections: List of (x1, y1, x2, y2, conf)

    Returns:
      Annotated frame
    """
    annotated = frame.copy()

    for x1, y1, x2, y2, conf in detections:
        # Draw green box
        pt1 = (int(x1), int(y1))
        pt2 = (int(x2), int(y2))
        cv2.rectangle(annotated, pt1, pt2, (0, 255, 0), 2)

        # Draw label with confidence
        label = f"ball: {conf:.2f}"
        label_size, _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 2)
        label_y = int(y1) - 5 if int(y1) > 20 else int(y1) + 20

        # Label background
        cv2.rectangle(
            annotated,
            (int(x1), label_y - label_size[1] - 5),
            (int(x1) + label_size[0], label_y + 5),
            (0, 255, 0),
            -1,
        )

        # Label text
        cv2.putText(annotated, label, (int(x1), label_y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 2)

    return annotated


def draw_overlay(frame: np.ndarray, frame_idx: int, total_frames: int, num_detections: int) -> np.ndarray:
    """
    Draw control overlay and frame info.

    Args:
      frame: Input image
      frame_idx: Current frame index
      total_frames: Total frames in video
      num_detections: Number of detections in current frame

    Returns:
      Frame with overlay
    """
    overlay = frame.copy()
    h, w = frame.shape[:2]

    # Semi-transparent black background for controls
    cv2.rectangle(overlay, (10, 10), (350, 160), (0, 0, 0), -1)
    cv2.addWeighted(overlay, 0.6, frame, 0.4, 0, frame)

    # Control instructions
    controls = [
        "Controls:",
        ".       : Next frame",
        ",       : Previous frame",
        "SHIFT+. : Skip 10 frames",
        "SHIFT+, : Back 10 frames",
        "r       : Re-run detection",
        "q/ESC   : Quit",
    ]

    y_offset = 30
    for i, text in enumerate(controls):
        color = (255, 255, 255) if i == 0 else (200, 200, 200)
        cv2.putText(frame, text, (20, y_offset + i * 22), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1)

    # Frame counter (top right)
    counter_text = f"Frame: {frame_idx}/{total_frames}"
    cv2.putText(
        frame,
        counter_text,
        (w - 200, 30),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.6,
        (255, 255, 255),
        2,
    )

    # Detection count
    detect_text = f"Detections: {num_detections}"
    cv2.putText(
        frame,
        detect_text,
        (w - 200, 55),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.6,
        (0, 255, 0) if num_detections > 0 else (128, 128, 128),
        2,
    )

    return frame


def run_playback(
    cap: cv2.VideoCapture,
    detector: "BallDetector",
    start_frame: int,
    end_frame: int,
    fps: float,
    width: int,
    height: int,
    output_path: Optional[str],
) -> None:
    """Continuous playback with optional annotated video output."""
    writer = None
    if output_path:
        out_path = Path(output_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(str(out_path), fourcc, fps, (width, height))
        if not writer.isOpened():
            raise RuntimeError(f"Could not open video writer for {out_path}")
        print(f"Writing annotated video to: {out_path}")

    window_name = "Tennis Ball Detection (playback) - Press 'q' to quit"
    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL | cv2.WINDOW_FREERATIO)

    cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)

    total = end_frame - start_frame
    processed = 0
    frames_with_ball = 0
    total_detections = 0
    t_start = time.perf_counter()

    print(f"\nPlayback: frames {start_frame}..{end_frame - 1} ({total} frames)")

    for frame_idx in range(start_frame, end_frame):
        ret, frame = cap.read()
        if not ret:
            print(f"Stream ended at frame {frame_idx}")
            break

        detections = detector.detect(frame, frame_idx)
        annotated = draw_detections(frame, detections)
        annotated = draw_overlay(annotated, frame_idx, end_frame, len(detections))

        if writer is not None:
            writer.write(annotated)

        cv2.imshow(window_name, annotated)

        processed += 1
        total_detections += len(detections)
        if detections:
            frames_with_ball += 1

        # 1ms wait: playback runs at inference speed, not native fps
        key = cv2.waitKey(1) & 0xFF
        if key == ord("q") or key == 27:
            print("\nInterrupted by user")
            break

    elapsed = time.perf_counter() - t_start
    inference_fps = processed / elapsed if elapsed > 0 else 0.0

    if writer is not None:
        writer.release()
    cv2.destroyAllWindows()

    print("\n" + "=" * 50)
    print("PLAYBACK STATS")
    print("=" * 50)
    print(f"  Frames processed   : {processed}")
    print(f"  Elapsed            : {elapsed:.1f}s")
    print(f"  Inference FPS      : {inference_fps:.1f}")
    print(f"  Frames with ball   : {frames_with_ball} ({frames_with_ball / max(processed, 1) * 100:.1f}%)")
    print(f"  Total detections   : {total_detections}")
    print(f"  Avg det / frame    : {total_detections / max(processed, 1):.2f}")


def main():
    """Main function."""
    args = parse_args()

    # Validate paths
    video_path = Path(args.video_path)
    if not video_path.exists():
        print(f"Error: Video file not found: {video_path}")
        sys.exit(1)

    # Determine model path
    # if args.model:
    model_path = Path(args.model)
    # else:
    #   # Default: find model relative to project root
    #   # Script is at: processing/scripts/test_ball_detection.py
    #   # Model is at: models/ball_detection/weights/best.pt
    #   script_dir = Path(__file__).parent
    #   project_root = script_dir.parent.parent  # Go up to project root
    #   model_path = project_root / "models" / "ball_detection" / "weights" / "best.pt"

    if not model_path.exists():
        print(f"Error: Model file not found: {model_path}")
        print("Please provide path with --model or ensure model is at models/ball_detection/weights/best.pt")
        sys.exit(1)

    # Open video
    print(f"Opening video: {video_path}")
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        print(f"Error: Could not open video: {video_path}")
        sys.exit(1)

    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = cap.get(cv2.CAP_PROP_FPS)
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    print(f"Video info: {width}x{height} @ {fps:.1f}fps, {total_frames} frames")

    # Initialize detector
    detector = BallDetector(str(model_path), args.conf, args.iou, args.imgsz, args.device)

    # Clamp frame range
    start_frame = max(0, min(args.start_frame, total_frames - 1))
    end_frame = total_frames if args.max_frames is None else min(total_frames, start_frame + args.max_frames)

    if args.mode == "playback":
        run_playback(cap, detector, start_frame, end_frame, fps, width, height, args.output)
        cap.release()
        return

    # Initialize display
    window_name = "Tennis Ball Detection - Press 'q' to quit"
    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL | cv2.WINDOW_FREERATIO)

    # State
    current_frame = start_frame

    print("\nStarting interactive mode...")
    print("Controls: '.' = next, ',' = prev, 'r' = re-detect, 'q' = quit")

    while True:
        # Seek to current frame
        cap.set(cv2.CAP_PROP_POS_FRAMES, current_frame)
        ret, frame = cap.read()

        if not ret:
            print(f"Error: Could not read frame {current_frame}")
            break

        # Run detection
        detections = detector.detect(frame, current_frame)

        # Draw results
        annotated = draw_detections(frame, detections)
        annotated = draw_overlay(annotated, current_frame, total_frames, len(detections))

        # Show frame
        cv2.imshow(window_name, annotated)

        # Handle keypress
        key = cv2.waitKey(0) & 0xFF

        if key == ord("q") or key == 27:  # q or ESC
            print("\nQuitting...")
            break
        elif key == ord("."):  # Next frame
            if current_frame < total_frames - 1:
                current_frame += 1
            else:
                print("Already at last frame")
        elif key == ord(">"):  # SHIFT + . : Skip 10 frames forward
            new_frame = min(current_frame + 10, total_frames - 1)
            if new_frame != current_frame:
                current_frame = new_frame
                print(f"Skipped to frame {current_frame}")
            else:
                print("Already at last frame")
        elif key == ord(","):  # Previous frame
            if current_frame > 0:
                current_frame -= 1
            else:
                print("Already at first frame")
        elif key == ord("<"):  # SHIFT + , : Skip 10 frames backward
            new_frame = max(current_frame - 10, 0)
            if new_frame != current_frame:
                current_frame = new_frame
                print(f"Skipped to frame {current_frame}")
            else:
                print("Already at first frame")
        elif key == ord("r"):  # Re-run detection
            print(f"Re-running detection on frame {current_frame}...")
            detections = detector.detect(frame, current_frame, force=True)
            print(f"Found {len(detections)} detections")
        # Ignore other keys

    # Cleanup
    cap.release()
    cv2.destroyAllWindows()
    print("Done!")


if __name__ == "__main__":
    main()
