#!/usr/bin/env python3
"""Upload extracted frames to Label Studio for ball detection labeling."""

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional
import signal
import threading
from http.server import HTTPServer, SimpleHTTPRequestHandler

import requests


class CORSRequestHandler(SimpleHTTPRequestHandler):
    """HTTP request handler with CORS headers enabled."""
    
    def end_headers(self):
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', '*')
        super().end_headers()
    
    def do_OPTIONS(self):
        self.send_response(200)
        self.end_headers()


def start_cors_server(directory: Path, port: int = 9000) -> HTTPServer:
    """Start a CORS-enabled HTTP file server."""
    # Change to directory for serving, but store original
    original_dir = os.getcwd()
    os.chdir(directory)
    server = HTTPServer(('0.0.0.0', port), CORSRequestHandler)
    
    def serve():
        server.serve_forever()
    
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    
    # Restore original working directory
    os.chdir(original_dir)
    
    return server


def load_env_token(env_path: Path = Path(".env")) -> Optional[str]:
    """Load Label Studio legacy token from .env file."""
    if not env_path.exists():
        return None
    
    with open(env_path) as f:
        for line in f:
            line = line.strip()
            if line.startswith("LABEL_STUDIO_LEGACY_TOKEN="):
                return line.split("=", 1)[1].strip()
    return None


def start_file_server(directory: Path, port: int = 9000):
    """Start a CORS-enabled HTTP file server."""
    print(f"Starting CORS-enabled HTTP file server on port {port}...")
    print(f"Serving directory: {directory}")
    
    server = start_cors_server(directory, port)
    
    # Wait a moment for server to start
    time.sleep(1)
    
    # Verify server is running
    try:
        response = requests.get(f"http://localhost:{port}", timeout=5)
        print(f"File server started successfully with CORS enabled")
    except requests.exceptions.ConnectionError:
        server.shutdown()
        raise RuntimeError(f"Failed to start file server on port {port}")
    
    return server


def create_label_studio_project(
    api_token: str,
    label_studio_url: str = "http://localhost:8080",
    project_title: str = "Tennis Ball Detection v2"
) -> int:
    """Create a new Label Studio project for ball detection.
    
    Returns:
        Project ID
    """
    headers = {
        "Authorization": f"Token {api_token}",
        "Content-Type": "application/json",
    }
    
    # Project configuration with bounding box labeling
    project_config = {
        "title": project_title,
        "description": "Label tennis balls in video frames for YOLO training",
        "label_config": """<View>
  <Image name="image" value="$image"/>
  <RectangleLabels name="label" toName="image">
    <Label value="tennis-ball" background="#FFA500" hotkey="t"/>
  </RectangleLabels>
</View>""",
    }
    
    print(f"\nCreating Label Studio project: {project_title}")
    response = requests.post(
        f"{label_studio_url}/api/projects/",
        headers=headers,
        json=project_config,
    )
    
    if response.status_code != 201:
        print(f"Error creating project: {response.status_code}")
        print(f"Response: {response.text}")
        raise RuntimeError("Failed to create Label Studio project")
    
    project_id = response.json()["id"]
    print(f"Project created successfully (ID: {project_id})")
    print(f"Project URL: {label_studio_url}/projects/{project_id}")
    
    return project_id


def build_tasks_json(
    frames_dir: Path,
    file_server_port: int = 9000,
    file_server_host: str = "localhost"
) -> List[dict]:
    """Build JSON tasks list for all extracted frames.
    
    Args:
        frames_dir: Directory containing raw_frames/<camera>/<frame>.jpg
        file_server_port: Port of the local file server
        file_server_host: Host of the local file server
        
    Returns:
        List of task dictionaries
    """
    tasks = []
    
    # Iterate through camera directories
    for camera_dir in sorted(frames_dir.iterdir()):
        if not camera_dir.is_dir():
            continue
        
        camera_name = camera_dir.name
        print(f"Scanning {camera_name}...")
        
        # Get all jpg files in this camera directory
        for frame_file in sorted(camera_dir.glob("*.jpg")):
            # Build URL: http://localhost:9000/BASELINE_NEAR/12-59-45_frame_0000.jpg
            relative_path = frame_file.relative_to(frames_dir)
            image_url = f"http://{file_server_host}:{file_server_port}/{relative_path}"
            
            tasks.append({
                "data": {
                    "image": image_url,
                    "camera": camera_name,
                    "filename": frame_file.name,
                }
            })
    
    return tasks


def import_tasks_to_project(
    api_token: str,
    project_id: int,
    tasks: List[dict],
    label_studio_url: str = "http://localhost:8080"
) -> None:
    """Import tasks into Label Studio project."""
    headers = {
        "Authorization": f"Token {api_token}",
        "Content-Type": "application/json",
    }
    
    print(f"\nImporting {len(tasks)} tasks into project {project_id}...")
    
    # Label Studio import endpoint accepts JSON array of tasks
    response = requests.post(
        f"{label_studio_url}/api/projects/{project_id}/import",
        headers=headers,
        json=tasks,
    )
    
    if response.status_code not in [200, 201]:
        print(f"Error importing tasks: {response.status_code}")
        print(f"Response: {response.text}")
        raise RuntimeError("Failed to import tasks")
    
    result = response.json()
    print(f"Import successful!")
    print(f"  Tasks created: {result.get('task_count', len(tasks))}")
    print(f"  Import ID: {result.get('id', 'N/A')}")


def main():
    parser = argparse.ArgumentParser(
        description="Upload extracted frames to Label Studio for labeling"
    )
    parser.add_argument(
        "--frames-dir",
        type=str,
        default="models/ball_detection/datasets/raw_frames",
        help="Directory containing extracted frames"
    )
    parser.add_argument(
        "--env-file",
        type=str,
        default=".env",
        help="Path to .env file with LABEL_STUDIO_LEGACY_TOKEN"
    )
    parser.add_argument(
        "--label-studio-url",
        type=str,
        default="http://localhost:8080",
        help="Label Studio URL"
    )
    parser.add_argument(
        "--project-title",
        type=str,
        default="Tennis Ball Detection v2",
        help="Title for the Label Studio project"
    )
    parser.add_argument(
        "--file-server-host",
        type=str,
        default="192.168.18.46",
        help="Host for image URLs (default: 192.168.18.46)"
    )
    parser.add_argument(
        "--file-server-port",
        type=int,
        default=9000,
        help="Port for local file server"
    )
    parser.add_argument(
        "--skip-file-server",
        action="store_true",
        help="Skip starting file server (assume already running)"
    )
    parser.add_argument(
        "--project-id",
        type=int,
        default=None,
        help="Use existing project ID instead of creating new one"
    )
    
    args = parser.parse_args()
    
    # Load API token
    env_path = Path(args.env_file)
    api_token = load_env_token(env_path)
    
    if not api_token:
        print(f"Error: LABEL_STUDIO_LEGACY_TOKEN not found in {env_path}")
        print("Make sure the .env file exists and contains the token.")
        return 1
    
    # Validate frames directory (use absolute path)
    frames_dir = Path(args.frames_dir).resolve()
    if not frames_dir.exists():
        print(f"Error: Frames directory not found: {frames_dir}")
        return 1
    
    file_server_process = None
    
    try:
        # Start file server if not skipped
        if not args.skip_file_server:
            file_server_process = start_file_server(frames_dir, args.file_server_port)
        
        # Use existing project or create new one
        if args.project_id:
            project_id = args.project_id
            print(f"\nUsing existing project ID: {project_id}")
            print(f"Project URL: {args.label_studio_url}/projects/{project_id}")
        else:
            # Create Label Studio project
            project_id = create_label_studio_project(
                api_token,
                args.label_studio_url,
                args.project_title
            )
        
        # Build tasks JSON
        print("\nBuilding task list from extracted frames...")
        tasks = build_tasks_json(frames_dir, args.file_server_port, args.file_server_host)
        print(f"Found {len(tasks)} frames to upload")
        
        if len(tasks) == 0:
            print("Error: No frames found to upload")
            return 1
        
        # Import tasks
        import_tasks_to_project(
            api_token,
            project_id,
            tasks,
            args.label_studio_url
        )
        
        # Print summary
        print("\n" + "=" * 50)
        print("UPLOAD COMPLETE")
        print("=" * 50)
        if args.project_id:
            print(f"\nProject: Existing (ID: {project_id})")
        else:
            print(f"\nProject: {args.project_title}")
            print(f"Project ID: {project_id}")
        print(f"Total frames: {len(tasks)}")
        print(f"\nNext steps:")
        print(f"1. Start file server to serve images: python models/ball_detection/scripts/start_file_server.py")
        print(f"2. Open Label Studio: {args.label_studio_url}/projects/{project_id}")
        print(f"3. Start labeling frames")
        print(f"4. Export annotations when done (YOLO format)")
        
        if file_server_process:
            print(f"\nFile server is running on port {args.file_server_port}")
            print("Keep this terminal open while labeling.")
            print("Press Ctrl+C to stop the file server when done.")
            
            # Wait for interrupt
            try:
                while True:
                    time.sleep(1)
            except KeyboardInterrupt:
                print("\n\nStopping file server...")
        
        return 0
        
    except requests.exceptions.ConnectionError as e:
        print(f"\nError: Could not connect to Label Studio at {args.label_studio_url}")
        print("Make sure Label Studio is running.")
        return 1
        
    except Exception as e:
        print(f"\nError: {e}")
        return 1
        
    finally:
        # Cleanup
        if file_server_process:
            file_server_process.shutdown()
            print("File server stopped.")


if __name__ == "__main__":
    exit(main())
