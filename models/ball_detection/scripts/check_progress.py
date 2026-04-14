#!/usr/bin/env python3
"""
Check annotation progress in a Label Studio project.

Prints:
  - Total tasks
  - Completed (submitted) tasks
  - Remaining tasks
  - Last completed task (by annotation timestamp)

Usage:
  python check_progress.py --project-id 1
"""

import argparse
import sys
from pathlib import Path
from typing import Optional
from pprint import pprint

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


def fetch_all_tasks(api_token: str, project_id: int, label_studio_url: str) -> list:
    headers = {"Authorization": f"Token {api_token}"}
    tasks = []
    page = 1
    page_size = 1000

    while True:
        response = requests.get(
            f"{label_studio_url}/api/tasks",
            headers=headers,
            params={"project": project_id, "page": page, "page_size": page_size, "fields": "all"},
        )
        response.raise_for_status()
        data = response.json()

        if isinstance(data, list):
            tasks.extend(data)
            break

        batch = data.get("tasks", data.get("results", []))
        tasks.extend(batch)
        total = data.get("total", len(tasks))

        if len(tasks) >= total or len(batch) == 0:
            break
        page += 1

    return tasks


def main() -> int:
    parser = argparse.ArgumentParser(description="Check Label Studio annotation progress")
    parser.add_argument("--project-id", type=int, required=True, help="Label Studio project ID")
    parser.add_argument("--env-file", type=str, default=".env")
    parser.add_argument("--label-studio-url", type=str, default="http://localhost:8080")
    args = parser.parse_args()

    api_token = load_env_token(Path(args.env_file))
    if not api_token:
        print(f"Error: LABEL_STUDIO_LEGACY_TOKEN not found in {args.env_file}")
        return 1

    try:
        tasks = fetch_all_tasks(api_token, args.project_id, args.label_studio_url)
    except requests.exceptions.ConnectionError:
        print(f"Error: Could not connect to Label Studio at {args.label_studio_url}")
        return 1

    total = len(tasks)
    completed = [t for t in tasks if t.get("is_labeled")]
    remaining = total - len(completed)

    # Count bounding boxes across all completed tasks
    total_bounding_boxes = 0
    completed_without_annotations = 0
    no_annotation_by_camera = {}
    camera_counts = {}
    for t in completed:
        camera = t.get("data", {}).get("camera", "unknown")
        annotations = t.get("annotations", [])
        task_boxes = sum(len(a.get("result", [])) for a in annotations)
        total_bounding_boxes += task_boxes
        if task_boxes == 0:
            completed_without_annotations += 1
            no_annotation_by_camera[camera] = no_annotation_by_camera.get(camera, 0) + 1
        else:
            camera_counts[camera] = camera_counts.get(camera, 0) + 1

    print(f"Project {args.project_id} — annotation progress")
    print(f"  Total     : {total}")
    print(f"  Completed : {len(completed)}  ({len(completed) / total * 100:.1f}%)" if total else "  Completed : 0")
    print(f"  Remaining : {remaining}")

    print(f"  Bounding boxes: {total_bounding_boxes}")
    if completed_without_annotations:
        print(f"  Completed (no annotations): {completed_without_annotations}")
        for camera in sorted(no_annotation_by_camera.keys()):
            print(f"    {camera}: {no_annotation_by_camera[camera]}")

    if camera_counts:
        print()
        print("  Completed tasks by camera:")
        for camera in sorted(camera_counts.keys()):
            print(f"    {camera}: {camera_counts[camera]}")

    if completed:
        last = max(completed, key=lambda t: t.get("id", 0))
        camera = last.get("data", {}).get("camera", "")
        filename = last.get("data", {}).get("filename", "")
        task_id = last.get("id", "")

        print()
        print(f"  Last completed task")
        print(f"    ID       : {task_id}")
        print(f"    Camera   : {camera}")
        print(f"    File     : {filename}")
        print(f"    URL      : {args.label_studio_url}/projects/{args.project_id}/data?task={task_id}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
