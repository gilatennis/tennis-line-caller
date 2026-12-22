"""Send H.264 access units over RTP the way a Pi camera does.

The capture-timestamp SEI goes out as its own access unit just before its frame,
same pts, through rtph264pay pt=106 (no h264parse in between). Pacing is the
caller's job: send() never sleeps.
"""

import time

import gi

gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst  # noqa: E402

from linecaller.live.sei_timestamp import SEI_UUID  # noqa: E402

Gst.init(None)


def _emulate(rbsp: bytes) -> bytes:
    """Insert H.264 emulation-prevention bytes."""
    out = bytearray()
    zeros = 0
    for b in rbsp:
        if zeros >= 2 and b <= 3:
            out.append(3)
            zeros = 0
        out.append(b)
        zeros = zeros + 1 if b == 0 else 0
    return bytes(out)


def sei_nal(capture_ns: int) -> bytes:
    """Annex-B SEI NAL carrying the capture timestamp."""
    payload = bytes([0x05, 0x18]) + SEI_UUID + capture_ns.to_bytes(8, "big") + b"\x80"
    return b"\x00\x00\x00\x01\x06" + _emulate(payload)


class RtpH264Sender:
    def __init__(self, host: str, port: int, fps: int = 60):
        self.fps = fps
        self._pipe = Gst.parse_launch(
            "appsrc name=src is-live=true format=time "
            f"caps=video/x-h264,stream-format=byte-stream,alignment=au,framerate={fps}/1 ! "
            "rtph264pay pt=106 config-interval=-1 mtu=1400 ! "
            f"udpsink host={host} port={port} sync=false"
        )
        self._src = self._pipe.get_by_name("src")
        self._pipe.set_state(Gst.State.PLAYING)

    def send(self, au: bytes, capture_ns: int, k: int) -> None:
        for data in (sei_nal(capture_ns), au):
            # GLib.Bytes owns a copy. new_wrapped(data) does not keep the Python
            # bytes alive, so the payloader could read freed memory (corrupt frames).
            buf = Gst.Buffer.new_wrapped_bytes(GLib.Bytes.new(data))
            buf.pts = k * Gst.SECOND // self.fps
            buf.duration = Gst.SECOND // self.fps
            self._src.emit("push-buffer", buf)

    def close(self) -> None:
        self._src.emit("end-of-stream")
        time.sleep(0.2)
        self._pipe.set_state(Gst.State.NULL)
