import contextlib
import io
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

from linecaller.core.timebase import (
    ratio,
    scale_accel,
    scale_count,
    scale_rate,
    scale_window,
    take_fps,
)


def write_video(path, fps, n=5):
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (64, 48))
    for _ in range(n):
        w.write(np.zeros((48, 64, 3), np.uint8))
    w.release()


class ScaleTest(unittest.TestCase):
    def test_identity_at_30(self):
        for n in (1, 3, 5, 45):
            self.assertEqual(scale_count(n, 30.0), n)
        self.assertEqual(scale_window(4.0, 30.0), 4.0)
        self.assertEqual(scale_rate(1.5, 30.0), 1.5)
        self.assertEqual(scale_accel(6.0, 30.0), 6.0)

    def test_60fps(self):
        self.assertEqual(scale_count(3, 60), 6)
        self.assertEqual(scale_window(1.0, 60), 2.0)
        self.assertEqual(scale_rate(1.5, 60), 0.75)
        self.assertEqual(scale_accel(6.0, 60), 1.5)

    def test_odd_rates(self):
        self.assertEqual(scale_count(5, 59.94), 10)
        self.assertEqual(scale_count(1, 25), 1)

    def test_bad_fps_raises(self):
        for f in (0, -30, float("nan"), float("inf")):
            self.assertRaises(ValueError, ratio, f)


class TakeFpsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_take_fps_no_videos_falls_back(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(take_fps(self.dir), 30.0)
        self.assertIn("30", err.getvalue())

    def test_take_fps_reads_videos(self):
        write_video(self.dir / "camera_0_X.mp4", 60)
        write_video(self.dir / "camera_1_X.mp4", 60)
        self.assertEqual(take_fps(self.dir), 60.0)

    def test_take_fps_mixed_raises(self):
        write_video(self.dir / "camera_0_X.mp4", 30)
        write_video(self.dir / "camera_1_X.mp4", 60)
        with self.assertRaisesRegex(ValueError, "camera_1.*60"):
            take_fps(self.dir)


if __name__ == "__main__":
    unittest.main()
