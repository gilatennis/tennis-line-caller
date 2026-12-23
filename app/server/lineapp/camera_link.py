"""The live camera link for live calling: time server, discovery, 'play', RTP receivers and grid sync.

Only one program can receive the camera streams. main.py binds the same RTP ports, so open()
refuses while any of the half's stream ports is taken.
"""

import errno
import logging
import socket
import threading
import time

from .previews import encode_preview, preview_every

log = logging.getLogger(__name__)

STREAM_FPS = 60.0  # cameras_cpp rate; the grid slot length
MAX_CLOCK_SKEW_S = 2.0  # a frame's capture time this far from ours means the Pi's clock is off
MAX_CLOCK_OFFSET_US = 5000.0  # chrony's own offset on the Pi; the grid matches frames within 8.3 ms
CLOCK_WAIT_S = 20.0  # how long a start waits for the Pi clocks to settle
WATCH_S = 5.0  # how often a run asks the Pis for their clocks and looks for silent cameras
SILENT_S = 5.0  # no frame for this long: send 'play' again (a restarted camera program waits for it)


class PortsBusy(RuntimeError):
    pass


def busy_ports(ports) -> list[int]:
    """The UDP ports another program has bound (a bind without SO_REUSEADDR fails on them)."""
    busy = []
    for port in ports:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.bind(("0.0.0.0", port))
        except OSError as e:
            if e.errno != errno.EADDRINUSE:
                raise
            busy.append(port)
        finally:
            s.close()
    return busy


def _default_sync(receiver):
    from linecaller.live.synchronizer import make_sync_strategy

    return make_sync_strategy("grid", receiver, fps=STREAM_FPS, live=True)


def clock_ok(health) -> bool | None:
    """Whether the Pi's clock is good enough to match frames, from its status reply; None without a reply."""
    status = getattr(health, "status", None)
    if status is None:
        return None
    return bool(status.get("clock_synced")) and abs(status.get("clock_offset_us") or 0.0) <= MAX_CLOCK_OFFSET_US


class ClockGuard:
    """Wraps the grid synchronizer: frames of a camera in `unsynced` (its Pi reports a bad clock), and
    frames whose capture time is more than max_skew_s from this machine's clock, never reach it.
    `off[cam]` says whether the camera's last frame was left out; `last_seen[cam]` when it arrived.

    The grid starts at the oldest frame and fills slots up to this machine's clock, so one Pi with
    a months-old clock would make it build billions of empty slots; a Pi ahead would never be used."""

    def __init__(self, sync, off: dict, max_skew_s: float = MAX_CLOCK_SKEW_S, clock_ns=time.time_ns, unsynced=()):
        self._sync, self.off, self._clock = sync, off, clock_ns
        self.unsynced = unsynced
        self.last_seen = {}
        self._max_ns = int(max_skew_s * 1e9)

    def on_frame(self, frame) -> None:
        self.last_seen[frame.camera_id] = time.monotonic()
        bad = frame.camera_id in self.unsynced or (
            frame.capture_ns is not None and abs(self._clock() - frame.capture_ns) > self._max_ns
        )
        self.off[frame.camera_id] = bad
        if not bad:
            self._sync.on_frame(frame)

    def __getattr__(self, name):
        return getattr(self._sync, name)


class LivePreviews:
    """PreviewReader's face for live frames: frame(f) gives about 10 JPEGs a second per camera.

    The run closes its preview source when it ends, so close() closes the camera link too."""

    def __init__(self, receiver, cameras, fps, on_close=None):
        self._rx, self._cams, self.every = receiver, cameras, preview_every(fps)
        self._on_close = on_close

    def frame(self, f) -> dict[int, bytes]:
        if f % self.every:
            return {}
        out = {}
        for cam, fr in self._rx.get_all_frame_objs().items():
            if cam in self._cams and fr is not None and fr.data is not None:
                jpeg = encode_preview(fr.data)
                if jpeg is not None:
                    out[cam] = jpeg
        return out

    def close(self) -> None:
        if self._on_close is not None:
            self._on_close()


class CameraLink:
    def __init__(self, camera_ids, rig_file=None, *, discovery=None, controller=None, receiver=None,
                 sync_factory=_default_sync, ntp=None, clock_wait_s=CLOCK_WAIT_S, poll_s=1.0, watch_s=WATCH_S,
                 silent_s=SILENT_S):
        self.camera_ids = sorted(int(c) for c in camera_ids)
        self._rig_file = rig_file
        self._disc, self._ctl, self._rx, self._ntp = discovery, controller, receiver, ntp
        self._sync_factory = sync_factory
        self._sync = None
        self._cams = []
        self._drain_stop = threading.Event()
        self._drain = None
        self._closed = False
        self._clock_wait_s, self._poll_s, self._watch_s, self._silent_s = clock_wait_s, poll_s, watch_s, silent_s
        self._unsynced = set()  # cameras whose Pi reports a bad clock
        self._watch_stop = threading.Event()
        self._send_lock = threading.Lock()  # no 'play' from the watch after close() has sent 'stop'
        # camera -> its Pi clock is off (frames kept out of the grid); keys fixed here, so another
        # thread can read it while the drain thread updates it
        self.clock_off = {c: False for c in self.camera_ids}

    @property
    def cameras(self) -> list[int]:
        return [c.id for c in self._cams]

    def open(self) -> None:
        """Start the time server and stream the half's available cameras. Raises PortsBusy or RuntimeError."""
        if self._disc is None:
            from linecaller.live.camera_discovery import CameraDiscovery

            self._disc = CameraDiscovery(str(self._rig_file), claim_clock=True)
        mine = [c for c in self._disc.all_cameras if c.id in self.camera_ids]
        busy = busy_ports([c.stream_port for c in mine])
        if busy:
            raise PortsBusy(f"Camera ports {busy} are in use. Quit main.py first.")
        if self._ntp is None:
            from linecaller.live.ntp_server import SntpServer

            self._ntp = SntpServer()
        try:
            self._ntp.start()
        except OSError:
            self._ntp = None  # as in main.py: not fatal, only clock sync is degraded
        self._discover_until_clocks_settle()
        if not self._cams:
            self._stop_ntp()
            raise RuntimeError("No camera of this half answered. Check the Pis are on.")
        if self._ctl is None:
            from linecaller.live.camera_controller import CameraController

            self._ctl = CameraController()
        if self._rx is None:
            from linecaller.live.stream_receiver import MultiStreamReceiver

            self._rx = MultiStreamReceiver()
        self._ctl.start_streaming(self._cams)
        self._rx.add_cameras(self._cams)
        self._rx.start_all()
        self._sync = ClockGuard(self._sync_factory(self._rx), self.clock_off, unsynced=self._unsynced)
        self._drain = threading.Thread(target=self._drain_loop, name="camera-drain", daemon=True)
        self._drain.start()
        threading.Thread(
            target=self._watch_loop, args=(time.monotonic(),), name="camera-watch", daemon=True
        ).start()

    def _discover_until_clocks_settle(self) -> None:
        """Find the half's cameras; wait a while for the clocks, which start to follow this machine only now.
        A camera whose clock stays off is streamed but left out of the grid until it settles."""
        deadline = time.monotonic() + self._clock_wait_s
        while True:
            self._disc.discover()
            self._cams = [c for c in self._disc.available_cameras if c.id in self.camera_ids]
            for c in self._cams:
                self._set_clock(c.id, clock_ok(c.health) is True)
            if not self._unsynced.intersection(self.cameras) or time.monotonic() >= deadline:
                return
            time.sleep(self._poll_s)

    def _set_clock(self, cam: int, ok: bool) -> None:
        if ok and cam in self._unsynced:
            self._unsynced.discard(cam)
            self.clock_off[cam] = False
        elif not ok:
            self._unsynced.add(cam)
            self.clock_off[cam] = True

    def _watch_loop(self, started: float) -> None:
        """While streaming: follow the Pi clocks, and play a camera again that went silent."""
        ids, cams = self.cameras, {c.id: c for c in self._cams}
        while not self._watch_stop.wait(self._watch_s):
            try:
                self._disc.discover()
                for c in self._disc.all_cameras:
                    if c.id in ids:
                        ok = clock_ok(c.health)
                        if ok is not None:  # a lost reply says nothing about the clock
                            self._set_clock(c.id, ok)
                now = time.monotonic()
                silent = [cams[i] for i in ids if now - self._sync.last_seen.get(i, started) > self._silent_s]
                with self._send_lock:
                    if silent and not self._watch_stop.is_set():
                        log.warning("no frames from cameras %s: sending play again", [c.id for c in silent])
                        self._ctl.start_streaming(silent)
            except Exception:
                log.exception("camera watch failed; trying again")

    def _drain_loop(self) -> None:
        # as StreamPipeline._consume_loop: keep the receivers' small queues empty
        while not self._drain_stop.wait(0.001):
            self._rx.update_frames(self._sync)

    def batches(self, stop: threading.Event):
        """Lists of finalized grid groups {cam: Frame | None}, until stop is set."""
        while not stop.is_set():
            groups = self._sync.get_synchronized_frames()
            if groups:
                yield groups
            else:
                stop.wait(0.003)

    def previews(self, fps: float = 30.0) -> LivePreviews:
        return LivePreviews(self._rx, set(self.cameras), fps, on_close=self.close)

    def _stop_ntp(self) -> None:
        if self._ntp is not None:
            self._ntp.stop()
            self._ntp = None

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._watch_stop.set()
        self._drain_stop.set()
        if self._drain is not None:
            self._drain.join(2.0)
        with self._send_lock:
            if self._ctl is not None:
                if self._cams:
                    self._step(self._ctl.stop_streaming, self._cams)
                self._step(self._ctl.close)
        if self._rx is not None:
            self._step(self._rx.stop_all)
        self._step(self._stop_ntp)

    @staticmethod
    def _step(fn, *args) -> None:
        """One step of close(): a failure is logged and the later steps still run."""
        try:
            fn(*args)
        except Exception:
            log.exception("closing the cameras: %s failed", getattr(fn, "__name__", fn))
