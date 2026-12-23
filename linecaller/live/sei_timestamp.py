"""H.264 SEI capture-timestamp extraction.

The camera program (cameras_cpp) stamps every encoded frame with a realtime
capture timestamp (capture_ns) and carries it as a user_data_unregistered SEI
NAL unit:

    NAL header 0x06
    payload_type  0x05   user_data_unregistered
    payload_size  0x18   16 (UUID) + 8 (capture_ns)
    UUID          "GILATENNIS\\0\\0\\0\\0\\0\\1"  (16 bytes, marker)
    capture_ns    uint64 big-endian, realtime wall-clock nanoseconds

The SEI NAL is emitted as a standalone RTP packet sharing the frame's RTP
timestamp (90 kHz), so on the receive side it arrives ahead of the frame's
video NALs at `rtph264depay` with the same presentation timestamp. We probe
that pad, parse the SEI, and record `pts -> capture_ns` so the decoded frame
can be stamped when it emerges from the decoder.

The pure parsing helpers mirror the sender's byte layout (see
cameras_cpp/src/capture_timestamp.cpp).
"""

from typing import Optional

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402  (after gi.require_version)

SEI_UUID = bytes(
    [
        0x47,
        0x49,
        0x4C,
        0x41,
        0x54,
        0x45,
        0x4E,
        0x4E,
        0x49,
        0x53,
        0x00,
        0x00,
        0x00,
        0x00,
        0x00,
        0x01,
    ]
)


def de_emulate(data: bytes) -> bytes:
    """Reverse H.264 emulation-prevention bytes (remove 0x03 after 00 00)."""
    out = bytearray()
    zc = 0
    for b in data:
        if zc >= 2 and b == 0x03:
            zc = 0
            continue
        out.append(b)
        zc = zc + 1 if b == 0x00 else 0
    return bytes(out)


_SEI_WINDOW = 64  # >= 26 RBSP bytes + emulation-prevention bytes


def parse_sei_capture_ns(payload: bytes) -> Optional[int]:
    """Return capture_ns if an owned user_data_unregistered SEI NAL is present.

    `payload` is a byte buffer probed off rtph264depay: Annex-B NALs separated
    by start codes (00 00 01 / 00 00 00 01), or a single NAL-aligned NAL with
    no start code. NALs are located with bytes.find (C speed); only SEI NALs
    (type 6) are de-emulated (first 64 bytes) and checked, so cost does not
    scale with Python per-byte work on large slice NALs.
    """
    find = payload.find
    n = len(payload)
    if n and payload[0] != 0:
        pos = 0  # NAL-aligned: begins with the NAL header (never a zero byte)
    else:
        sc = find(b"\x00\x00\x01")
        pos = 0 if sc < 0 else sc + 3
    while pos < n:
        nxt = find(b"\x00\x00\x01", pos)
        if (payload[pos] & 0x1F) == 6:
            # Bounded window, not up to the next start code: a correctly escaped
            # SEI never contains 00 00 01, but an unescaped test/legacy buffer
            # might, and only the first 26 RBSP bytes are read anyway.
            rbsp = de_emulate(payload[pos + 1 : pos + 1 + _SEI_WINDOW])
            if len(rbsp) >= 2 + 16 + 8 and rbsp[0] == 0x05 and rbsp[1] == 0x18 and rbsp[2:18] == SEI_UUID:
                return int.from_bytes(rbsp[18:26], "big")
        if nxt < 0:
            break
        pos = nxt + 3
    return None


class CaptureTimestampExtractor:
    """Probes an rtph264depay src pad and records pts -> capture_ns.

    A standalone SEI RTP packet shares the frame's RTP timestamp, so the
    buffer's pts (derived from that timestamp) is the key used to stamp the
    decoded frame downstream.
    """

    def __init__(self, max_entries: int = 1024):
        self.max_entries = max_entries
        self._pts_to_capture: dict[int, int] = {}
        self._last_capture_ns: Optional[int] = None
        self._probe_id = 0

    def attach(self, pad) -> None:
        """Attach a buffer probe to the depayloader's src pad."""
        if pad is None:
            return
        self._probe_id = pad.add_probe(Gst.PadProbeType.BUFFER, self._on_buffer)

    def _on_buffer(self, pad, info):
        buffer = info.get_buffer()
        success, mapinfo = buffer.map(Gst.MapFlags.READ)
        if success:
            try:
                capture_ns = parse_sei_capture_ns(bytes(mapinfo.data))
            finally:
                buffer.unmap(mapinfo)
            if capture_ns is not None:
                self._last_capture_ns = capture_ns
                pts = buffer.pts if buffer.pts != Gst.CLOCK_TIME_NONE else None
                if pts is not None:
                    self._pts_to_capture[pts] = capture_ns
                self._prune()
        return Gst.PadProbeReturn.OK

    def _prune(self) -> None:
        if len(self._pts_to_capture) <= self.max_entries:
            return
        # dict preserves insertion order; drop the oldest half.
        for pts in list(self._pts_to_capture.keys())[: len(self._pts_to_capture) - self.max_entries]:
            del self._pts_to_capture[pts]

    def capture_ns_for(self, pts) -> Optional[int]:
        """Return capture_ns for a decoder-output presentation timestamp.

        Falls back to the most recently seen capture_ns when the pts is not
        an exact match (the SEI and the video NALs share the ts, but the
        decoder may re-time marginally).
        """
        if pts is not None and pts in self._pts_to_capture:
            return self._pts_to_capture[pts]
        return self._last_capture_ns

    def capture_ns_exact(self, pts) -> Optional[int]:
        """capture_ns for exactly this pts, else None (no fallback; recording)."""
        if pts is None:
            return None
        return self._pts_to_capture.get(pts)
