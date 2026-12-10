#!/usr/bin/env python3
"""Unit tests for SEI capture-timestamp parsing and frame synchronization.

Pure logic only — no camera or GStreamer runtime required.
"""

import unittest
from dataclasses import dataclass
from typing import Optional
from unittest import mock

from linecaller.live import synchronizer as sync_mod
from linecaller.live.sei_timestamp import SEI_UUID, de_emulate, parse_sei_capture_ns
from linecaller.live.synchronizer import (
    MedianTargetSynchronizer,
    TimestampGridSynchronizer,
)


def _apply_emulation_prevention(data: bytes) -> bytes:
    """Mirror cameras_cpp apply_emulation_prevention (capture_timestamp.cpp)."""
    out = bytearray()
    zc = 0
    for b in data:
        if zc >= 2 and b <= 0x03:
            out.append(0x03)
            zc = 0
        out.append(b)
        zc = zc + 1 if b == 0x00 else 0
    return bytes(out)


def build_sei_nal(capture_ns: int, uuid: bytes = SEI_UUID) -> bytes:
    """Mirror cameras_cpp build_capture_timestamp_sei: bare SEI NAL (header 0x06)."""
    rbsp = bytearray()
    rbsp.append(0x05)  # payload_type = user_data_unregistered
    rbsp.append(0x18)  # payload_size = 16 (UUID) + 8 (capture_ns)
    rbsp += uuid
    rbsp += capture_ns.to_bytes(8, "big")
    rbsp.append(0x80)  # rbsp_trailing_bits
    return bytes([0x06]) + _apply_emulation_prevention(rbsp)


class SeiParsingTest(unittest.TestCase):
    def test_round_trip(self):
        capture_ns = 1_735_800_000_000_000_000
        nal = build_sei_nal(capture_ns)
        self.assertEqual(parse_sei_capture_ns(nal), capture_ns)

    def test_emulation_prevention_is_introduced_and_reversed(self):
        # The UUID's trailing "...\0\0\0\0\0\1" forces at least one 0x03 escape.
        nal = build_sei_nal(0)
        self.assertIn(b"\x00\x00\x03", nal)
        self.assertEqual(parse_sei_capture_ns(nal), 0)

    def test_de_emulate_reverses_escape(self):
        raw = bytes([0x00, 0x00, 0x03, 0xC3, 0x0A])
        rbsp = de_emulate(raw)
        self.assertEqual(rbsp, bytes([0x00, 0x00, 0xC3, 0x0A]))

    def test_non_matching_payload_returns_none(self):
        self.assertIsNone(parse_sei_capture_ns(b"\x00\x01\x02\x03"))
        foreign = bytes([0x06, 0x05, 0x18]) + b"\x00" * 26
        self.assertIsNone(parse_sei_capture_ns(foreign))


@dataclass
class _Frame:
    camera_id: int
    data: object
    capture_ns: Optional[int] = None


class MedianTargetSynchronizerTest(unittest.TestCase):
    def _group(self, sync):
        groups = sync.get_synchronized_frames()
        self.assertEqual(len(groups), 1)
        return groups[0]

    def test_returns_group_at_median_target(self):
        sync = MedianTargetSynchronizer()
        sync.on_frame(_Frame(0, "a0", 1_000))
        sync.on_frame(_Frame(1, "b0", 1_100))
        frames = self._group(sync)
        self.assertEqual(frames[0].data, "a0")
        self.assertEqual(frames[1].data, "b0")

    def test_stale_camera_reports_none(self):
        sync = MedianTargetSynchronizer(max_delta_ns=50_000_000)
        sync.on_frame(_Frame(0, "a0", 1_000_000))        # ~1s behind target
        sync.on_frame(_Frame(1, "b0", 1_000_000_000))    # target time
        frames = self._group(sync)
        self.assertIsNone(frames[0])
        self.assertEqual(frames[1].data, "b0")

    def test_picks_closest_frame_to_target(self):
        sync = MedianTargetSynchronizer()
        # cam0 has frames at 0/1/2; cam1 latest 3, cam2 latest 4 -> median 3.
        sync.on_frame(_Frame(0, "f0", 0))
        sync.on_frame(_Frame(0, "f1", 1))
        sync.on_frame(_Frame(0, "f2", 2))
        sync.on_frame(_Frame(1, "b0", 3))
        sync.on_frame(_Frame(2, "c0", 4))
        frames = self._group(sync)
        self.assertEqual(frames[0].data, "f2")  # nearest cam0 frame to target 3

    def test_window_pruning_keeps_recent_frames(self):
        sync = MedianTargetSynchronizer(window_s=1.0)
        for i in range(10):
            sync.on_frame(_Frame(0, f"f{i}", i * 200_000_000))
        buf = sync._buffers[0]
        self.assertLessEqual(len(buf), 6)  # 1.0s window at 0.2s steps
        self.assertEqual(buf[-1].capture_ns, 9 * 200_000_000)

    def test_no_frames_returns_empty_group(self):
        sync = MedianTargetSynchronizer()
        self.assertEqual(sync.get_synchronized_frames(), [{}])

    def test_flush_is_noop(self):
        sync = MedianTargetSynchronizer()
        sync.on_frame(_Frame(0, "a0", 1_000))
        self.assertEqual(sync.flush(), [])


# --- TimestampGridSynchronizer -------------------------------------------------

# A base timestamp chosen divisible by SLOT so slot boundaries are predictable.
_GRID_BASE = 1_000_000_000_000
_SLOT = 10_000_000  # 10 ms slots (test reads easier than 1/60 s)
_WATERMARK = 100_000_000  # 100 ms


class TimestampGridSynchronizerTest(unittest.TestCase):
    def _grid(self, **kwargs):
        kwargs.setdefault("slot_duration_ns", _SLOT)
        kwargs.setdefault("watermark_delay_ns", _WATERMARK)
        kwargs.setdefault("max_delta_ns", 50_000_000)
        return TimestampGridSynchronizer(**kwargs)

    def _patch_now(self, now_ns):
        return mock.patch.object(sync_mod.time, "time_ns", return_value=now_ns)

    def test_no_frames_returns_empty(self):
        sync = self._grid()
        self.assertEqual(sync.get_synchronized_frames(), [])

    def test_waits_for_watermark(self):
        sync = self._grid()
        sync.on_frame(_Frame(0, "a0", _GRID_BASE + 2_000_000))
        sync.on_frame(_Frame(1, "b0", _GRID_BASE + 3_000_000))
        # now == base -> watermark is before slot 0 -> nothing finalized yet.
        with self._patch_now(_GRID_BASE):
            self.assertEqual(sync.get_synchronized_frames(), [])

    def test_emits_group_once_watermark_passes(self):
        sync = self._grid()
        sync.on_frame(_Frame(0, "a0", _GRID_BASE + 2_000_000))
        sync.on_frame(_Frame(1, "b0", _GRID_BASE + 3_000_000))
        with self._patch_now(_GRID_BASE + _WATERMARK + 1):
            groups = sync.get_synchronized_frames()
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0][0].data, "a0")
        self.assertEqual(groups[0][1].data, "b0")

    def test_missing_camera_gets_none(self):
        sync = self._grid()
        # cam0 only; cam1 never delivers.
        sync.on_frame(_Frame(0, "a0", _GRID_BASE + 2_000_000))
        with self._patch_now(_GRID_BASE + _WATERMARK + 1):
            groups = sync.get_synchronized_frames()
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0][0].data, "a0")
        self.assertIsNone(groups[0].get(1))

    def test_far_frame_is_rejected(self):
        sync = self._grid()
        # cam0 frame 200ms from the slot midpoint -> outside max_delta (50ms).
        sync.on_frame(_Frame(0, "a0", _GRID_BASE + 200_000_000))
        sync.on_frame(_Frame(1, "b0", _GRID_BASE + 3_000_000))
        with self._patch_now(_GRID_BASE + _WATERMARK + 1):
            groups = sync.get_synchronized_frames()
        self.assertIsNone(groups[0][0])
        self.assertEqual(groups[0][1].data, "b0")

    def test_multiple_slots_finalized_in_one_call(self):
        sync = self._grid()
        sync.on_frame(_Frame(0, "s0", _GRID_BASE + 2_000_000))
        sync.on_frame(_Frame(0, "s1", _GRID_BASE + _SLOT + 2_000_000))
        with self._patch_now(_GRID_BASE + _WATERMARK + _SLOT + 1):
            groups = sync.get_synchronized_frames()
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0][0].data, "s0")
        self.assertEqual(groups[1][0].data, "s1")

    def test_frame_consumed_so_not_reused(self):
        # A frame in slot 0 must not be re-emitted for the empty slot 1.
        sync = self._grid()
        sync.on_frame(_Frame(0, "only", _GRID_BASE + 2_000_000))
        with self._patch_now(_GRID_BASE + _WATERMARK + 2 * _SLOT + 1):
            groups = sync.get_synchronized_frames()
        self.assertEqual(groups[0][0].data, "only")
        self.assertIsNone(groups[1][0])

    def test_flush_drains_remaining_slots(self):
        sync = self._grid()
        sync.on_frame(_Frame(0, "s0", _GRID_BASE + 2_000_000))
        # No watermark advance -> get() yields nothing...
        with self._patch_now(_GRID_BASE):
            self.assertEqual(sync.get_synchronized_frames(), [])
        # ...but flush() finalizes everything still buffered.
        groups = sync.flush()
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0][0].data, "s0")

    def test_reset_clears_state(self):
        sync = self._grid()
        sync.on_frame(_Frame(0, "s0", _GRID_BASE + 2_000_000))
        sync.reset()
        self.assertEqual(sync.get_synchronized_frames(), [])


if __name__ == "__main__":
    unittest.main()
