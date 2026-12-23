"""After a recording: run align_take in the background, one at a time per take.

`<take>/align.log` is locked from the start of the recording until the alignment ends: the child process inherits
the lock with its output file, so it holds even when the program that started it has quit.
"""

import fcntl
import subprocess
import sys
from pathlib import Path


def lock_take(take_dir) -> "object | None":
    """The take's log, locked and open for writing; None while something is recording or preparing the take."""
    log = open(Path(take_dir) / "align.log", "a")
    try:
        fcntl.flock(log, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log.close()
        return None
    return log


def video_state(take_dir) -> str:
    """'ready'; 'preparing' (being recorded or aligned); or 'unfinished' (raw files whose alignment never ended)."""
    take_dir = Path(take_dir)
    if (take_dir / "align.log").exists():
        with open(take_dir / "align.log") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return "preparing"
    raw = any((take_dir / "raw").glob("camera_*.h264"))
    return "unfinished" if raw and not (take_dir / "recording_summary.json").exists() else "ready"


def prepare(take_dir, log, fps: float = 60.0) -> subprocess.Popen:
    """Start align_take at low priority; `log` comes from lock_take and is closed here."""
    with log:
        # Own session: a Ctrl-C in this terminal must not kill the alignment.
        return subprocess.Popen(
            ["nice", "-n", "15", sys.executable, "-m", "linecaller.tools.align_take", str(take_dir), "--fps", str(fps)],
            stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
        )
