#!/usr/bin/env python3
"""
Auto-Annotate Frames using Existing YOLO Model

Runs YOLO inference on all frames in a Label Studio project and uploads
detections as pre-annotations for human review.

Human workflow after running this script:
  1. Open Label Studio project
  2. Review each frame — accept correct boxes, fix wrong ones,
     add missed balls, delete false positives
  3. Submit each task when done

Usage:
  python auto_annotate.py --project-id 1 [options]

Example:
  python models/ball_detection/scripts/auto_annotate.py \\
    --project-id 1 \\
    --model models/ball_detection/weights/best.pt \\
    --conf 0.3
"""

import argparse
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import cv2
import requests
import torch
from ultralytics import YOLO


# ── Label Studio helpers ──────────────────────────────────────────────────────

def load_env_token(env_path: Path) -> Optional[str]:
    """Load Label Studio token from .env file."""
    if not env_path.exists():
        return None
    with open(env_path) as f:
        for line in f:
            line = line.strip()
            if line.startswith("LABEL_STUDIO_LEGACY_TOKEN="):
                return line.split("=", 1)[1].strip()
    return None


def fetch_all_tasks(api_token: str, project_id: int, label_studio_url: str) -> List[dict]:
    """Fetch all tasks from a Label Studio project, handling pagination."""
    headers = {"Authorization": f"Token {api_token}"}
    tasks = []
    page = 1
    page_size = 1000

    print(f"Fetching tasks from project {project_id}...")

    while True:
        response = requests.get(
            f"{label_studio_url}/api/tasks",
            headers=headers,
            params={"project": project_id, "page": page, "page_size": page_size},
        )
        response.raise_for_status()
        data = response.json()

        # API returns either a list or a paginated dict
        if isinstance(data, list):
            tasks.extend(data)
            break

        batch = data.get("tasks", data.get("results", []))
        tasks.extend(batch)
        total = data.get("total", len(tasks))
        print(f"  Fetched {len(tasks)}/{total} tasks...")

        if len(tasks) >= total or len(batch) == 0:
            break
        page += 1

    print(f"Total tasks: {len(tasks)}")
    return tasks


def upload_prediction(
    api_token: str,
    task_id: int,
    detections: List[Tuple[float, float, float, float, float]],
    img_width: int,
    img_height: int,
    label_studio_url: str,
    model_version: str,
) -> bool:
    """
    Upload YOLO detections as a Label Studio prediction.

    Label Studio uses percentage-based coordinates (0-100), not pixels.
    """
    result = []
    for x1, y1, x2, y2, conf in detections:
        result.append({
            "from_name": "label",
            "to_name": "image",
            "type": "rectanglelabels",
            "score": float(conf),
            "value": {
                "x": (x1 / img_width) * 100,
                "y": (y1 / img_height) * 100,
                "width": ((x2 - x1) / img_width) * 100,
                "height": ((y2 - y1) / img_height) * 100,
                "rotation": 0,
                "rectanglelabels": ["tennis-ball"],
            },
        })

    payload = {
        "task": task_id,
        "result": result,
        "score": float(max(d[4] for d in detections)),
        "model_version": model_version,
    }

    response = requests.post(
        f"{label_studio_url}/api/predictions/",
        headers={
            "Authorization": f"Token {api_token}",
            "Content-Type": "application/json",
        },
        json=payload,
    )
    return response.status_code in [200, 201]


# ── Inference ─────────────────────────────────────────────────────────────────

def run_inference(
    model: YOLO,
    frame_path: Path,
    conf: float,
    iou: float,
    device: str,
) -> Optional[Tuple[List[Tuple[float, float, float, float, float]], int, int]]:
    """
    Run YOLO inference on a single frame.

    Returns:
        (detections, img_width, img_height) or None on read error.
        detections: list of (x1, y1, x2, y2, confidence) in pixels.
    """
    frame = cv2.imread(str(frame_path))
    if frame is None:
        return None

    img_h, img_w = frame.shape[:2]

    # Camera is monochrome — ensure 3-channel input for YOLO
    if len(frame.shape) == 2 or frame.shape[2] == 1:
        frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)

    results = model(frame, conf=conf, iou=iou, device=device, verbose=False)

    detections = []
    for result in results:
        if result.boxes is None:
            continue
        boxes = result.boxes.xyxy.cpu().numpy()
        confs = result.boxes.conf.cpu().numpy()
        for box, c in zip(boxes, confs):
            x1, y1, x2, y2 = box
            detections.append((float(x1), float(y1), float(x2), float(y2), float(c)))

    return detections, img_w, img_h


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Auto-annotate Label Studio tasks using YOLO model"
    )
    parser.add_argument(
        "--project-id", type=int, required=True,
        help="Label Studio project ID"
    )
    parser.add_argument(
        "--model", type=str, default="models/ball_detection/weights/best.pt",
        help="Path to YOLO weights (default: models/ball_detection/weights/best.pt)"
    )
    parser.add_argument(
        "--conf", type=float, default=0.3,
        help="Confidence threshold (default: 0.3 — low to maximise recall for human review)"
    )
    parser.add_argument(
        "--iou", type=float, default=0.7,
        help="IoU threshold for NMS (default: 0.7)"
    )
    parser.add_argument(
        "--frames-dir", type=str, default="models/ball_detection/datasets/raw_frames",
        help="Directory containing extracted frames"
    )
    parser.add_argument(
        "--env-file", type=str, default=".env",
        help="Path to .env file with LABEL_STUDIO_LEGACY_TOKEN"
    )
    parser.add_argument(
        "--label-studio-url", type=str, default="http://localhost:8080",
        help="Label Studio URL (default: http://localhost:8080)"
    )
    parser.add_argument(
        "--device", type=str, default=None,
        help="Inference device: cuda, cpu, mps (default: auto)"
    )
    parser.add_argument(
        "--no-skip-existing", action="store_true",
        help="Re-annotate tasks that already have predictions (default: skip them)"
    )
    args = parser.parse_args()

    skip_existing = not args.no_skip_existing

    # Load API token
    api_token = load_env_token(Path(args.env_file))
    if not api_token:
        print(f"Error: LABEL_STUDIO_LEGACY_TOKEN not found in {args.env_file}")
        return 1

    # Validate paths
    frames_dir = Path(args.frames_dir).resolve()
    if not frames_dir.exists():
        print(f"Error: Frames directory not found: {frames_dir}")
        return 1

    model_path = Path(args.model)
    if not model_path.exists():
        print(f"Error: Model not found: {model_path}")
        return 1

    # Load YOLO model
    print(f"Loading model: {model_path}")
    model = YOLO(str(model_path))
    device = args.device or ("cuda" if torch.cuda.is_available() else "cpu")
    print(f"Using device: {device}")

    # Fetch tasks and build filename -> task lookup
    try:
        tasks = fetch_all_tasks(api_token, args.project_id, args.label_studio_url)
    except requests.exceptions.ConnectionError:
        print(f"Error: Could not connect to Label Studio at {args.label_studio_url}")
        return 1

    task_lookup: Dict[str, dict] = {}
    for task in tasks:
        filename = task.get("data", {}).get("filename")
        camera = task.get("data", {}).get("camera")
        if filename and camera:
            task_lookup[f"{camera}/{filename}"] = task

    # Run inference and upload predictions
    print(f"\nRunning inference...")
    print(f"  Confidence threshold : {args.conf} (low — maximise recall for review)")
    print(f"  Skip existing        : {skip_existing}")
    print()

    total = annotated = skipped = no_detection = errors = 0

    for camera_dir in sorted(frames_dir.iterdir()):
        if not camera_dir.is_dir():
            continue

        camera_name = camera_dir.name
        print(f"--- {camera_name} ---")

        for frame_path in sorted(camera_dir.glob("*.jpg")):
            total += 1
            key = f"{camera_name}/{frame_path.name}"
            task = task_lookup.get(key)

            if task is None:
                print(f"  [WARN] No task found for {key}")
                errors += 1
                continue

            task_id = task["id"]

            if skip_existing and task.get("predictions_count", 0) > 0:
                skipped += 1
                continue

            result = run_inference(model, frame_path, args.conf, args.iou, device)
            if result is None:
                print(f"  [WARN] Could not read {frame_path.name}")
                errors += 1
                continue

            detections, img_w, img_h = result

            if not detections:
                no_detection += 1
                continue

            success = upload_prediction(
                api_token, task_id, detections, img_w, img_h,
                args.label_studio_url, model_path.name,
            )
            if success:
                annotated += 1
            else:
                print(f"  [WARN] Failed to upload prediction for task {task_id}")
                errors += 1

            if total % 100 == 0:
                print(f"  [{total}/{len(tasks)}] annotated={annotated} no_detection={no_detection} skipped={skipped}")

    print()
    print("=" * 50)
    print("AUTO-ANNOTATION COMPLETE")
    print("=" * 50)
    print(f"  Total processed  : {total}")
    print(f"  Pre-annotated    : {annotated}  (predictions uploaded)")
    print(f"  No detection     : {no_detection}  (ball not found — label manually)")
    print(f"  Skipped          : {skipped}  (already had predictions)")
    print(f"  Errors           : {errors}")
    print()
    print(f"Open Label Studio to review:")
    print(f"  {args.label_studio_url}/projects/{args.project_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
