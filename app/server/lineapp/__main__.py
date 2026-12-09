import argparse
from pathlib import Path

import uvicorn

from .config import Paths
from .main import create_app


def main():
    ap = argparse.ArgumentParser(prog="lineapp")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8100)
    ap.add_argument("--db", type=Path, default=None)
    ap.add_argument("--speed", type=float, default=1.0, help="replay speed multiplier; 0 = unpaced")
    a = ap.parse_args()
    app = create_app(Paths.default(db=a.db), speed=None if a.speed == 0 else a.speed)
    uvicorn.run(app, host=a.host, port=a.port)


if __name__ == "__main__":
    main()
