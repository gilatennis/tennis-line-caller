#!/usr/bin/env python3
"""
Delete all predictions from a Label Studio project.

Usage:
  python reset_predictions.py --project-id 1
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
    parser = argparse.ArgumentParser(description="Delete all predictions from a Label Studio project")
    parser.add_argument("--project-id", type=int, required=True, help="Label Studio project ID")
    parser.add_argument("--env-file", type=str, default=".env")
    parser.add_argument("--label-studio-url", type=str, default="http://localhost:8080")
    args = parser.parse_args()

    api_token = load_env_token(Path(args.env_file))
    if not api_token:
        print(f"Error: LABEL_STUDIO_LEGACY_TOKEN not found in {args.env_file}")
        return 1

    headers = {
        "Authorization": f"Token {api_token}",
        "Content-Type": "application/json",
    }

    print(f"Deleting all predictions from project {args.project_id}...")

    response = requests.post(
        f"{args.label_studio_url}/api/dm/actions",
        headers=headers,
        params={"id": "delete_tasks_predictions", "project": args.project_id},
        json={
            "project": args.project_id,
            "selectedItems": {"all": True, "excluded": []},
        },
    )

    if response.status_code not in [200, 201]:
        print(f"Error: {response.status_code}")
        print(response.text)
        return 1

    print("Done. All predictions deleted.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
