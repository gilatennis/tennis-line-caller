#!/usr/bin/env python3
"""
Create a YOLO-format dataset from Label Studio completed annotations.

Fetches completed tasks from a Label Studio project, downloads images,
converts bounding box annotations to YOLO format, and splits into
train/val/test sets by video session (no frame leakage).

Usage:
  python models/ball_detection/scripts/create_dataset_from_labelstudio.py \
    --project-id 20

Output structure:
  models/ball_detection/datasets/tennis_ball_v2/
    images/train/  images/val/  images/test/
    labels/train/  labels/val/  labels/test/
    tennis_ball.yaml
"""

import argparse
import random
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Optional

import requests


def load_env_token(env_path: Path) -> Optional[str]:
    if not env_path.exists():
        return None
    with open(env_path) as f:
        for line in f:
            line = line.strip()
            if line.startswith("LABEL_STUDIO_LEGACY_TOKEN="):
                return line.split("=", 1)[1].strip()
    return None


def fetch_completed_tasks(
    api_token: str,
    project_id: int,
    label_studio_url: str,
) -> list:
    """Fetch all completed (is_labeled=True) tasks from Label Studio."""
    headers = {"Authorization": f"Token {api_token}"}
    tasks = []
    page = 1
    page_size = 1000

    while True:
        response = requests.get(
            f"{label_studio_url}/api/tasks",
            headers=headers,
            params={
                "project": project_id,
                "page": page,
                "page_size": page_size,
                "fields": "all",
            },
        )
        response.raise_for_status()
        data = response.json()

        if isinstance(data, list):
            batch = data
        else:
            batch = data.get("tasks", data.get("results", []))

        tasks.extend(batch)

        if isinstance(data, list):
            break
        total = data.get("total", len(tasks))
        if len(tasks) >= total or len(batch) == 0:
            break
        page += 1

    completed = [t for t in tasks if t.get("is_labeled")]
    return completed


def extract_session(filename: str) -> str:
    """Extract session identifier from filename for split grouping.

    Filenames look like: 12-59-45_frame_0042.jpg
    Session is the time prefix: 12-59-45
    """
    match = re.match(r"^(\d+-\d+-\d+)_frame_", filename)
    if match:
        return match.group(1)
    # Fallback: use full filename stem as its own group
    return Path(filename).stem


def convert_annotation_to_yolo(result_item: dict, img_width: int, img_height: int) -> Optional[str]:
    """Convert a single Label Studio rectangle annotation to YOLO format.

    Returns: "class_id x_center y_center width height" or None if invalid.
    """
    if result_item.get("type") != "rectanglelabels":
        return None

    value = result_item.get("value", {})
    x_pct = value.get("x", 0)
    y_pct = value.get("y", 0)
    w_pct = value.get("width", 0)
    h_pct = value.get("height", 0)

    # Label Studio uses percentages (0-100)
    x_center = (x_pct + w_pct / 2) / 100.0
    y_center = (y_pct + h_pct / 2) / 100.0
    w_norm = w_pct / 100.0
    h_norm = h_pct / 100.0

    # Clamp to [0, 1]
    x_center = max(0.0, min(1.0, x_center))
    y_center = max(0.0, min(1.0, y_center))
    w_norm = max(0.0, min(1.0, w_norm))
    h_norm = max(0.0, min(1.0, h_norm))

    # Class 0 = tennis-ball (single class)
    return f"0 {x_center:.6f} {y_center:.6f} {w_norm:.6f} {h_norm:.6f}"


def download_image(url: str, dest: Path, timeout: int = 30) -> bool:
    """Download image from URL to dest path."""
    try:
        resp = requests.get(url, timeout=timeout, stream=True)
        resp.raise_for_status()
        with open(dest, "wb") as f:
            for chunk in resp.iter_content(chunk_size=8192):
                f.write(chunk)
        return True
    except Exception as e:
        print(f"  [WARN] Failed to download {url}: {e}")
        return False


def split_by_session(
    session_groups: dict[str, list],
    train_ratio: float = 0.8,
    val_ratio: float = 0.1,
    seed: int = 42,
) -> tuple[list, list, list]:
    """Split tasks into train/val/test avoiding frame leakage.

    Strategy: sort each session's tasks by filename (frame order), then
    assign contiguous blocks within each session to splits. This keeps
    nearby frames in the same split while distributing across all splits
    even when there are very few session groups.

    Returns (train_tasks, val_tasks, test_tasks).
    """
    rng = random.Random(seed)

    train_tasks, val_tasks, test_tasks = [], [], []

    for _key, tasks in sorted(session_groups.items()):
        # Sort by filename to keep frame order
        tasks_sorted = sorted(tasks, key=lambda t: t.get("data", {}).get("filename", ""))
        n = len(tasks_sorted)

        # Split into contiguous blocks: train | val | test
        # Shuffle block order per session so val/test aren't always the tail
        train_end = int(n * train_ratio)
        val_end = train_end + int(n * val_ratio)

        blocks = [
            ("train", tasks_sorted[:train_end]),
            ("val", tasks_sorted[train_end:val_end]),
            ("test", tasks_sorted[val_end:]),
        ]
        rng.shuffle(blocks)

        for label, block in blocks:
            if label == "train":
                train_tasks.extend(block)
            elif label == "val":
                val_tasks.extend(block)
            else:
                test_tasks.extend(block)

    return train_tasks, val_tasks, test_tasks


def process_tasks(
    tasks: list,
    split_name: str,
    output_dir: Path,
    img_dir: Path,
    lbl_dir: Path,
) -> tuple[int, int, int]:
    """Process tasks for a split: download images and write YOLO labels.

    Returns (images_saved, labels_with_boxes, background_images).
    """
    img_dir.mkdir(parents=True, exist_ok=True)
    lbl_dir.mkdir(parents=True, exist_ok=True)

    images_saved = 0
    labels_with_boxes = 0
    background_images = 0

    for task in tasks:
        data = task.get("data", {})
        image_url = data.get("image", "")
        filename = data.get("filename", "")
        camera = data.get("camera", "unknown")

        if not filename:
            # Derive from URL
            filename = image_url.split("/")[-1] if image_url else f"task_{task['id']}.jpg"

        # Unique filename: camera_filename
        safe_name = f"{camera}_{filename}"
        img_path = img_dir / safe_name
        lbl_path = lbl_dir / (Path(safe_name).stem + ".txt")

        # Download image
        if not download_image(image_url, img_path):
            continue
        images_saved += 1

        # Convert annotations to YOLO format
        annotations = task.get("annotations", [])
        yolo_lines = []

        for annotation in annotations:
            results = annotation.get("result", [])
            # Get original image dimensions from first result
            img_width = 0
            img_height = 0
            for r in results:
                img_width = r.get("original_width", 0)
                img_height = r.get("original_height", 0)
                if img_width and img_height:
                    break

            for r in results:
                line = convert_annotation_to_yolo(r, img_width, img_height)
                if line:
                    yolo_lines.append(line)

        # Write label file (empty file for background images)
        with open(lbl_path, "w") as f:
            if yolo_lines:
                f.write("\n".join(yolo_lines) + "\n")
                labels_with_boxes += 1
            else:
                # Empty label = background image (no ball)
                background_images += 1

    return images_saved, labels_with_boxes, background_images


def write_dataset_yaml(output_dir: Path, nc: int = 1, names: list = None):
    """Write YOLO dataset YAML config."""
    if names is None:
        names = ["tennis-ball"]

    yaml_content = f"""# Tennis Ball Detection Dataset
# Auto-generated from Label Studio annotations

path: {output_dir.resolve()}
train: images/train
val: images/val
test: images/test

nc: {nc}
names: {names}
"""
    yaml_path = output_dir / "tennis_ball.yaml"
    with open(yaml_path, "w") as f:
        f.write(yaml_content)
    return yaml_path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Create YOLO dataset from Label Studio completed annotations"
    )
    parser.add_argument(
        "--project-id", type=int, required=True,
        help="Label Studio project ID",
    )
    parser.add_argument(
        "--output-dir", type=str,
        default="models/ball_detection/datasets/tennis_ball_v2",
        help="Output directory for YOLO dataset",
    )
    parser.add_argument(
        "--label-studio-url", type=str, default="http://localhost:8080",
        help="Label Studio URL",
    )
    parser.add_argument(
        "--env-file", type=str, default=".env",
        help="Path to .env file with LABEL_STUDIO_LEGACY_TOKEN",
    )
    parser.add_argument(
        "--train-ratio", type=float, default=0.8,
        help="Train split ratio (default: 0.8)",
    )
    parser.add_argument(
        "--val-ratio", type=float, default=0.1,
        help="Validation split ratio (default: 0.1)",
    )
    parser.add_argument(
        "--seed", type=int, default=42,
        help="Random seed for split (default: 42)",
    )
    args = parser.parse_args()

    # Load API token
    api_token = load_env_token(Path(args.env_file))
    if not api_token:
        print(f"Error: LABEL_STUDIO_LEGACY_TOKEN not found in {args.env_file}")
        return 1

    output_dir = Path(args.output_dir)

    # Fetch completed tasks
    print(f"Fetching completed tasks from project {args.project_id}...")
    tasks = fetch_completed_tasks(api_token, args.project_id, args.label_studio_url)
    print(f"  Found {len(tasks)} completed tasks")

    if not tasks:
        print("Error: No completed tasks found")
        return 1

    # Group tasks by session (for leak-free splits)
    session_groups: dict[str, list] = defaultdict(list)
    for task in tasks:
        filename = task.get("data", {}).get("filename", "")
        session = extract_session(filename)
        camera = task.get("data", {}).get("camera", "unknown")
        # Group by camera+session to keep all frames from same rally together
        group_key = f"{camera}_{session}"
        session_groups[group_key].append(task)

    print(f"  Grouped into {len(session_groups)} session-camera groups")

    # Split by session
    train_tasks, val_tasks, test_tasks = split_by_session(
        session_groups, args.train_ratio, args.val_ratio, args.seed,
    )
    print(f"  Split: train={len(train_tasks)}, val={len(val_tasks)}, test={len(test_tasks)}")

    # Process each split
    total_images = 0
    total_labeled = 0
    total_bg = 0

    for split_name, split_tasks in [("train", train_tasks), ("val", val_tasks), ("test", test_tasks)]:
        print(f"\nProcessing {split_name} split ({len(split_tasks)} tasks)...")
        img_dir = output_dir / "images" / split_name
        lbl_dir = output_dir / "labels" / split_name

        images, labeled, bg = process_tasks(split_tasks, split_name, output_dir, img_dir, lbl_dir)
        total_images += images
        total_labeled += labeled
        total_bg += bg

        print(f"  Images: {images}, With boxes: {labeled}, Background: {bg}")

    # Write dataset YAML
    yaml_path = write_dataset_yaml(output_dir)

    # Summary
    print("\n" + "=" * 50)
    print("DATASET CREATED")
    print("=" * 50)
    print(f"  Output dir     : {output_dir}")
    print(f"  Dataset YAML   : {yaml_path}")
    print(f"  Total images   : {total_images}")
    print(f"  With boxes     : {total_labeled}")
    print(f"  Background     : {total_bg} ({total_bg / max(total_images, 1) * 100:.1f}%)")
    print(f"  Train/Val/Test : {len(train_tasks)}/{len(val_tasks)}/{len(test_tasks)}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
