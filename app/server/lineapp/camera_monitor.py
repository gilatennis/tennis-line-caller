"""Camera streams while nothing is running: a picture of every camera that answers.

The streams are wanted only while a browser keeps calling watch(): streaming heats the Pis and uses Wi-Fi, so
they stop by themselves soon after the last page is closed, unless a take is being recorded from them. A run needs the same ports, so it calls hold() first
and release() at its end.
"""

import logging
import threading
import time

from .camera_link import busy_ports, clock_ok
from .previews import encode_preview

log = logging.getLogger(__name__)

WATCH_S = 15.0  # streams stop this long after the last watch()
RESCAN_S = 5.0  # how often to look for new cameras and send 'play' again to silent ones
SILENT_S = 3.0  # no frame for this long: the camera is not there (any more)
PREVIEW_S = 0.1


def _discovery(rig_file):
    from linecaller.live.camera_discovery import CameraDiscovery

    return CameraDiscovery(str(rig_file), claim_clock=True)  # the app serves the time while it is open


def _controller():
    from linecaller.live.camera_controller import CameraController

    return CameraController()


def _receiver():
    from linecaller.live.stream_receiver import MultiStreamReceiver

    return MultiStreamReceiver()


class CameraMonitor:
    def __init__(self, rig_file, publish, *, make_discovery=_discovery, make_controller=_controller,
                 make_receiver=_receiver, busy=busy_ports, watch_s=WATCH_S, rescan_s=RESCAN_S, silent_s=SILENT_S):
        """publish(cam, jpeg) is called about 10 times a second per camera, on the monitor's thread."""
        self._rig_file, self._publish, self._busy = rig_file, publish, busy
        self._make = make_discovery, make_controller, make_receiver
        self._watch_s, self._rescan_s, self._silent_s = watch_s, rescan_s, silent_s
        self._cond = threading.Condition()
        self._wanted_until = 0.0
        self._holds = 0
        self._closed = False
        self._open = False  # the thread has, or is getting, ports and streams
        self._thread = None
        self._states: dict[int, str] = {}
        self._clock_off: dict[int, bool] = {}
        self._raw = None  # where to record the streams, while a take is being recorded
        self._writing = {}  # camera -> its receiver, while it writes to _raw (changed on the monitor's thread)
        self._stats = {}
        self._images: dict[int, tuple[float, object]] = {}  # camera -> (arrival, newest image)

    # --- any thread ---

    def watch(self) -> list[dict]:
        """Keep the streams going for watch_s; returns every camera's state."""
        with self._cond:
            if not self._closed:
                self._wanted_until = time.monotonic() + self._watch_s
                if self._thread is None:
                    self._thread = threading.Thread(target=self._loop, name="camera-monitor", daemon=True)
                    self._thread.start()
                self._cond.notify_all()
            return self.states()

    def states(self) -> list[dict]:
        with self._cond:
            return [{"id": c, "state": s, "clock_off": self._clock_off.get(c, False)}
                    for c, s in sorted(self._states.items())]

    @property
    def recording(self) -> bool:
        with self._cond:
            return self._raw is not None

    def record(self, raw) -> None:
        """Save every camera's stream in this folder, also of cameras found later, until finish_record().

        If the streams fail, recording ends (recording turns False): new receivers would overwrite the files."""
        with self._cond:
            self._raw, self._stats = raw, {}
            self._cond.notify_all()

    def finish_record(self) -> dict:
        """Close the files; returns {camera: RawStats}."""
        with self._cond:
            # pages don't watch() while recording: keep the streams on, so the next take can start at once
            self._wanted_until = max(self._wanted_until, time.monotonic() + self._watch_s)
            self._raw = None
            self._cond.notify_all()
            self._cond.wait_for(lambda: not self._writing)
            return self._stats

    def latest(self, cam: int):
        """The camera's newest picture, or None when it is not streaming now."""
        with self._cond:
            seen, img = self._images.get(cam, (0.0, None))
            return img if time.monotonic() - seen <= self._silent_s else None

    def hold(self) -> None:
        """Stop the streams for a run and wait until their ports are free. Pair with release()."""
        with self._cond:
            self._holds += 1
            self._cond.notify_all()
            self._cond.wait_for(lambda: not self._open)

    def release(self) -> None:
        with self._cond:
            self._holds -= 1
            self._cond.notify_all()

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._cond.notify_all()
            thread = self._thread
        if thread is not None:
            thread.join(10.0)

    # --- the monitor's thread ---

    def _wanted(self) -> bool:
        return not self._closed and self._holds == 0 and (
            self._raw is not None or time.monotonic() < self._wanted_until)

    def _loop(self) -> None:
        while True:
            with self._cond:
                self._cond.wait_for(lambda: self._closed or self._wanted())
                if self._closed:
                    return
                self._open = True
            try:
                self._stream()
            except Exception:
                log.exception("camera streams failed; trying again")
            finally:
                with self._cond:
                    self._open = False
                    self._images.clear()
                    self._states = {c: "starting" for c in self._states}
                    self._cond.notify_all()
            with self._cond:  # after a failure, not at once
                self._cond.wait_for(lambda: self._closed or not self._wanted(), timeout=1.0)

    def _stream(self) -> None:
        make_discovery, make_controller, make_receiver = self._make
        disc = make_discovery(self._rig_file)
        with self._cond:
            self._states = {c.id: self._states.get(c.id, "starting") for c in disc.all_cameras}
        ctl, playing = make_controller(), {}  # camera id -> (camera, its receiver)
        next_scan = next_preview = 0.0
        try:
            while self._wanted():
                now = time.monotonic()
                self._write(playing)
                if now >= next_scan:
                    self._scan(disc, ctl, make_receiver, playing)
                    next_scan = time.monotonic() + self._rescan_s
                for cam, (_, rx) in playing.items():
                    for f in rx.update_frames():
                        if f.data is not None:
                            with self._cond:
                                self._images[cam] = (time.monotonic(), f.data)
                                self._states[cam] = "streaming"
                if now >= next_preview:
                    next_preview = now + PREVIEW_S
                    for cam in playing:
                        img = self.latest(cam)
                        jpeg = encode_preview(img) if img is not None else None
                        if jpeg is not None:
                            self._publish(cam, jpeg)
                time.sleep(0.002)
        finally:
            def end_recording():
                with self._cond:
                    self._raw = None
                self._write({})

            def stop():
                # a port still busy without us: the recording program started meanwhile and has the stream now
                mine = [c for c, _ in playing.values() if not self._busy([c.stream_port])]
                if mine:
                    ctl.stop_streaming(mine)

            for what, step in [("recording", end_recording), *(("receiver", rx.stop_all) for _, rx in playing.values()),
                               ("stop", stop), ("close", ctl.close)]:
                try:
                    step()
                except Exception:
                    log.exception("closing the camera streams: %s failed", what)

    def _write(self, playing) -> None:
        """Start writing the streams that are not written yet, or close every file once recording has ended."""
        with self._cond:
            raw = self._raw
        if raw is not None:
            for cam, (c, rx) in playing.items():
                if cam not in self._writing:
                    name = f"camera_{cam}_{c.position}"
                    rx.receivers[cam].start_recording(raw / f"{name}.h264", raw / f"{name}.capture_ns.csv")
                    self._writing[cam] = rx
        elif self._writing:
            stats = {}
            for cam, rx in self._writing.items():
                try:
                    stats[cam] = rx.receivers[cam].stop_recording()
                except Exception:
                    log.exception("closing camera %s's recording failed", cam)
            with self._cond:
                self._stats = stats
                self._writing = {}
                self._cond.notify_all()

    def _scan(self, disc, ctl, make_receiver, playing) -> None:
        """Look for cameras: start the new ones, send 'play' again to the silent ones, and note who is missing."""
        disc.discover()
        available = {c.id: c for c in disc.available_cameras}
        for c in disc.all_cameras:
            ok = clock_ok(getattr(c, "health", None))
            if ok is not None:  # a lost reply says nothing about the clock
                self._clock_off[c.id] = not ok
        for c in disc.all_cameras:
            if not self._wanted():
                return
            if c.id in playing:
                if self.latest(c.id) is None:
                    self._set(c.id, "missing" if c.id not in available else "starting")
                    if c.id in available:
                        ctl.start_streaming([available[c.id]])
            elif c.id not in available:
                self._set(c.id, "missing")
            elif self._busy([c.stream_port]):
                self._set(c.id, "busy")
            else:
                rx = make_receiver()
                playing[c.id] = (c, rx)  # before starting: a failure part way is closed too
                rx.add_cameras([c])
                rx.start_all()
                ctl.start_streaming([c])

    def _set(self, cam: int, state: str) -> None:
        with self._cond:
            self._states[cam] = state
