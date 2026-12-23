import socket
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from lineapp.camera_link import CameraLink, ClockGuard, PortsBusy, busy_ports


def health(synced=True, offset_us=0.0):
    return SimpleNamespace(status={"clock_synced": synced, "clock_offset_us": offset_us})


def cam(i, port, available=True):
    return SimpleNamespace(id=i, position=f"P{i}", ip=f"10.0.0.{i}", hostname=f"pi{i}", stream_port=port,
                           control_port=6000, available=available, health=health())


class FakeDiscovery:
    def __init__(self, cams):
        self.all_cameras = cams
        self.available_cameras = []

    def discover(self):
        self.available_cameras = [c for c in self.all_cameras if c.available]
        return self.available_cameras


class FakeController:
    def __init__(self):
        self.sent = []

    def start_streaming(self, cams):
        self.sent.append(("play", [c.id for c in cams]))

    def stop_streaming(self, cams):
        self.sent.append(("stop", [c.id for c in cams]))

    def close(self):
        self.sent.append(("close", []))


class FakeReceiver:
    def __init__(self):
        self.cams, self.started, self.stopped = [], False, False

    def add_cameras(self, cams):
        self.cams = [c.id for c in cams]

    def start_all(self):
        self.started = True

    def stop_all(self):
        self.stopped = True

    def update_frames(self, sync=None):
        return []

    def get_all_frame_objs(self):
        return {c: SimpleNamespace(data=np.zeros((720, 1280, 3), np.uint8)) for c in self.cams}


class FakeSync:
    def __init__(self, batches):
        self.batches = list(batches)

    def on_frame(self, frame):
        pass

    def get_synchronized_frames(self):
        return self.batches.pop(0) if self.batches else []


class FakeNtp:
    started = stopped = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True


def free_port():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("0.0.0.0", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def make_link(cams, batches=(), ids=(0, 1, 2), **kw):
    parts = SimpleNamespace(disc=FakeDiscovery(cams), ctl=FakeController(), rx=FakeReceiver(), ntp=FakeNtp())
    link = CameraLink(
        list(ids),
        discovery=parts.disc,
        controller=parts.ctl,
        receiver=parts.rx,
        sync_factory=lambda rx: FakeSync(batches),
        ntp=parts.ntp,
        **kw,
    )
    return link, parts


def test_open_plays_only_the_halfs_available_cameras_and_close_stops_them():
    cams = [cam(0, free_port()), cam(1, free_port(), available=False), cam(2, free_port()), cam(4, free_port())]
    link, p = make_link(cams)
    link.open()
    assert p.ntp.started and p.rx.started
    assert p.rx.cams == [0, 2]
    assert link.cameras == [0, 2]
    link.close()
    assert p.ctl.sent == [("play", [0, 2]), ("stop", [0, 2]), ("close", [])]
    assert p.rx.stopped and p.ntp.stopped


def test_open_refuses_when_a_stream_port_is_taken():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("0.0.0.0", 0))
    taken = s.getsockname()[1]
    try:
        link, p = make_link([cam(0, taken), cam(1, free_port())])
        with pytest.raises(PortsBusy, match="Quit main.py"):
            link.open()
        assert p.ctl.sent == [] and not p.rx.started
    finally:
        s.close()


def test_open_refuses_when_no_camera_of_the_half_answers():
    link, p = make_link([cam(0, free_port(), available=False), cam(4, free_port())])
    with pytest.raises(RuntimeError, match="No camera of this half"):
        link.open()
    assert p.ctl.sent == [] and p.ntp.stopped


def test_busy_ports_lists_only_taken_ports():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("0.0.0.0", 0))
    taken = s.getsockname()[1]
    try:
        assert busy_ports([taken, free_port()]) == [taken]
    finally:
        s.close()


def test_batches_yield_finalized_groups_until_stopped():
    stop = threading.Event()
    link, _ = make_link([cam(0, free_port())], batches=[[], [{0: "g1"}], [{0: "g2"}, {0: "g3"}]])
    link.open()
    got = []
    for b in link.batches(stop):
        got.append(b)
        if len(got) == 2:
            stop.set()
    link.close()
    assert got == [[{0: "g1"}], [{0: "g2"}, {0: "g3"}]]


def test_previews_are_small_jpegs_about_ten_a_second():
    link, _ = make_link([cam(0, free_port()), cam(1, free_port())])
    link.open()
    prev = link.previews()
    shown = [f for f in range(9) if prev.frame(f)]
    jpeg = prev.frame(0)[0]
    link.close()
    assert shown == [0, 3, 6]  # 30 fps engine frames -> every 3rd
    assert jpeg[:2] == b"\xff\xd8"


def test_closing_the_previews_closes_the_link_once():
    # RunManager closes a run's preview source when the run ends; for live calling that must stop the cameras
    link, p = make_link([cam(0, free_port())])
    link.open()
    link.previews().close()
    assert p.ctl.sent == [("play", [0]), ("stop", [0]), ("close", [])]
    assert p.rx.stopped and p.ntp.stopped
    link.close()  # a second close does nothing
    assert p.ctl.sent == [("play", [0]), ("stop", [0]), ("close", [])]


class Frame:
    def __init__(self, camera_id, capture_ns):
        self.camera_id, self.capture_ns, self.data = camera_id, capture_ns, b"img"


class Collect:
    def __init__(self):
        self.frames = []

    def on_frame(self, frame):
        self.frames.append(frame)


def test_clock_guard_keeps_a_far_off_pi_clock_out_of_the_grid():
    now = 1_000 * 10**9
    sync, off = Collect(), {0: False, 1: False, 2: False}
    guard = ClockGuard(sync, off, max_skew_s=2.0, clock_ns=lambda: now)
    guard.on_frame(Frame(0, now - 50_000_000))  # 50 ms old: fine
    guard.on_frame(Frame(1, now - 90 * 24 * 3600 * 10**9))  # months behind
    guard.on_frame(Frame(2, now + 5 * 10**9))  # 5 s ahead
    assert [f.camera_id for f in sync.frames] == [0]
    assert off == {0: False, 1: True, 2: True}
    guard.on_frame(Frame(1, now - 10_000_000))  # clock fixed: frames flow again
    assert off[1] is False and [f.camera_id for f in sync.frames] == [0, 1]


def test_clock_guard_passes_other_calls_to_the_synchronizer():
    guard = ClockGuard(FakeSync([[{"g": 1}]]), {})
    assert guard.get_synchronized_frames() == [{"g": 1}]


def wait_for(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.005)


def test_open_waits_for_the_pi_clocks_to_settle():
    c1 = cam(1, free_port())
    c1.health = health(offset_us=900_000)
    link, p = make_link([cam(0, free_port()), c1], clock_wait_s=5.0, poll_s=0.01)
    passes = []
    first = p.disc.discover

    def discover():
        passes.append(1)
        if len(passes) == 3:
            c1.health = health(offset_us=200)
        return first()

    p.disc.discover = discover
    link.open()
    link.close()
    assert len(passes) >= 3 and link.clock_off == {0: False, 1: False, 2: False}


@pytest.mark.parametrize("h", [health(offset_us=50_000), health(offset_us=-50_000), health(synced=False),
                               health(synced=None), SimpleNamespace(status=None), None])
def test_a_camera_whose_clock_does_not_settle_is_left_out_of_the_grid(h):
    c1 = cam(1, free_port())
    c1.health = h
    link, p = make_link([cam(0, free_port()), c1], clock_wait_s=0.05, poll_s=0.01)
    link.open()
    seen = Collect()
    link._sync._sync = seen
    now = time.time_ns()
    link._sync.on_frame(Frame(0, now))
    link._sync.on_frame(Frame(1, now))
    link.close()
    assert [f.camera_id for f in seen.frames] == [0]
    assert link.clock_off == {0: False, 1: True, 2: False}


def test_the_watch_follows_the_clocks_during_the_run():
    c1 = cam(1, free_port())
    link, _ = make_link([cam(0, free_port()), c1], watch_s=0.01)
    link.open()
    c1.health = health(offset_us=50_000)
    wait_for(lambda: link.clock_off[1])
    c1.health = None  # one lost reply says nothing about the clock
    time.sleep(0.05)
    assert link.clock_off[1]
    c1.health = health()
    wait_for(lambda: not link.clock_off[1])
    link.close()


def test_the_watch_plays_a_silent_camera_again_and_never_after_close():
    link, p = make_link([cam(0, free_port()), cam(1, free_port())], watch_s=0.01, silent_s=0.1)
    link.open()
    end = time.monotonic() + 0.3
    while time.monotonic() < end:  # camera 0 keeps sending, camera 1 went quiet
        link._sync.on_frame(Frame(0, time.time_ns()))
        time.sleep(0.005)
    link.close()
    assert ("play", [1]) in p.ctl.sent and ("play", [0]) not in p.ctl.sent
    sent = list(p.ctl.sent)
    time.sleep(0.15)
    assert p.ctl.sent == sent


def test_close_finishes_every_step_when_one_fails():
    link, p = make_link([cam(0, free_port())])
    link.open()

    def broken(cams):
        raise OSError("network down")

    p.ctl.stop_streaming = broken
    link.close()
    assert p.rx.stopped and p.ntp.stopped and ("close", []) in p.ctl.sent
