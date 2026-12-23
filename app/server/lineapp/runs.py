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

from linecaller.calls.live_source import LIVE_FPS, LiveSession, LiveStats, live_frames
from linecaller.calls.replay_session import ReplaySession
from linecaller.calls.run_log import RunLog
from linecaller.core import match_settings, rig

from . import store, takes
from .broadcaster import Broadcaster
from .camera_link import CameraLink
from .config import Paths
from .previews import PreviewReader
from .routers.health import engine_version

log = logging.getLogger(__name__)

PROGRESS_INTERVAL_S = 0.25
MIN_LIVE_CAMERAS = 2  # a rally needs two cameras to see the ball (clean_rallies.rally_thresholds)


IDLE_INFO = {"take": None, "mode": None, "source": None, "n_frames": 0, "fps": None, "half": None}


class RunBusy(Exception):
    pass


def _ball_finder():
    """detect(images) -> [(cx, cy, conf)] per image: the offline model, fp16 GPU graph, warmed up."""
    from linecaller.speed.batch_detector import live_ball_finder

    return live_ball_finder().detect


def _safe_record(run_log):
    """run_log.frame that logs its first failure and then goes quiet: saving must never stop live calling."""
    failed = []

    def record(*args):
        if failed:
            return
        try:
            run_log.frame(*args)
        except Exception:
            failed.append(True)
            log.exception("run log failed; no more frames will be logged for this run")

    return record


def _close_log(run_log) -> None:
    if run_log is None:
        return
    try:
        run_log.close()
    except Exception:
        log.exception("could not close the run log")


def _log_rest(run_log, all_anns, anns, steps) -> None:
    """After Stop: give the log this step's announcements and those of the steps left (the live source has
    ended, so the next step is the finish), so calls.csv holds everything the engine produced for the run.
    These calls were never announced or stored. A failure is logged and ignored, like the run log's others."""
    try:
        all_anns.extend(anns)
        for _, more in steps:
            all_anns.extend(more)
        run_log.calls(all_anns)
    except Exception:
        log.exception("could not log the calls made after Stop")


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
    """True while a run is starting, running or stopping, or a take is being recorded (settings and calibration are locked)."""
    return rm.starting or rm.recording or rm.snapshot()["state"] in ("running", "stopping")


def _check_ready(link, wanted, half) -> None:
    """RuntimeError unless enough of the wanted cameras answered with a good clock."""
    silent = [c for c in wanted if c not in link.cameras]
    off = [c for c in link.cameras if link.clock_off.get(c)]
    ready = len(link.cameras) - len(off)
    if ready < MIN_LIVE_CAMERAS:
        why = [f"{label}: camera {', '.join(map(str, cams))}." for label, cams in
               (("Not answering", silent), ("Clock off", off)) if cams]
        raise RuntimeError(f"The {half} half has {ready} camera(s) ready, live calling needs {MIN_LIVE_CAMERAS}. " + " ".join(why))


class RunManager:
    def __init__(
        self,
        paths: Paths,
        session_factory,
        broadcaster: Broadcaster,
        speed: float | None = 1.0,
        *,
        gate: tuple[int, threading.Event] | None = None,
        cameras=None,
    ):
        """cameras: the CameraMonitor, which gives up the camera ports while a run is starting or running."""
        self._paths, self._sf, self._bc = paths, session_factory, broadcaster
        self._speed, self._gate, self._cameras = speed, gate, cameras
        self._lock = threading.Lock()
        self._start_lock = threading.Lock()
        self.starting = False  # a start holds the lock: the state is still idle, but settings must not change
        self._state = "idle"
        self._run_id: int | None = None
        self._error: str | None = None
        self._status: str | None = None  # the run row's status: running|done|stopped|error
        self._info = dict(IDLE_INFO)
        self._live: LiveStats | None = None  # live calling's counters while a live run is the current run
        self._live_t0 = 0.0
        self._link_factory = lambda cams: CameraLink(cams, paths.rig_file)
        self._detector_factory = _ball_finder
        self._detect = None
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
            "live": self._live_summary_locked(),
        }

    def _live_summary_locked(self) -> dict | None:
        st = self._live
        if st is None:
            return None
        searched, secs = st.frames - st.dropped, time.monotonic() - self._live_t0
        return {
            "frames": st.frames,
            "cameras": sorted(st.cams_seen),
            "searched_fps": round(searched / secs, 1) if secs > 0 else 0.0,
            "lag_s": None if st.lag_s is None else round(st.lag_s, 2),
            "clock_off": sorted(c for c, off in st.clock_off.items() if off),
        }

    def _publish_state_locked(self) -> None:
        self._bc.publish_threadsafe({"type": "run_state", **self._snapshot_locked()})

    def start(self, take: str, mode: str, source: str) -> int:
        with self._starting():
            take_dir = takes.resolve(self._paths, take)
            sess = ReplaySession(take_dir, takes.calib_dir(self._paths, take), mode=mode, source=source)
            preview = PreviewReader(take_dir, sess.fps)
            return self._launch(take, source, sess, preview, match_settings.load_mode(take_dir), {})

    def set_live_parts(self, link_factory=None, detector_factory=None) -> None:
        """Tests: replace the camera link (camera ids -> CameraLink) and the ball finder (() -> detect)."""
        self._link_factory = link_factory or self._link_factory
        self._detector_factory = detector_factory or self._detector_factory

    def start_live(self, mode: str, half: str, calib_day: str | None = None) -> int:
        """Live calling on one half's cameras, with that half's newest calibration (takes.live_calib_day)
        or the given day's (the fake live test streams an old take).

        Raises ValueError when fewer than 2 cameras are calibrated that day, RuntimeError when fewer than 2
        answer with a good clock, and whatever CameraLink.open raises (PortsBusy, RuntimeError)."""
        with self._starting():
            cams = [c.id for c in rig.load_rig(self._paths.rig_file).cameras if c.half == half]
            take = f"{calib_day or takes.live_calib_day(self._paths, cams)}/live"  # not a recorded take: names the day used
            calib = takes.calib_dir(self._paths, take)
            calibrated = [c for c in cams if (calib / f"cam{c}.json").exists()]
            if len(calibrated) < MIN_LIVE_CAMERAS:
                raise ValueError(f"The {half} half needs calibrating: {len(calibrated)} of {len(cams)} cameras done")
            if self._detect is None:
                self._detect = self._detector_factory()  # slow the first time: loads the model
            link = self._link_factory(calibrated)
            try:
                link.open()
                _check_ready(link, calibrated, half)
            except BaseException:  # failed part way: the time server or receivers may be running
                link.close()
                raise
            preview = link.previews(LIVE_FPS)
            try:
                stats = LiveStats(clock_off=link.clock_off)
                stop = threading.Event()
                run_log = RunLog(
                    {
                        "take": take,
                        "half": half,
                        "mode": mode,
                        "fps": LIVE_FPS,
                        "cameras": link.cameras,
                        "calib_dir": str(calib),
                    }
                )
                frames = live_frames(
                    link.batches(stop), link.cameras, self._detect, stats=stats, record=_safe_record(run_log)
                )
                sess = LiveSession(calib, link.cameras, frames, mode=mode)
            except BaseException:
                preview.close()
                raise
            return self._launch(
                take, "live", sess, preview, mode, {"half": half}, stats=stats, stop=stop,
                run_log=run_log,
            )

    @property
    def recording(self) -> bool:
        """A take is being recorded: the cameras are taken, and nothing else may start."""
        return getattr(self._cameras, "recording", False)

    def _check_idle(self) -> None:
        with self._lock:
            if self._state in ("running", "stopping"):
                raise RunBusy(f"a run is {self._state}")
        if self.recording:
            raise RunBusy("a take is being recorded")

    @contextmanager
    def _starting(self):
        if not self._start_lock.acquire(blocking=False):
            raise RunBusy("a run is starting")
        try:
            self._check_idle()
            if self._thread is not None:
                self._thread.join()  # the previous worker has set its final state; let it exit
            self.starting = True
            if self._cameras is not None:
                self._cameras.hold()
            try:
                yield
            except BaseException:  # no worker: nobody else would give the cameras back
                self._release_cameras()
                raise
        finally:
            self.starting = False
            self._start_lock.release()

    def _release_cameras(self) -> None:
        if self._cameras is not None:
            self._cameras.release()

    def _launch(self, take, source, sess, preview, take_mode, extra, stats=None, stop=None, run_log=None) -> int:
        """Create the run row and start the worker; closes preview if that fails. Under _starting()."""
        try:
            with self._sf() as s:
                run_id = store.create_run(s, take, sess.mode, take_mode, sess.fps, source, engine_version()).id
            stop = stop or threading.Event()
            if run_log is not None:
                try:
                    run_log.open(self._paths.live_runs / str(run_id))
                except Exception:  # saving is optional: the run goes on without a log
                    log.exception("run %s: could not open the run log; running without one", run_id)
                    _close_log(run_log)
                    run_log = None
            thread = threading.Thread(
                target=self._work, args=(sess, preview, run_id, stop, source, run_log), name=f"run-{run_id}", daemon=True
            )
            with self._lock:
                self._state, self._run_id, self._error, self._frame = "running", run_id, None, 0
                self._status = "running"
                self._info = {
                    **IDLE_INFO,
                    "take": take,
                    "mode": sess.mode,
                    "source": source,
                    "n_frames": sess.n_frames,
                    "fps": sess.fps,
                    **extra,
                }
                self._live, self._live_t0 = stats, time.monotonic()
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
            _close_log(run_log)
            preview.close()
            raise
        return run_id

    @contextmanager
    def idle(self):
        """Run the body with no run or recording active and none able to start (e.g. while a take is deleted).

        Raises RunBusy if a run is running or stopping; a start() during the body raises RunBusy."""
        with self._start_lock:
            self._check_idle()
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
        self, sess: ReplaySession, preview: PreviewReader, run_id: int, stop: threading.Event, source: str, run_log=None
    ) -> None:
        status, err = "error", "worker exited unexpectedly"
        try:
            status = self._steps(sess, preview, run_id, stop, paced=source == "cache", run_log=run_log)
            err = None
        except Exception as e:
            log.exception("run %s failed", run_id)
            status, err = "error", str(e) or type(e).__name__
        finally:
            _close_log(run_log)
            try:
                preview.close()  # a live run closes its cameras here; the run must end even if that fails
            except Exception:
                log.exception("run %s: could not close its pictures or cameras", run_id)
            self._release_cameras()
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
        self, sess: ReplaySession, preview: PreviewReader, run_id: int, stop: threading.Event, paced: bool, run_log=None
    ) -> str:
        """Paced to `speed` for cached detections only: source=detect runs as fast as the GPU allows."""
        fps, n_frames = sess.fps, sess.n_frames
        speed = self._speed if paced else None
        t0, last_progress = time.monotonic(), None
        all_anns = []
        steps = iter(sess.steps())
        with self._sf() as s:
            for f, anns in steps:
                if speed is not None:
                    delay = t0 + f / (fps * speed) - time.monotonic()
                    if delay > 0 and stop.wait(delay):
                        if run_log is not None:
                            _log_rest(run_log, all_anns, anns, steps)
                        return "stopped"
                if stop.is_set():
                    # live runs only (replays have no run log: draining one would run the rest of the take)
                    if run_log is not None:
                        _log_rest(run_log, all_anns, anns, steps)
                    return "stopped"
                if run_log is not None and anns:
                    all_anns.extend(anns)
                    run_log.calls(all_anns)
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
                    with self._lock:
                        live = self._live_summary_locked()
                    msg = {"type": "progress", "frame": f, "n_frames": n_frames}
                    self._bc.publish_threadsafe(msg if live is None else {**msg, "live": live})
                if self._gate is not None and f == self._gate[0]:
                    self._gate[1].wait()
        return "done"
