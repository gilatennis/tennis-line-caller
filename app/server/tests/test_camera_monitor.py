import time
from types import SimpleNamespace as NS

import numpy as np
import pytest
from lineapp.camera_monitor import CameraMonitor

IMG = np.zeros((72, 128, 3), np.uint8)


def wait_until(ok, timeout=3.0):
    end = time.monotonic() + timeout
    while not ok():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.005)


class Writer:
    """One receiver's recording side."""

    def __init__(self, rig, cam):
        self.rig, self.cam = rig, cam

    def start_recording(self, h264, sidecar):
        assert h264 not in self.rig.files, "would overwrite a recording"
        self.rig.files.append(h264)
        h264.write_bytes(b"video")

    def stop_recording(self):
        return NS(frames=self.cam + 1)


class Rig:
    """Fake cameras: `up` answer discovery, `playing` got 'play' last, `ports` are held by our receivers."""

    def __init__(self, ids=(0, 1)):
        self.cams = [NS(id=i, stream_port=5000 + i, position=f"P{i}") for i in ids]
        self.up, self.playing, self.ports, self.others = set(ids), set(), set(), set()
        self.plays, self.published = [], []
        self.files, self.broken = [], False  # files opened for recording

    def discovery(self, rig_file):
        rig = self

        class D:
            all_cameras = rig.cams

            def discover(self):
                self.available_cameras = [c for c in rig.cams if c.id in rig.up]

        return D()

    def controller(self):
        rig = self

        class C:
            def start_streaming(self, cams):
                rig.plays += [c.id for c in cams]
                rig.playing |= {c.id for c in cams}

            def stop_streaming(self, cams):
                rig.playing -= {c.id for c in cams}

            def close(self):
                pass

        return C()

    def receiver(self):
        rig = self

        class R:
            def add_cameras(self, cams):
                self.cams = cams
                self.receivers = {c.id: Writer(rig, c.id) for c in cams}

            def start_all(self):
                rig.ports |= {c.stream_port for c in self.cams}

            def stop_all(self):
                rig.ports -= {c.stream_port for c in self.cams}

            def update_frames(self):
                if rig.broken:
                    raise RuntimeError("broken")
                return [NS(camera_id=c.id, data=IMG) for c in self.cams if c.id in rig.playing & rig.up]

        return R()

    def monitor(self, **kw):
        kw = {"watch_s": 5.0, "rescan_s": 0.03, "silent_s": 0.1, **kw}
        return CameraMonitor("rig", lambda cam, jpeg: self.published.append(cam), make_discovery=self.discovery,
                             make_controller=self.controller, make_receiver=self.receiver,
                             busy=lambda ports: [p for p in ports if p in self.others], **kw)


@pytest.fixture
def rig():
    return Rig()


@pytest.fixture
def make(rig):
    made = []

    def _make(**kw):
        made.append(rig.monitor(**kw))
        return made[-1]

    yield _make
    for m in made:
        m.close()
    assert not rig.ports and not rig.playing  # nothing is left running


def states(m):
    return {r["id"]: r["state"] for r in m.watch()}


def test_streams_only_while_watched(rig, make):
    m = make(watch_s=0.2)
    time.sleep(0.05)
    assert not rig.plays
    m.watch()
    wait_until(lambda: {0, 1} <= set(rig.published))
    assert m.latest(0) is not None
    wait_until(lambda: not rig.ports and not rig.playing)  # nobody watches any more
    assert m.latest(0) is None


def test_hold_frees_the_ports_and_release_streams_again(rig, make):
    m = make()
    wait_until(lambda: states(m) == {0: "streaming", 1: "streaming"})
    m.hold()
    assert not rig.ports and not rig.playing
    m.watch()
    time.sleep(0.1)
    assert not rig.ports
    m.release()
    wait_until(lambda: states(m) == {0: "streaming", 1: "streaming"})


def test_hold_right_after_watch_still_frees_the_ports(rig, make):
    m = make()
    for _ in range(20):
        m.watch()
        m.hold()
        assert not rig.ports and not rig.playing
        m.release()


def test_a_camera_that_goes_and_comes_back(rig, make):
    rig.up = {0}
    m = make()
    wait_until(lambda: states(m) == {0: "streaming", 1: "missing"})
    rig.up = {0, 1}
    wait_until(lambda: states(m)[1] == "streaming")
    rig.up = {1}
    wait_until(lambda: states(m)[0] == "missing")
    rig.playing.discard(0)  # it restarted: it waits for 'play'
    rig.up = {0, 1}
    wait_until(lambda: states(m)[0] == "streaming")


def test_does_not_stop_a_camera_the_recording_program_took_over(rig, make):
    m = make()
    wait_until(lambda: states(m) == {0: "streaming", 1: "streaming"})
    rig.others = {5000}
    m.hold()
    assert rig.playing == {0} and not rig.ports
    rig.playing.clear()
    m.release()


def test_ports_held_by_the_recording_program(rig, make):
    rig.others = {5000, 5001}
    m = make()
    wait_until(lambda: states(m) == {0: "busy", 1: "busy"})
    assert not rig.plays  # 'play' would take the streams away from it
    rig.others = set()
    wait_until(lambda: states(m) == {0: "streaming", 1: "streaming"})


def test_records_every_stream_without_a_watcher_until_finished(rig, make, tmp_path):
    rig.up = {0}
    m = make(watch_s=0.2)
    wait_until(lambda: states(m).get(0) == "streaming")
    m.record(tmp_path)
    assert m.recording
    time.sleep(0.4)  # nobody watches any more
    rig.up = {0, 1}  # found while recording
    wait_until(lambda: len(rig.files) == 2)
    assert [f.name for f in rig.files] == ["camera_0_P0.h264", "camera_1_P1.h264"]
    assert {c: s.frames for c, s in m.finish_record().items()} == {0: 1, 1: 2}
    assert not m.recording
    wait_until(lambda: not rig.ports)


def test_a_failure_ends_the_recording_and_never_overwrites_it(rig, make, tmp_path):
    m = make()
    wait_until(lambda: states(m) == {0: "streaming", 1: "streaming"})
    m.record(tmp_path)
    wait_until(lambda: len(rig.files) == 2)
    rig.broken = True
    wait_until(lambda: not m.recording)
    rig.broken = False
    m.watch()
    time.sleep(1.2)  # the streams come back
    assert len(rig.files) == 2
    assert set(m.finish_record()) == {0, 1}


def test_reports_a_clock_that_is_off(rig, make):
    rig.cams[1].health = NS(status={"clock_synced": True, "clock_offset_us": 9000})
    m = make()
    wait_until(lambda: [c["clock_off"] for c in m.watch()] == [False, True])


def test_the_streams_stay_on_after_a_recording(rig, make, tmp_path):
    m = make(watch_s=0.3)
    wait_until(lambda: states(m) == {0: "streaming", 1: "streaming"})
    m.record(tmp_path)
    time.sleep(0.5)  # the last watch() has run out
    m.finish_record()
    time.sleep(0.05)
    assert rig.ports and [c["state"] for c in m.states()] == ["streaming", "streaming"]
