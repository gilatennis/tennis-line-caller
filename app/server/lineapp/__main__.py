import argparse
import logging
from pathlib import Path

import uvicorn

from .config import Paths
from .main import create_app


def _start_time_server():
    """Serve time to the Pis for as long as the app is open. A live run also serves it, but only during the
    run: between runs the Pi clocks drifted apart by several ms and took minutes to be corrected."""
    from linecaller.live.ntp_server import SntpServer

    ntp = SntpServer()
    try:
        ntp.start()
    except OSError as e:
        logging.getLogger("lineapp").warning("no time server between runs, the camera clocks may drift: %s", e)
        return None
    return ntp


def main():
    ap = argparse.ArgumentParser(prog="lineapp")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8100)
    ap.add_argument("--db", type=Path, default=None)
    ap.add_argument("--speed", type=float, default=1.0, help="replay speed multiplier; 0 = unpaced")
    ap.add_argument("--debug", action="store_true", help="debug-level lineapp logging (call emit times)")
    a = ap.parse_args()
    if a.debug:
        logging.basicConfig(format="%(levelname)s:%(name)s:%(message)s")
        logging.getLogger("lineapp").setLevel(logging.DEBUG)
    app = create_app(Paths.default(db=a.db), speed=None if a.speed == 0 else a.speed)
    ntp = _start_time_server()
    try:
        uvicorn.run(app, host=a.host, port=a.port)
    finally:
        if ntp is not None:
            ntp.stop()


if __name__ == "__main__":
    main()
