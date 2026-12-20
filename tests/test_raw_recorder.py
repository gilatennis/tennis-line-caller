"""RawStreamWriter: received H.264 saved as-is, with an exact capture_ns sidecar."""

from pathlib import Path

from linecaller.live.raw_recorder import RawStreamWriter
from linecaller.live.sei_timestamp import SEI_UUID, CaptureTimestampExtractor

KEY = b"\x00\x00\x00\x01\x65key"
DELTA = b"\x00\x00\x00\x01\x41delta"


def _writer(tmp_path: Path, lookup=None, flush_every: int = 60) -> RawStreamWriter:
    return RawStreamWriter(
        tmp_path / "cam.h264",
        tmp_path / "cam.h264.capture_ns.csv",
        lookup or (lambda pts: None),
        flush_every=flush_every,
    )


def _rows(tmp_path: Path) -> list[str]:
    return (tmp_path / "cam.h264.capture_ns.csv").read_text().splitlines()


def test_waits_for_keyframe(tmp_path):
    w = _writer(tmp_path)
    w.write_au(DELTA, 1, keyframe=False)
    w.write_au(DELTA, 2, keyframe=False)
    w.write_au(KEY, 3, keyframe=True)
    w.write_au(DELTA, 4, keyframe=False)
    stats = w.close()
    assert (tmp_path / "cam.h264").read_bytes() == KEY + DELTA
    assert stats.skipped_before_keyframe == 2
    assert stats.frames == 2


def test_sidecar_rows_use_exact_pts(tmp_path):
    table = {10: 1000, 20: 2000}
    w = _writer(tmp_path, lookup=table.get)
    w.write_au(KEY, 10, keyframe=True)
    w.write_au(DELTA, 15, keyframe=False)
    w.write_au(DELTA, 20, keyframe=False)
    stats = w.close()
    assert _rows(tmp_path) == ["frame_idx,capture_ns", "0,1000", "1,", "2,2000"]
    assert stats.missing_capture_ns == 1
    assert stats.first_capture_ns == 1000
    assert stats.last_capture_ns == 2000


def test_sidecar_flushed_without_close(tmp_path):
    w = _writer(tmp_path, lookup=lambda pts: pts * 100, flush_every=2)
    w.write_au(KEY, 1, keyframe=True)
    w.write_au(DELTA, 2, keyframe=False)
    assert _rows(tmp_path) == ["frame_idx,capture_ns", "0,100", "1,200"]
    assert (tmp_path / "cam.h264").read_bytes() == KEY + DELTA
    w.close()


class _FakeMap:
    def __init__(self, data: bytes):
        self.data = data


class _FakeBuffer:
    def __init__(self, data: bytes, pts: int):
        self._data = data
        self.pts = pts

    def map(self, flags):
        return True, _FakeMap(self._data)

    def unmap(self, mapinfo):
        pass


class _FakeInfo:
    def __init__(self, buffer):
        self._buffer = buffer

    def get_buffer(self):
        return self._buffer


def test_extractor_exact_has_no_fallback():
    capture_ns = 0x1122334455667788
    sei = bytes([0x06, 0x05, 0x18]) + SEI_UUID + capture_ns.to_bytes(8, "big") + b"\x80"
    ex = CaptureTimestampExtractor()
    ex._on_buffer(None, _FakeInfo(_FakeBuffer(sei, 900)))
    assert ex.capture_ns_exact(900) == capture_ns
    assert ex.capture_ns_exact(1800) is None
    assert ex.capture_ns_exact(None) is None
    # The display path keeps its fallback.
    assert ex.capture_ns_for(1800) == capture_ns
