#!/usr/bin/env python3
"""Tests for full-rate synchronized recording with capture_ns sidecars.

Runs the real TimestampGridSynchronizer -> StreamPipeline -> RecordingManager
chain on synthetic frames (no cameras), then checks the MP4s and sidecars on
disk.
"""

import csv
import os
import tempfile
import unittest
from dataclasses import dataclass
from typing import Optional
from unittest import mock

import cv2
import numpy as np

from linecaller.live import synchronizer as sync_mod
from linecaller.live.recorder import RecordingManager
from linecaller.live.stream_pipeline import StreamPipeline
from linecaller.live.synchronizer import TimestampGridSynchronizer

SLOT_60 = 16_666_667
BASE = 1_800_000_000_000_000_000 // SLOT_60 * SLOT_60  # slot-aligned wall time


@dataclass
class _Frame:
    camera_id: int
    data: Optional[np.ndarray]
    capture_ns: Optional[int]


@dataclass
class _Cam:
    id: int
    position: str


def _img(cam: int, idx: int) -> np.ndarray:
    img = np.zeros((48, 64, 3), dtype=np.uint8)
    img[:, :] = (cam * 40 + idx) % 256
    return img


class GridToleranceTest(unittest.TestCase):
    def test_default_tolerance_is_half_slot(self):
        g = TimestampGridSynchronizer(slot_duration_ns=SLOT_60)
        self.assertEqual(g.max_delta_ns, SLOT_60 // 2)
        self.assertAlmostEqual(g.output_fps, 60.0, places=3)

    def test_slow_camera_does_not_drift_into_wrong_slots(self):
        """A 30fps camera on a 60fps grid fills every other slot, in place."""
        g = TimestampGridSynchronizer(slot_duration_ns=SLOT_60, watermark_delay_ns=0)
        n_slots = 60
        for i in range(n_slots):
            g.on_frame(_Frame(0, _img(0, i), BASE + i * SLOT_60 + 3_000_000))
        for i in range(0, n_slots, 2):
            g.on_frame(_Frame(1, _img(1, i), BASE + i * SLOT_60 + 5_000_000))
        groups = g.flush()
        self.assertEqual(len(groups), n_slots)
        for k, grp in enumerate(groups):
            slot_start = BASE + k * SLOT_60
            self.assertIsNotNone(grp[0])
            self.assertTrue(slot_start <= grp[0].capture_ns < slot_start + SLOT_60)
            if k % 2 == 0:
                self.assertIsNotNone(grp[1], f"slot {k}")
                self.assertTrue(slot_start <= grp[1].capture_ns < slot_start + SLOT_60)
            else:
                self.assertIsNone(grp[1], f"slot {k} should be a gap, not a stolen frame")


class DataWatermarkTest(unittest.TestCase):
    """File playback: capture_ns is file time, so no wall-clock watermark."""

    def test_finalizes_only_slots_every_camera_has_passed(self):
        g = TimestampGridSynchronizer(slot_duration_ns=SLOT_60, wall_clock=False)
        for i in range(10):
            g.on_frame(_Frame(0, _img(0, i), i * SLOT_60 + 1_000_000))
        for i in range(4):
            g.on_frame(_Frame(1, _img(1, i), i * SLOT_60 + 2_000_000))
        groups = g.get_synchronized_frames()
        # cam1 is at slot 3, so only slots 0..2 are known complete.
        self.assertEqual(len(groups), 3)
        self.assertTrue(all(grp[0] is not None and grp[1] is not None for grp in groups))
        self.assertEqual(len(g.flush()), 7)

    def test_waits_until_every_camera_has_a_frame(self):
        g = TimestampGridSynchronizer(slot_duration_ns=SLOT_60, wall_clock=False)
        g.on_frame(_Frame(0, _img(0, 0), 5 * SLOT_60))
        g._buffers[1] = __import__("collections").deque()  # cam1 known, empty
        self.assertEqual(g.get_synchronized_frames(), [])


class _FakeReceiver:
    receivers: dict = {}

    def __init__(self, pending):
        self.pending = pending  # list of frames delivered on the next update

    def update_frames(self, synchronizer):
        for f in self.pending:
            synchronizer.on_frame(f)
        self.pending = []


class _FakeDisplay:
    def __init__(self):
        self.renders = 0

    def render_and_poll_key(self, frames, recording_elapsed, detections):
        self.renders += 1
        return -1


class FullRateRecordingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _record(self, frames, cams, now_ns):
        grid = TimestampGridSynchronizer(slot_duration_ns=SLOT_60)
        recorder = RecordingManager(base_dir=self.tmp.name)
        display = _FakeDisplay()
        pipeline = StreamPipeline(_FakeReceiver(frames), recorder, display, grid, live=False)
        path = recorder.start_recording(cams, fps=pipeline.recording_fps())
        # One display tick finalizes every slot behind the watermark.
        with mock.patch.object(sync_mod.time, "time_ns", return_value=now_ns):
            pipeline.tick()
        pipeline.flush_recording()
        recorder.stop_recording()
        return path, display

    def test_records_every_slot_at_60fps_with_sidecar(self):
        cams = [_Cam(0, "A"), _Cam(1, "B"), _Cam(2, "C")]
        n = 120  # 2 seconds
        frames = []
        rng = np.random.default_rng(0)
        for i in range(n):
            t = BASE + i * SLOT_60
            # cam0: on time. cam1: +6ms phase with jitter. cam2: drops every 10th.
            frames.append(_Frame(0, _img(0, i), t + 1_000_000))
            frames.append(_Frame(1, _img(1, i), t + 6_000_000 + int(rng.integers(-2e6, 2e6))))
            if i % 10 != 5:
                frames.append(_Frame(2, _img(2, i), t + 4_000_000))

        # Clock just past the last frame (as live): the tick finalizes slots behind
        # the 400ms watermark, and flush_recording() writes the rest on stop.
        path, display = self._record(frames, cams, now_ns=BASE + n * SLOT_60)

        # One render per tick even though many groups were finalized.
        self.assertEqual(display.renders, 1)

        for cam in cams:
            mp4 = os.path.join(path, f"camera_{cam.id}_{cam.position}.mp4")
            cap = cv2.VideoCapture(mp4)
            count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            fps = cap.get(cv2.CAP_PROP_FPS)
            cap.release()
            self.assertEqual(count, n, f"cam{cam.id} frame count")
            self.assertAlmostEqual(fps, 60.0, delta=0.01)

            sidecar = mp4[:-4] + ".capture_ns.csv"
            with open(sidecar) as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), n)
            for k, row in enumerate(rows):
                self.assertEqual(int(row["frame_idx"]), k)
                slot_start = BASE + k * SLOT_60
                if cam.id == 2 and k % 10 == 5:
                    self.assertEqual(row["capture_ns"], "", f"cam2 frame {k} should be missing")
                    continue
                ts = int(row["capture_ns"])
                self.assertTrue(
                    slot_start <= ts < slot_start + SLOT_60,
                    f"cam{cam.id} frame {k}: capture_ns outside its slot",
                )

    def test_missing_frame_is_black_in_video(self):
        cams = [_Cam(0, "A"), _Cam(1, "B")]
        frames = [
            _Frame(0, _img(0, 0) + 200, BASE + 1_000_000),
            _Frame(1, _img(1, 0) + 200, BASE + 1_000_000),
            _Frame(0, _img(0, 1) + 200, BASE + SLOT_60 + 1_000_000),
            # cam1 missing for slot 1
        ]
        path, _ = self._record(frames, cams, now_ns=BASE + 2 * SLOT_60)
        cap = cv2.VideoCapture(os.path.join(path, "camera_1_B.mp4"))
        ok0, f0 = cap.read()
        ok1, f1 = cap.read()
        cap.release()
        self.assertTrue(ok0 and ok1)
        self.assertGreater(f0.mean(), 150)
        self.assertLess(f1.mean(), 10)


if __name__ == "__main__":
    unittest.main()
