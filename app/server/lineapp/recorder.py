"""Records a take from the camera streams the CameraMonitor already has open.

The raw streams are saved as they arrive (linecaller.live.raw_recorder); after Stop, align_take makes the take's
videos in the background. Nothing else can use the cameras or calibrate while recording (RunManager checks it).
"""

import logging
import shutil
import threading
import time
from datetime import datetime

from linecaller.core import court, match_settings
from linecaller.live.prepare import lock_take, prepare

from .config import Paths

log = logging.getLogger(__name__)

RAW_BYTES_S = 3.8e6  # all six cameras; the aligned videos take about as much again
KEEP_FREE = 2e9  # never fill the disk further than this
MIN_START_MIN = 1.0


def free_bytes(folder) -> int:
    """Free space on the disk this folder is on, or will be on once it exists."""
    while not folder.exists():
        folder = folder.parent
    return shutil.disk_usage(folder).free


class NotRecording(Exception):
    pass


class Recorder:
    def __init__(self, paths: Paths, monitor, runs, publish, *, prepare=prepare, free=None, tick_s=1.0):
        """publish(message) goes to every open page. free() -> free bytes on the recordings' disk."""
        self._paths, self._monitor, self._runs, self._publish = paths, monitor, runs, publish
        self._prepare, self._tick_s = prepare, tick_s
        self._free = free or (lambda: free_bytes(paths.recordings))
        self._lock = threading.RLock()
        self._dir = self._log = self._done = None
        self._take = self._mode = self._error = self._saved = None
        self._t0 = 0.0

    def snapshot(self) -> dict:
        with self._lock:
            on = self._dir is not None
            return {
                "recording": on,
                "take": self._take if on else None,
                "mode": self._mode if on else None,
                "elapsed_s": round(time.monotonic() - self._t0, 1) if on else 0.0,
                "cameras": self._monitor.states() if on else [],
                "minutes_left": round(self._minutes_left(), 1),
                "saved": self._saved,
                "error": self._error,
            }

    def _minutes_left(self) -> float:
        """Until the disk is too full, leaving room for this take's aligned videos."""
        raw = sum(f.stat().st_size for f in (self._dir / "raw").iterdir()) if self._dir else 0
        return max(0.0, (self._free() - raw - KEEP_FREE) / (2 * RAW_BYTES_S) / 60)

    def start(self, mode: str) -> dict:
        """RunBusy during a run or another recording; ValueError on a bad mode; RuntimeError without a camera or disk."""
        if mode not in court.MODES:
            raise ValueError(f"bad mode {mode!r}, expected one of {list(court.MODES)}")
        with self._runs.idle(), self._lock:
            if not any(c["state"] == "streaming" for c in self._monitor.states()):
                raise RuntimeError("No camera is streaming.")
            if self._minutes_left() < MIN_START_MIN:
                raise RuntimeError("The disk is too full to record.")
            take = datetime.now().strftime("%Y-%m-%d/%H-%M-%S")
            d = self._paths.recordings / take
            (d / "raw").mkdir(parents=True)
            match_settings.save_mode(d, mode)
            self._log = lock_take(d)
            self._dir, self._take, self._mode, self._error, self._saved = d, take, mode, None, None
            self._t0, self._done = time.monotonic(), threading.Event()
            self._monitor.record(d / "raw")
            threading.Thread(target=self._watch, args=(self._done,), name="recorder", daemon=True).start()
            snap = self.snapshot()
            self._publish({"type": "recording", **snap})
            return snap

    def stop(self, error: str | None = None) -> dict:
        """Close the files and start preparing the videos; NotRecording when nothing is being recorded."""
        with self._lock:
            if self._dir is None:
                raise NotRecording("nothing is being recorded")
            self._done.set()
            d = self._dir
            try:
                stats = self._monitor.finish_record()
                log.info("recorded %s: %s", self._take, {c: s.frames for c, s in stats.items()})
                if any((d / "raw").glob("*.h264")):
                    self._saved = self._take
                    self._prepare(d, self._log)
                else:
                    self._log.close()
                    shutil.rmtree(d)  # made by start(); it holds no video
                    error = error or "Nothing was recorded: no pictures arrived."
            except Exception as e:
                log.exception("could not finish %s", self._take)
                error = error or f"The take could not be finished: {e}"
            finally:
                self._log.close()
                self._dir = None
                self._error = error
            snap = self.snapshot()
            self._publish({"type": "recording", **snap})
            return snap

    def close(self) -> None:
        try:
            self.stop()
        except NotRecording:
            pass

    def _watch(self, done: threading.Event) -> None:
        while not done.wait(self._tick_s):
            with self._lock:
                if done.is_set():
                    return
                try:
                    if not self._monitor.recording:
                        self.stop("The camera streams failed, so recording stopped. The take up to then is saved.")
                    elif self._minutes_left() <= 0:
                        self.stop("The disk is almost full, so recording stopped. The take is saved.")
                    else:
                        self._publish({"type": "recording", **self.snapshot()})
                except Exception:
                    log.exception("recording check failed; trying again")
