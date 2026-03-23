#!/usr/bin/env python3
"""
Copy completed annotations from one Label Studio project to another.

Fetches all tasks with annotations from the source project, matches them
to tasks in the destination project by filename, then creates the same
annotations in the destination project.

Usage:
  python copy_annotations.py --src 19 --dst 20

Example:
  python models/ball_detection/scripts/copy_annotations.py \\
    --src 19 --dst 20 --dry-run
"""

import argparse
import sys
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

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


def filename_from_url(url: str) -> str:
    """Extract just the filename from an image URL."""
    return urlparse(url).path.split("/")[-1]


def fetch_all_tasks(headers: dict, project_id: int, label_studio_url: str) -> list:
    tasks = []
    page = 1
    while True:
        response = requests.get(
            f"{label_studio_url}/api/tasks",
            headers=headers,
            params={"project": project_id, "page": page, "page_size": 1000},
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


def fetch_task_annotations(headers: dict, task_id: int, label_studio_url: str) -> list:
    response = requests.get(
        f"{label_studio_url}/api/tasks/{task_id}/annotations/",
        headers=headers,
    )
    response.raise_for_status()
    return response.json()


def fetch_task_predictions(headers: dict, task_id: int, label_studio_url: str) -> list:
    response = requests.get(
        f"{label_studio_url}/api/predictions",
        headers=headers,
        params={"task": task_id},
    )
    response.raise_for_status()
    data = response.json()
    # API may return list or paginated dict
    if isinstance(data, list):
        return data
    return data.get("results", [])


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Copy annotations from one Label Studio project to another"
    )
    parser.add_argument("--src", type=int, required=True, help="Source project ID")
    parser.add_argument("--dst", type=int, required=True, help="Destination project ID")
    parser.add_argument("--env-file", type=str, default=".env")
    parser.add_argument("--label-studio-url", type=str, default="http://localhost:8080")
    parser.add_argument(
        "--copy-predictions", action="store_true",
        help="Also copy predictions (pre-annotations)"
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print what would happen without making any changes"
    )
    args = parser.parse_args()

    api_token = load_env_token(Path(args.env_file))
    if not api_token:
        print(f"Error: LABEL_STUDIO_LEGACY_TOKEN not found in {args.env_file}")
        return 1

    headers = {
        "Authorization": f"Token {api_token}",
        "Content-Type": "application/json",
    }
    url = args.label_studio_url

    print(f"Fetching tasks from project {args.src}...")
    try:
        src_tasks = fetch_all_tasks(headers, args.src, url)
    except requests.exceptions.ConnectionError:
        print(f"Error: Could not connect to Label Studio at {url}")
        return 1

    # Keep only tasks that have annotations
    annotated = [t for t in src_tasks if t.get("annotations_results") or t.get("total_annotations", 0) > 0]
    print(f"  {len(src_tasks)} total tasks, {len(annotated)} with annotations")

    if not annotated:
        print("No annotated tasks found in source project.")
        return 0

    print(f"\nFetching tasks from project {args.dst}...")
    dst_tasks = fetch_all_tasks(headers, args.dst, url)
    print(f"  {len(dst_tasks)} total tasks")

    # Build filename → task lookup for destination
    dst_by_filename: dict[str, dict] = {}
    for t in dst_tasks:
        fname = filename_from_url(t.get("data", {}).get("image", ""))
        if fname:
            dst_by_filename[fname] = t

    print(f"\nMatching tasks by filename...")
    matched = []
    unmatched = []
    for t in annotated:
        fname = filename_from_url(t.get("data", {}).get("image", ""))
        dst = dst_by_filename.get(fname)
        if dst:
            matched.append((t, dst))
        else:
            unmatched.append(fname)

    print(f"  Matched: {len(matched)}  Unmatched: {len(unmatched)}")
    if unmatched:
        print(f"  (first 5 unmatched: {unmatched[:5]})")

    if not matched:
        print("No matches found — nothing to copy.")
        return 0

    if args.dry_run:
        print(f"\n--dry-run: would copy annotations for {len(matched)} tasks")
        for src_t, dst_t in matched[:5]:
            fname = filename_from_url(src_t["data"]["image"])
            print(f"  {fname}  →  dst task {dst_t['id']}")
        if len(matched) > 5:
            print(f"  ... and {len(matched) - 5} more")
        return 0

    print(f"\nCopying annotations to project {args.dst}...")
    copied = skipped = errors = 0

    for src_task, dst_task in matched:
        src_id = src_task["id"]
        dst_id = dst_task["id"]

        # Fetch full annotations for this source task
        try:
            annotations = fetch_task_annotations(headers, src_id, url)
        except requests.exceptions.HTTPError as e:
            print(f"  [WARN] Could not fetch annotations for src task {src_id}: {e}")
            errors += 1
            continue

        for ann in annotations:
            result = ann.get("result", [])
            if not result:
                skipped += 1
                continue

            payload = {
                "result": result,
            }
            resp = requests.post(f"{url}/api/tasks/{dst_id}/annotations/", headers=headers, json=payload)
            if resp.status_code in (200, 201):
                copied += 1
            else:
                print(f"  [WARN] Failed to copy annotation to dst task {dst_id}: {resp.status_code} {resp.text[:200]}")
                errors += 1

        if args.copy_predictions:
            try:
                predictions = fetch_task_predictions(headers, src_id, url)
            except requests.exceptions.HTTPError as e:
                print(f"  [WARN] Could not fetch predictions for src task {src_id}: {e}")
                continue

            for pred in predictions:
                result = pred.get("result", [])
                if not result:
                    continue
                payload = {
                    "task": dst_id,
                    "result": result,
                    "score": pred.get("score"),
                    "model_version": pred.get("model_version", "copied"),
                }
                resp = requests.post(f"{url}/api/predictions/", headers=headers, json=payload)
                if resp.status_code not in (200, 201):
                    print(f"  [WARN] Failed to copy prediction to dst task {dst_id}: {resp.status_code}")

    print(f"\n{'=' * 50}")
    print(f"DONE")
    print(f"{'=' * 50}")
    print(f"  Annotations copied : {copied}")
    print(f"  Skipped (empty)    : {skipped}")
    print(f"  Errors             : {errors}")
    return 0 if errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
