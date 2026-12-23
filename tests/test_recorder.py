#!/usr/bin/env python3
"""Recording manager (raw stream per camera), signal handling, and grid rules."""

import io
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from unittest import mock

import numpy as np

from linecaller.live.raw_recorder import RawStats
from linecaller.live.recorder import RecordingManager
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


class _FakeCameraReceiver:
    def __init__(self, stats: RawStats):
        self.stats = stats
        self.paths: Optional[tuple] = None

    def start_recording(self, h264_path, sidecar_path):
        self.paths = (h264_path, sidecar_path)

    def stop_recording(self) -> RawStats:
        return self.stats


class _FakeMulti:
    def __init__(self, receivers):
        self.receivers = receivers


class RawRecordingManagerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def _start(self, stats=None):
        cams = [_Cam(0, "BASELINE_NEAR"), _Cam(1, "NET_FAR_LEFT")]
        fakes = {c.id: _FakeCameraReceiver(stats or RawStats(0, 0, 0, None, None)) for c in cams}
        recorder = RecordingManager(base_dir=self.tmp.name)
        path = recorder.start_recording(cams, _FakeMulti(fakes))
        return recorder, path, fakes

    def test_start_creates_raw_paths_per_camera(self):
        recorder, path, fakes = self._start()
        self.assertTrue(recorder.is_recording)
        raw = Path(path) / "raw"
        self.assertEqual(
            fakes[0].paths, (raw / "camera_0_BASELINE_NEAR.h264", raw / "camera_0_BASELINE_NEAR.capture_ns.csv")
        )
        self.assertEqual(fakes[1].paths[0], raw / "camera_1_NET_FAR_LEFT.h264")
        # <base>/<date>/<time>
        self.assertEqual(Path(path).parent.parent, Path(self.tmp.name))

    def test_stop_returns_session_and_stats(self):
        stats = RawStats(
            frames=600,
            skipped_before_keyframe=12,
            missing_capture_ns=3,
            first_capture_ns=0,
            last_capture_ns=9_983_333_333,
        )
        recorder, path, _ = self._start(stats)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(recorder.stop_recording(), path)
        self.assertFalse(recorder.is_recording)
        text = out.getvalue()
        self.assertIn("cam0: 600 frames", text)
        self.assertIn("60.0 fps", text)  # 599 intervals over 9.983 s
        self.assertIn("3 without capture_ns", text)
        self.assertIsNone(recorder.stop_recording())


class AlignAfterStopTest(unittest.TestCase):
    def test_align_runs_in_its_own_session(self):
        # Ctrl-C in the terminal right after a take must not kill the alignment.
        from linecaller.live import main as main_mod
        from linecaller.live.prepare import video_state

        program = mock.Mock()
        program.config.stream_fps = None
        with tempfile.TemporaryDirectory() as take:
            program.recorder.is_recording = False
            program.config.simulate = False
            program.recorder.start_recording.return_value = take
            program.recorder.stop_recording.return_value = take
            main_mod.ProcessingProgram._toggle_recording(program)
            self.assertEqual(video_state(take), "preparing")  # the app must not offer to prepare it now
            with mock.patch("linecaller.live.prepare.subprocess.Popen") as popen, redirect_stdout(io.StringIO()):
                main_mod.ProcessingProgram._stop_recording(program)
        args, kwargs = popen.call_args
        self.assertIn("linecaller.tools.align_take", args[0])
        self.assertTrue(kwargs.get("start_new_session"))


class SignalHandlerTest(unittest.TestCase):
    def test_signal_handler_requests_quit_without_exit(self):
        from linecaller.live.main import AppState, _signal_handler

        program = mock.Mock()
        with redirect_stdout(io.StringIO()):
            _signal_handler(2, None, program)
        self.assertEqual(program.state, AppState.QUIT)

    def test_signal_handler_breaks_out_of_stdin_wait(self):
        from linecaller.live.main import AppState, _signal_handler

        program = mock.Mock()
        program.state = AppState.STOPPED
        with redirect_stdout(io.StringIO()), self.assertRaises(KeyboardInterrupt):
            _signal_handler(2, None, program)
        self.assertEqual(program.state, AppState.QUIT)


if __name__ == "__main__":
    unittest.main()
