"""Loopback: the real receiver records an RTP H.264 stream sent from this machine.

No Pis needed. PyAV makes 3 s of 60 fps H.264 with our capture-timestamp SEI
before every frame; GStreamer sends it over RTP to localhost the way a camera
does (pt 106). The real CameraStreamReceiver records it, then align_take turns
the take into an aligned video. This covers the GStreamer side of recording
(tee, h264parse, record appsink, exact pts lookup) on any machine, macOS too.
"""

import socket
from fractions import Fraction
import threading
import time
from pathlib import Path

import av
import numpy as np
import pytest

gi = pytest.importorskip("gi")
gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

Gst.init(None)
_NEEDED = ("appsrc", "h264parse", "rtph264pay", "udpsink", "rtph264depay", "avdec_h264", "rtpjitterbuffer")
pytestmark = pytest.mark.skipif(
    any(Gst.ElementFactory.find(e) is None for e in _NEEDED),
    reason="GStreamer elements missing",
)

from linecaller.live.camera_discovery import CameraInfo  # noqa: E402
from linecaller.live.rtp_sender import RtpH264Sender, sei_nal  # noqa: E402
from linecaller.live.stream_receiver import CameraStreamReceiver  # noqa: E402
from linecaller.tools.align_take import align_take  # noqa: E402

FPS = 60
N_FRAMES = 180
SLOT = int(1e9 / FPS)
T0 = (time.time_ns() // SLOT) * SLOT + SLOT // 2
W, H = 160, 120


def _make_aus() -> list[tuple[bytes, int]]:
    """(access unit, capture_ns) per frame: SEI + libx264 Annex-B packet."""
    ctx = av.CodecContext.create("libx264", "w")
    ctx.width, ctx.height, ctx.pix_fmt = W, H, "yuv420p"
    ctx.framerate = FPS
    ctx.time_base = Fraction(1, FPS)
    ctx.options = {"g": "30", "bf": "0", "tune": "zerolatency", "preset": "ultrafast"}
    packets = []
    for k in range(N_FRAMES):
        img = np.full((H, W), (k * 8) % 256, dtype=np.uint8)
        frame = av.VideoFrame.from_ndarray(img, format="gray").reformat(format="yuv420p")
        frame.pts = k
        packets.extend(ctx.encode(frame))
    packets.extend(ctx.encode(None))
    return [(bytes(p), T0 + p.pts * SLOT) for p in packets]


def _with_sei(au: bytes, capture_ns: int) -> bytes:
    """Put our SEI right before the first slice (after any SPS/PPS), as H.264
    orders an access unit; h264parse drops an SEI placed before the SPS."""
    i = 0
    while True:
        i = au.find(b"\x00\x00\x01", i)
        if i < 0 or (au[i + 3] & 0x1F) in (1, 5):
            break
        i += 3
    start = i - 1 if i > 0 and au[i - 1] == 0 else i
    return au[:start] + sei_nal(capture_ns) + au[start:]


def _free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _send(aus: list[tuple[bytes, int]], port: int, sei_alone: bool) -> None:
    """Send over RTP. sei_alone=True is the Pi's packetization (shared RtpH264Sender):
    the SEI goes out as its own access unit just before its frame, same timestamp,
    with no h264parse in between. Otherwise the SEI sits inside the frame."""
    if sei_alone:
        sender = RtpH264Sender("127.0.0.1", port, FPS)
    else:
        pipe = Gst.parse_launch(
            "appsrc name=src is-live=true format=time "
            "caps=video/x-h264,stream-format=byte-stream,alignment=au,framerate=60/1 ! "
            "h264parse ! rtph264pay pt=106 config-interval=-1 mtu=1400 ! "
            f"udpsink host=127.0.0.1 port={port} sync=false"
        )
        src = pipe.get_by_name("src")
        pipe.set_state(Gst.State.PLAYING)
    start = time.monotonic()
    for k, (frame, capture_ns) in enumerate(aus):
        if sei_alone:
            sender.send(frame, capture_ns, k)
        else:
            buf = Gst.Buffer.new_wrapped(_with_sei(frame, capture_ns))
            buf.pts = k * Gst.SECOND // FPS
            buf.duration = Gst.SECOND // FPS
            src.emit("push-buffer", buf)
        time.sleep(max(0.0, start + (k + 1) / FPS - time.monotonic()))
    if sei_alone:
        sender.close()
    else:
        src.emit("end-of-stream")
        time.sleep(0.2)
        pipe.set_state(Gst.State.NULL)


@pytest.mark.parametrize("sei_alone", [False, True], ids=["sei_in_frame", "sei_own_au"])
def test_loopback_record_and_align(tmp_path, sei_alone):
    aus = _make_aus()
    sent = {ns for _, ns in aus}
    port = _free_udp_port()
    receiver = CameraStreamReceiver(CameraInfo(0, "TEST", "127.0.0.1", "localhost", port, 0))
    receiver.start()
    time.sleep(0.3)
    sender = threading.Thread(target=_send, args=(aus, port, sei_alone))
    sender.start()

    take = tmp_path / "take"
    raw = take / "raw"
    time.sleep(0.2)
    receiver.start_recording(raw / "camera_0_TEST.h264", raw / "camera_0_TEST.capture_ns.csv")
    shown_at_start = receiver._frame_count
    sender.join()
    time.sleep(0.8)  # jitterbuffer latency (400 ms) + margin
    stats = receiver.stop_recording()
    shown_during = receiver._frame_count - shown_at_start
    receiver.stop()

    assert stats.frames >= 120, stats
    assert stats.missing_capture_ns == 0, stats
    rows = (raw / "camera_0_TEST.capture_ns.csv").read_text().splitlines()[1:]
    recorded = [int(r.split(",")[1]) for r in rows]
    assert set(recorded) <= sent  # exact matches only, never a fallback guess
    assert recorded == sorted(recorded)

    with av.open(str(raw / "camera_0_TEST.h264"), format="h264") as c:
        decoded = sum(1 for _ in c.decode(video=0))
    assert decoded == stats.frames  # starts at a keyframe, every AU decodes

    assert shown_during > 60  # live view kept running while recording

    summary = align_take(take)
    assert summary["cameras"]["camera_0_TEST"]["placed"] == stats.frames
    with av.open(str(take / "camera_0_TEST.mp4")) as c:
        assert c.streams.video[0].average_rate == FPS
    assert Path(take / "camera_0_TEST.capture_ns.csv").exists()


def test_receiver_shows_frames_again_after_the_camera_restarts():
    """A restarted camera program sends a new RTP stream (new SSRC and sequence) to the same port."""
    aus = _make_aus()
    port = _free_udp_port()
    receiver = CameraStreamReceiver(CameraInfo(0, "TEST", "127.0.0.1", "localhost", port, 0))
    receiver.start()
    try:
        time.sleep(0.3)
        _send(aus[:90], port, sei_alone=True)
        time.sleep(1.0)
        before = receiver._frame_count
        _send(aus[90:], port, sei_alone=True)
        time.sleep(0.8)
        assert before >= 30 and receiver._frame_count - before >= 30, (before, receiver._frame_count)
    finally:
        receiver.stop()
