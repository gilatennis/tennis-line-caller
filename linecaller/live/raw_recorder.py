"""Save a camera's received H.264 as-is, with a capture_ns sidecar.

Recording does not decode or re-encode: each access unit (AU) that leaves
h264parse is appended to `<take>/raw/camera_{id}_{pos}.h264` (Annex-B), and
one sidecar row per AU gives its capture_ns from the SEI probe, matched by
exact pts (empty when there is no match; never a guess), and its size in
bytes, so align_take can decode the file AU by AU and keep row i = frame i
even when a damaged AU fails to decode. AUs without a picture (e.g. the
Pi's SEI arriving as its own AU) are not frames and are skipped.
`linecaller.tools.align_take` turns the raw files into aligned videos.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Callable, Optional, TextIO


def has_slice(au: bytes) -> bool:
    """True if the Annex-B access unit holds a picture (NAL type 1 or 5)."""
    i = au.find(b"\x00\x00\x01")
    while 0 <= i < len(au) - 3:
        if au[i + 3] & 0x1F in (1, 5):
            return True
        i = au.find(b"\x00\x00\x01", i + 3)
    return False


@dataclass
class RawStats:
    frames: int
    skipped_before_keyframe: int
    missing_capture_ns: int
    first_capture_ns: Optional[int]
    last_capture_ns: Optional[int]


class RawStreamWriter:
    """Appends AUs to a raw .h264 file, starting at the first keyframe."""

    def __init__(
        self,
        h264_path: Path,
        sidecar_path: Path,
        lookup: Callable[[Optional[int]], Optional[int]],
        flush_every: int = 60,
    ):
        self.h264_path = Path(h264_path)
        self.sidecar_path = Path(sidecar_path)
        self._lookup = lookup
        self._flush_every = max(1, flush_every)
        self._video: Optional[BinaryIO] = None
        self._sidecar: Optional[TextIO] = None
        self._frames = 0
        self._skipped = 0
        self._missing = 0
        self._first: Optional[int] = None
        self._last: Optional[int] = None
        self._sei_pts: Optional[int] = None

    def write_au(self, data: bytes, pts: Optional[int], keyframe: bool) -> None:
        if not has_slice(data):
            # The Pi's SEI travels as its own RTP access unit; h264parse then
            # passes it on alone, with the frame's pts, and the frame after it
            # without one. Keep that pts for the frame.
            self._sei_pts = pts
            return
        if pts is None:
            pts = self._sei_pts
        self._sei_pts = None
        if self._video is None:
            if not keyframe:
                # Nothing before the first keyframe (with SPS/PPS) decodes.
                self._skipped += 1
                return
            self.h264_path.parent.mkdir(parents=True, exist_ok=True)
            self._video = open(self.h264_path, "wb")
            self._sidecar = open(self.sidecar_path, "w")
            self._sidecar.write("frame_idx,capture_ns,size\n")
        assert self._sidecar is not None
        capture_ns = self._lookup(pts)
        self._video.write(data)
        if capture_ns is None:
            self._missing += 1
            self._sidecar.write(f"{self._frames},,{len(data)}\n")
        else:
            if self._first is None:
                self._first = capture_ns
            self._last = capture_ns
            self._sidecar.write(f"{self._frames},{capture_ns},{len(data)}\n")
        self._frames += 1
        if self._frames % self._flush_every == 0:
            # A crash or kill keeps everything up to the last flush.
            self._video.flush()
            self._sidecar.flush()

    def close(self) -> RawStats:
        for f in (self._video, self._sidecar):
            if f is not None:
                f.close()
        self._video = None
        self._sidecar = None
        return RawStats(
            frames=self._frames,
            skipped_before_keyframe=self._skipped,
            missing_capture_ns=self._missing,
            first_capture_ns=self._first,
            last_capture_ns=self._last,
        )
