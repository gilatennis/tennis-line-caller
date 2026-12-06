import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parent / "tools"))
import call_lines  # noqa: E402
import render_demo  # noqa: E402
from test_call_lines import make_synthetic_take  # noqa: E402


def write_black(path, n=60):
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30, (1280, 720))
    for _ in range(n):
        w.write(np.zeros((720, 1280, 3), np.uint8))
    w.release()


class TestRenderDemo(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.take, self.calib = make_synthetic_take(self._tmp.name)
        for cam in range(6):
            write_black(self.take / f"camera_{cam}_TEST.mp4")
        call_lines.run(self.take, self.calib)

    def test_render_frame_count_and_size(self):
        out = self.take / "analysis/demo.mp4"
        n = render_demo.render(self.take, self.calib, out, 0, 60)
        self.assertEqual(n, 60)
        cap = cv2.VideoCapture(str(out))
        self.assertEqual((int(cap.get(3)), int(cap.get(4))), (1740, 540))

    def test_missing_video_does_not_crash(self):
        (self.take / "camera_5_TEST.mp4").unlink()
        out = self.take / "analysis/demo2.mp4"
        self.assertEqual(render_demo.render(self.take, self.calib, out, 10, 30), 20)


if __name__ == "__main__":
    unittest.main()
