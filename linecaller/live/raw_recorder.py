"""Save a camera's received H.264 as-is, with a capture_ns sidecar.

Recording does not decode or re-encode: each access unit (AU) that leaves
h264parse is appended to `<take>/raw/camera_{id}_{pos}.h264` (Annex-B), and
one sidecar row per AU gives its capture_ns from the SEI probe, matched by
exact pts (empty when there is no match; never a guess).
`linecaller.tools.align_take` turns the raw files into aligned videos.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Callable, Optional, TextIO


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

    def write_au(self, data: bytes, pts: Optional[int], keyframe: bool) -> None:
        if self._video is None:
            if not keyframe:
                # Nothing before the first keyframe (with SPS/PPS) decodes.
                self._skipped += 1
                return
            self.h264_path.parent.mkdir(parents=True, exist_ok=True)
            self._video = open(self.h264_path, "wb")
            self._sidecar = open(self.sidecar_path, "w")
            self._sidecar.write("frame_idx,capture_ns\n")
        assert self._sidecar is not None
        capture_ns = self._lookup(pts)
        self._video.write(data)
        if capture_ns is None:
            self._missing += 1
            self._sidecar.write(f"{self._frames},\n")
        else:
            if self._first is None:
                self._first = capture_ns
            self._last = capture_ns
            self._sidecar.write(f"{self._frames},{capture_ns}\n")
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
