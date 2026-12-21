"""RunManager: plays one take through the replay engine on a worker thread.

start() runs in the caller's thread and does everything that can fail on bad input (take
lookup, ReplaySession, run row) before the thread exists. The worker stores each call, then
publishes it, and on every exit path closes the run row, sets the final state and publishes
run_state. State is guarded by self._lock; self._start_lock serialises start() calls without
holding the state lock while the session loads.
"""

import logging
import math
import threading
import time
from contextlib import contextmanager

from linecaller.calls.replay_session import ReplaySession
from linecaller.core import match_settings

from . import store, takes
from .broadcaster import Broadcaster
from .config import Paths
from .previews import PreviewReader
from .routers.health import engine_version

log = logging.getLogger(__name__)

PROGRESS_INTERVAL_S = 0.25


class RunBusy(Exception):
    pass


def _finite(v: float | None) -> float | None:
    """NaN/inf are not valid JSON: send null."""
    return v if v is not None and math.isfinite(v) else None


def call_message(row) -> dict:
    """The `call` WebSocket message for a stored db.Call row."""
    return {
        "type": "call",
        "run_id": row.run_id,
        "event": row.event,
        "rally": row.rally,
        "t_s": row.t_s,
        "half": row.half,
        "call": row.call,
        "signed_distance": _finite(row.signed_distance),
        "x": _finite(row.x),
        "z": _finite(row.z),
        "cams": [int(c) for c in row.cams.split()],
        "flags": row.flags.split(),
        "rejected": row.rejected,
        "delay_s": row.delay_s,
    }


def run_active(rm: "RunManager") -> bool:
    """True while a run is running or stopping (settings and calibration are locked)."""
    return rm.snapshot()["state"] in ("running", "stopping")


class RunManager:
    def __init__(
        self,
        paths: Paths,
        session_factory,
        broadcaster: Broadcaster,
        speed: float | None = 1.0,
        *,
        gate: tuple[int, threading.Event] | None = None,
    ):
        self._paths, self._sf, self._bc = paths, session_factory, broadcaster
        self._speed, self._gate = speed, gate
        self._lock = threading.Lock()
        self._start_lock = threading.Lock()
        self._state = "idle"
        self._run_id: int | None = None
        self._error: str | None = None
        self._status: str | None = None  # the run row's status: running|done|stopped|error
        self._info = {"take": None, "mode": None, "source": None, "n_frames": 0, "fps": None}
        self._frame = 0
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def bind_loop(self, loop) -> None:
        self._bc.bind_loop(loop)

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    @property
    def current_run_id(self) -> int | None:
        """The run the state describes: the active run, or the last one once idle/error."""
        with self._lock:
            return self._run_id

    @property
    def error(self) -> str | None:
        with self._lock:
            return self._error

    def snapshot(self) -> dict:
        with self._lock:
            return self._snapshot_locked()

    def _snapshot_locked(self) -> dict:
        return {
            "state": self._state,
            "run_id": self._run_id,
            **self._info,
            "frame": self._frame,
            "status": self._status,
            "error": self._error,
        }

    def _publish_state_locked(self) -> None:
        self._bc.publish_threadsafe({"type": "run_state", **self._snapshot_locked()})

    def start(self, take: str, mode: str, source: str) -> int:
        if not self._start_lock.acquire(blocking=False):
            raise RunBusy("a run is starting")
        try:
            with self._lock:
                if self._state not in ("idle", "error"):
                    raise RunBusy(f"a run is {self._state}")
            if self._thread is not None:
                self._thread.join()  # the previous worker has set its final state; let it exit
            take_dir = takes.resolve(self._paths, take)
            sess = ReplaySession(take_dir, takes.calib_dir(self._paths, take), mode=mode, source=source)
            take_mode = match_settings.load_mode(take_dir)
            preview = PreviewReader(take_dir, sess.fps)
            try:
                with self._sf() as s:
                    run_id = store.create_run(s, take, sess.mode, take_mode, sess.fps, source, engine_version()).id
                stop = threading.Event()
                thread = threading.Thread(
                    target=self._work, args=(sess, preview, run_id, stop, source), name=f"run-{run_id}", daemon=True
                )
                with self._lock:
                    self._state, self._run_id, self._error, self._frame = "running", run_id, None, 0
                    self._status = "running"
                    self._info = {
                        "take": take,
                        "mode": sess.mode,
                        "source": source,
                        "n_frames": sess.n_frames,
                        "fps": sess.fps,
                    }
                    self._stop, self._thread = stop, thread
                    self._publish_state_locked()
                try:
                    thread.start()
                except Exception as e:  # e.g. no threads left: close the row, report the error
                    with self._lock:
                        if self._thread is thread:
                            self._thread = None  # never started: a later start()/stop() must not join it
                    try:
                        with self._sf() as s:
                            store.finish_run(s, run_id, "error", str(e))
                    except Exception:  # as in the worker's finally: the state below must still be set
                        log.exception("run %s: could not record the start failure", run_id)
                    with self._lock:
                        self._state, self._status, self._error = "error", "error", str(e)
                        self._publish_state_locked()
                    raise
            except BaseException:
                preview.close()
                raise
            return run_id
        finally:
            self._start_lock.release()

    @contextmanager
    def idle(self):
        """Run the body with no replay running and none able to start (e.g. while a take is deleted).

        Raises RunBusy if a run is running or stopping; a start() during the body raises RunBusy."""
        with self._start_lock:
            with self._lock:
                if self._state in ("running", "stopping"):
                    raise RunBusy(f"a run is {self._state}")
            yield

    def stop(self, timeout: float = 5.0) -> None:
        """Ask the worker to stop and wait for it. Blocks: async routes use run_in_threadpool."""
        with self._lock:
            thread = self._thread
            if self._state == "running":
                self._state = "stopping"
                self._publish_state_locked()
            self._stop.set()
        if self._gate is not None:
            self._gate[1].set()  # tests: a worker held at the gate must see the stop
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)

    def wait(self, timeout: float | None = None) -> None:
        """Wait for the current worker to finish (tests, shutdown)."""
        thread = self._thread
        if thread is not None:
            thread.join(timeout)

    def _work(
        self, sess: ReplaySession, preview: PreviewReader, run_id: int, stop: threading.Event, source: str
    ) -> None:
        status, err = "error", "worker exited unexpectedly"
        try:
            status = self._steps(sess, preview, run_id, stop, paced=source == "cache")
            err = None
        except Exception as e:
            log.exception("run %s failed", run_id)
            status, err = "error", str(e) or type(e).__name__
        finally:
            preview.close()
            try:
                with self._sf() as s:
                    store.finish_run(s, run_id, status, err)
            except Exception as e:
                log.exception("could not close run %s", run_id)
                if status != "error":
                    status, err = "error", str(e) or type(e).__name__
            with self._lock:
                self._state = "error" if status == "error" else "idle"
                self._status, self._error = status, err
                self._publish_state_locked()

    def _steps(
        self, sess: ReplaySession, preview: PreviewReader, run_id: int, stop: threading.Event, paced: bool
    ) -> str:
        """Paced to `speed` for cached detections only: source=detect runs as fast as the GPU allows."""
        fps, n_frames = sess.fps, sess.n_frames
        speed = self._speed if paced else None
        t0, last_progress = time.monotonic(), None
        with self._sf() as s:
            for f, anns in sess.steps():
                if speed is not None:
                    delay = t0 + f / (fps * speed) - time.monotonic()
                    if delay > 0 and stop.wait(delay):
                        return "stopped"
                if stop.is_set():
                    return "stopped"
                for a in anns:
                    row = store.add_call(s, run_id, a.call, a.delay_s, a.emit_frame, fps)
                    self._bc.publish_threadsafe(call_message(row))
                    log.debug("emit call run=%s event=%s unix=%.3f", run_id, row.event, time.time())
                for cam, jpeg in preview.frame(f).items():
                    self._bc.publish_preview_threadsafe(cam, jpeg)
                with self._lock:
                    self._frame = f
                now = time.monotonic()
                if last_progress is None or now - last_progress >= PROGRESS_INTERVAL_S:
                    last_progress = now
                    self._bc.publish_threadsafe({"type": "progress", "frame": f, "n_frames": n_frames})
                if self._gate is not None and f == self._gate[0]:
                    self._gate[1].wait()
        return "done"
