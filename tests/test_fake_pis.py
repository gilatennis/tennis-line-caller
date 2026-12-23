"""Fake Pis: loopback cameras that answer discovery and stream a converted take."""

import json
import shutil
import socket
import time
from fractions import Fraction

import av
import numpy as np
import pytest

gi = pytest.importorskip("gi")
gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

Gst.init(None)
_NEEDED = ("appsrc", "rtph264pay", "udpsink", "rtph264depay", "avdec_h264", "rtpjitterbuffer")
pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or any(Gst.ElementFactory.find(e) is None for e in _NEEDED),
    reason="ffmpeg or GStreamer elements missing",
)

from linecaller.live import camera_status  # noqa: E402
from linecaller.live.camera_discovery import CameraInfo  # noqa: E402
from linecaller.live.stream_receiver import CameraStreamReceiver  # noqa: E402
from linecaller.tools import make_fake60  # noqa: E402
from linecaller.tools.fake_pis import FakePi, StartClock, fake_rig  # noqa: E402

SLOT = 10**9 // 60
RIG = {
    "control_port": 6000,
    "cameras": [
        {"hostname": "pi-camera-0", "id": 0, "position": "BASELINE_NEAR",
         "stream_port": 5000, "ips": ["192.168.0.200"]},
    ],
}


def _free_udp_port(host: str = "127.0.0.1") -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind((host, 0))
        return s.getsockname()[1]


def _cam0(stream_port: int = 5000) -> dict:
    cam = dict(fake_rig(RIG)["cameras"][0])
    cam["stream_port"] = stream_port
    return cam


@pytest.fixture(scope="module")
def tiny_h264(tmp_path_factory):
    """60 frames of 60 fps Annex-B H.264 (make_fake60 of a 30-frame clip)."""
    d = tmp_path_factory.mktemp("fake60")
    src = d / "camera_0_BASELINE_NEAR.mp4"
    with av.open(str(src), "w") as c:
        s = c.add_stream("libx264", rate=30)
        s.width, s.height, s.pix_fmt = 160, 120, "yuv420p"
        s.time_base = Fraction(1, 30)
        for k in range(30):
            img = np.full((120, 160), (k * 8) % 256, dtype=np.uint8)
            f = av.VideoFrame.from_ndarray(img, format="gray").reformat(format="yuv420p")
            f.pts = k
            for p in s.encode(f):
                c.mux(p)
        for p in s.encode(None):
            c.mux(p)
    out = d / "camera_0_BASELINE_NEAR.h264"
    assert make_fake60.convert(src, out) == 60
    return out


def test_fake_rig_points_each_camera_at_its_loopback_address():
    fake = fake_rig(RIG)
    cam = fake["cameras"][0]
    assert cam["ips"] == ["127.0.0.10"]
    assert cam["stream_port"] == 5000
    assert cam["hostname"] == "fake-pi-camera-0"  # real Pis on the network can never match
    assert cam["id"] == 0 and cam["position"] == "BASELINE_NEAR"
    assert fake["control_port"] == 6000
    assert RIG["cameras"][0]["ips"] == ["192.168.0.200"]  # input left alone


def test_start_clock_is_fixed_on_first_call_on_a_slot_plus_100ms():
    clock = StartClock()
    before = time.time_ns()
    t0 = clock.t0()
    assert before + 100_000_000 <= t0 <= before + 100_000_000 + SLOT + 1_000_000
    slot = -(-t0 * 60 // 10**9)
    assert t0 == slot * 10**9 // 60  # on a 1/60 s boundary
    time.sleep(0.02)
    assert clock.t0() == t0


def test_fake_pi_is_discovered(tiny_h264):
    port = _free_udp_port("127.0.0.10")
    pi = FakePi(_cam0(), tiny_h264, StartClock(), "127.0.0.10", control_port=port)
    try:
        found = camera_status.discover(timeout=0.5, port=port, unicast=["127.0.0.10"], broadcast=())
        ip, status = found["fake-pi-camera-0"]
        assert ip == "127.0.0.10"
        assert status["camera_id"] == 0 and status["position"] == "BASELINE_NEAR"
        assert status["state"] == "idle" and status["clock_synced"] is True
        assert camera_status.parse_reply(pi.status_bytes()) is not None
    finally:
        pi.close()


def test_play_streams_every_frame_once_with_its_capture_time(tiny_h264, tmp_path):
    stream_port = _free_udp_port()
    receiver = CameraStreamReceiver(CameraInfo(0, "BASELINE_NEAR", "127.0.0.1", "localhost", stream_port, 0))
    receiver.start()
    time.sleep(0.3)
    clock = StartClock()
    pi = FakePi(_cam0(stream_port), tiny_h264, clock, "127.0.0.10",
                control_port=_free_udp_port("127.0.0.10"))
    try:
        # the record branch keeps every access unit (the display branch may drop)
        receiver.start_recording(tmp_path / "cap.h264", tmp_path / "cap.csv")
        pi.handle(b"play", ("127.0.0.1", 0))
        pi.handle(b"play", ("127.0.0.1", 0))  # second play ignored
        assert pi.status()["state"] == "streaming"
        assert pi.finished.wait(2.0)
        time.sleep(0.8)  # jitterbuffer latency (400 ms) + margin
        receiver.stop_recording()
        rows = (tmp_path / "cap.csv").read_text().splitlines()[1:]
        got = [int(r.split(",")[1]) for r in rows]
        t0 = clock.t0()
        assert set(got) <= {t0 + k * 10**9 // 60 for k in range(60)}, (t0, got[:3])
        assert len(got) >= 50, len(got)
        assert len(got) == len(set(got))  # nothing sent twice
        assert pi.finished.is_set() and pi.sent == 60
        assert pi.status()["state"] == "idle"
    finally:
        pi.close()
        receiver.stop()


def test_stop_ends_the_stream_and_play_starts_it_again(tiny_h264):
    clock = StartClock()
    pi = FakePi(_cam0(_free_udp_port()), tiny_h264, clock, "127.0.0.10",
                control_port=_free_udp_port("127.0.0.10"))
    try:
        pi.handle(b"play\n", ("127.0.0.1", 0))
        time.sleep(0.3)
        pi.handle(b"stop", ("127.0.0.1", 0))
        pi._streamer.join(1.0)
        assert 0 < pi.sent < 60
        assert pi.status()["state"] == "idle" and not pi.finished.is_set()
        assert clock.fixed is None
        now = time.time_ns()
        pi.handle(b"play", ("127.0.0.1", 0))  # as after the app's Cameras page: the whole file, from now
        assert pi.status()["state"] == "streaming"
        assert pi.finished.wait(3.0)
        assert pi.sent == 60 and clock.t0() > now
        pi.handle(b"play", ("127.0.0.1", 0))
        assert pi.status()["state"] == "idle"  # the file is over
    finally:
        pi.close()


def test_receiver_socket_buffer_holds_a_keyframe_burst():
    # a ~140 KB keyframe arrives as one burst of packets; the kernel default (212 KB with
    # per-packet overhead) overflowed on it and the decoder lost frames until it recovered
    from linecaller.live.stream_receiver import UDP_BUFFER_BYTES

    rx = CameraStreamReceiver(CameraInfo(0, "C0", "127.0.0.1", "h0", _free_udp_port(), 0))
    found = []
    rx.pipeline.iterate_elements().foreach(lambda e: found.append(e) if e.get_factory().get_name() == "udpsrc" else None)
    (src,) = found
    assert src.get_property("buffer-size") == UDP_BUFFER_BYTES >= 4 * 1024 * 1024


def test_each_run_keeps_its_own_start_time(tmp_path):
    from linecaller.tools.fake_pis import write_run

    (tmp_path / "fake60").mkdir()
    write_run(tmp_path, 100, "near", [0, 1, 2])
    write_run(tmp_path, 200, "far", [3, 4, 5])
    runs = [json.loads(p.read_text()) for p in sorted((tmp_path / "fake60").glob("run*.json"))]
    assert sorted((r["half"], r["t0_ns"]) for r in runs) == [("far", 200), ("near", 100)]
