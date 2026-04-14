#!/usr/bin/env python3
"""
Mark a range of Label Studio tasks as complete by creating empty annotations.

Usage:
  python complete_tasks.py --project-id 20 --start-id 50351 --end-id 50464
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


def main() -> int:
    parser = argparse.ArgumentParser(description="Mark Label Studio tasks as complete")
    parser.add_argument("--project-id", type=int, required=True, help="Label Studio project ID")
    parser.add_argument("--start-id", type=int, required=True, help="First task ID (inclusive)")
    parser.add_argument("--end-id", type=int, required=True, help="Last task ID (inclusive)")
    parser.add_argument("--env-file", type=str, default=".env")
    parser.add_argument("--label-studio-url", type=str, default="http://localhost:8080")
    parser.add_argument("--dry-run", action="store_true", help="Print what would be done without making changes")
    args = parser.parse_args()

    api_token = load_env_token(Path(args.env_file))
    if not api_token:
        print(f"Error: LABEL_STUDIO_LEGACY_TOKEN not found in {args.env_file}")
        return 1

    headers = {"Authorization": f"Token {api_token}", "Content-Type": "application/json"}
    task_ids = range(args.start_id, args.end_id + 1)
    total = len(task_ids)

    print(f"{'[DRY RUN] ' if args.dry_run else ''}Completing {total} tasks ({args.start_id}–{args.end_id})")

    success = 0
    skipped = 0
    failed = 0

    for task_id in task_ids:
        if args.dry_run:
            print(f"  Would create empty annotation for task {task_id}")
            success += 1
            continue

        try:
            response = requests.post(
                f"{args.label_studio_url}/api/tasks/{task_id}/annotations",
                headers=headers,
                json={"result": [], "was_cancelled": False},
            )
            if response.status_code == 201:
                success += 1
            elif response.status_code == 404:
                skipped += 1
                print(f"  Task {task_id} not found, skipping")
            else:
                failed += 1
                print(f"  Task {task_id} failed: {response.status_code} {response.text[:100]}")
        except requests.exceptions.ConnectionError:
            print(f"Error: Could not connect to Label Studio at {args.label_studio_url}")
            return 1

    print(f"\nDone: {success} completed, {skipped} skipped, {failed} failed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
