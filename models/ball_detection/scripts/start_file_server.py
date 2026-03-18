#!/usr/bin/env python3
"""Start a standalone CORS-enabled HTTP file server for Label Studio image serving."""

import argparse
import os
import sys
import time
from pathlib import Path
from http.server import HTTPServer, SimpleHTTPRequestHandler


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
    os.chdir(directory)
    server = HTTPServer(('0.0.0.0', port), CORSRequestHandler)
    return server


def main():
    parser = argparse.ArgumentParser(
        description="Start CORS-enabled HTTP file server for Label Studio"
    )
    parser.add_argument(
        "--directory",
        type=str,
        default="models/ball_detection/datasets/raw_frames",
        help="Directory to serve files from"
    )
    parser.add_argument(
        "--port",
        type=int,
        default=9000,
        help="Port to serve on (default: 9000)"
    )
    
    args = parser.parse_args()
    
    serve_dir = Path(args.directory)
    if not serve_dir.exists():
        print(f"Error: Directory not found: {serve_dir}")
        return 1
    
    print(f"Starting CORS-enabled HTTP file server")
    print(f"  Directory: {serve_dir.absolute()}")
    print(f"  Port: {args.port}")
    print(f"  URL: http://localhost:{args.port}")
    print()
    print("CORS headers enabled for Label Studio compatibility")
    print("Press Ctrl+C to stop the server")
    print()
    
    server = None
    try:
        server = start_cors_server(serve_dir, args.port)
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n\nShutting down server...")
        if server:
            server.shutdown()
        print("Server stopped.")
        return 0
    except Exception as e:
        print(f"Error: {e}")
        return 1


if __name__ == "__main__":
    exit(main())
