#!/usr/bin/env python3
"""
Update image URLs in Label Studio tasks from one host to another.

Use this when the file server host changes (e.g. localhost → LAN IP).

Usage:
  python update_task_urls.py --project-id 1 --from-host localhost --to-host 192.168.1.x
  python update_task_urls.py --project-id 1 --to-host 192.168.1.x   # --from-host defaults to localhost

Example:
  python models/ball_detection/scripts/update_task_urls.py \\
    --project-id 19 \\
    --to-host 192.168.1.50
"""

import argparse
import sys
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


def fetch_all_tasks(headers: dict, project_id: int, label_studio_url: str) -> list:
    tasks = []
    page = 1
    page_size = 1000

    while True:
        response = requests.get(
            f"{label_studio_url}/api/tasks",
            headers=headers,
            params={"project": project_id, "page": page, "page_size": page_size},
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
    parser = argparse.ArgumentParser(description="Update image URLs in Label Studio tasks")
    parser.add_argument("--project-id", type=int, required=True)
    parser.add_argument("--from-host", type=str, default="localhost",
                        help="Host to replace (default: localhost)")
    parser.add_argument("--to-host", type=str, required=True,
                        help="New host (e.g. 192.168.1.50)")
    parser.add_argument("--env-file", type=str, default=".env")
    parser.add_argument("--label-studio-url", type=str, default="http://localhost:8080")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print what would change without making any updates")
    args = parser.parse_args()

    api_token = load_env_token(Path(args.env_file))
    if not api_token:
        print(f"Error: LABEL_STUDIO_LEGACY_TOKEN not found in {args.env_file}")
        return 1

    headers = {
        "Authorization": f"Token {api_token}",
        "Content-Type": "application/json",
    }

    try:
        tasks = fetch_all_tasks(headers, args.project_id, args.label_studio_url)
    except requests.exceptions.ConnectionError:
        print(f"Error: Could not connect to Label Studio at {args.label_studio_url}")
        return 1

    print(f"Fetched {len(tasks)} tasks")

    to_update = []
    for task in tasks:
        data = task.get("data", {})
        image_url = data.get("image", "")
        if args.from_host in image_url:
            to_update.append(task)

    print(f"Tasks with '{args.from_host}' in image URL: {len(to_update)}")

    if not to_update:
        print("Nothing to update.")
        return 0

    # Show a sample
    sample = to_update[0].get("data", {}).get("image", "")
    new_sample = sample.replace(args.from_host, args.to_host)
    print(f"\nExample change:")
    print(f"  Before : {sample}")
    print(f"  After  : {new_sample}")

    if args.dry_run:
        print(f"\n--dry-run: no changes made.")
        return 0

    print(f"\nUpdating {len(to_update)} tasks...")
    updated = errors = 0

    for i, task in enumerate(to_update):
        data = dict(task["data"])
        data["image"] = data["image"].replace(args.from_host, args.to_host)

        response = requests.patch(
            f"{args.label_studio_url}/api/tasks/{task['id']}",
            headers=headers,
            json={"data": data},
        )
        if response.status_code in (200, 201):
            updated += 1
        else:
            print(f"  [WARN] Task {task['id']} failed: {response.status_code} {response.text}")
            errors += 1

        if (i + 1) % 500 == 0:
            print(f"  {i + 1}/{len(to_update)} updated...")

    print(f"\nDone. Updated: {updated}  Errors: {errors}")
    return 0 if errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
