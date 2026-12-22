"""The live camera link for live calling: time server, discovery, 'play', RTP receivers and grid sync.

Only one program can receive the camera streams. main.py binds the same RTP ports, so open()
refuses while any of the half's stream ports is taken.
"""

import errno
import socket
import threading
import time

from .previews import encode_preview, preview_every

STREAM_FPS = 60.0  # cameras_cpp rate; the grid slot length
MAX_CLOCK_SKEW_S = 2.0  # a frame's capture time this far from ours means the Pi's clock is off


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


class ClockGuard:
    """Wraps the grid synchronizer: frames whose capture time is more than max_skew_s from this
    machine's clock never reach it, and `off[cam]` says whether the camera's last frame was one.

    The grid starts at the oldest frame and fills slots up to this machine's clock, so one Pi with
    a months-old clock would make it build billions of empty slots; a Pi ahead would never be used."""

    def __init__(self, sync, off: dict, max_skew_s: float = MAX_CLOCK_SKEW_S, clock_ns=time.time_ns):
        self._sync, self.off, self._clock = sync, off, clock_ns
        self._max_ns = int(max_skew_s * 1e9)

    def on_frame(self, frame) -> None:
        bad = frame.capture_ns is not None and abs(self._clock() - frame.capture_ns) > self._max_ns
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
                 sync_factory=_default_sync, ntp=None):
        self.camera_ids = sorted(int(c) for c in camera_ids)
        self._rig_file = rig_file
        self._disc, self._ctl, self._rx, self._ntp = discovery, controller, receiver, ntp
        self._sync_factory = sync_factory
        self._sync = None
        self._cams = []
        self._drain_stop = threading.Event()
        self._drain = None
        self._closed = False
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
        self._disc.discover()
        self._cams = [c for c in self._disc.available_cameras if c.id in self.camera_ids]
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
        self._sync = ClockGuard(self._sync_factory(self._rx), self.clock_off)
        self._drain = threading.Thread(target=self._drain_loop, name="camera-drain", daemon=True)
        self._drain.start()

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
        self._drain_stop.set()
        if self._drain is not None:
            self._drain.join(2.0)
        if self._ctl is not None:
            if self._cams:
                self._ctl.stop_streaming(self._cams)
            self._ctl.close()
        if self._rx is not None:
            self._rx.stop_all()
        self._stop_ntp()
