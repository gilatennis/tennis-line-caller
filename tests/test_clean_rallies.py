import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from linecaller.calls import clean_rallies


class RallyThresholdsTest(unittest.TestCase):
    def test_full_rig_unchanged(self):
        for n in (4, 5, 6):
            self.assertEqual(clean_rallies.rally_thresholds(n), (clean_rallies.MIN_CAMS, clean_rallies.MIN_RALLY_CAMS))

    def test_one_half_needs_two_of_its_three_cameras(self):
        # live calling runs one half (3 cameras): one camera with a poor view must not hold a rally back
        self.assertEqual(clean_rallies.rally_thresholds(3), (2, 2))

    def test_two_cameras_can_still_find_rallies(self):
        self.assertEqual(clean_rallies.rally_thresholds(2), (2, 2))

    def test_one_camera(self):
        self.assertEqual(clean_rallies.rally_thresholds(1), (1, 1))


def seen_block(start, end, n_frames, n_cams=3):
    seen = np.zeros((n_cams, n_frames), bool)
    seen[:, start:end] = True
    return seen


PINNED_30 = (90, 210)  # what find_rallies returned for frames 100..200 before fps was added


class FindRalliesTest(unittest.TestCase):
    def test_find_rallies_30fps(self):
        self.assertEqual(clean_rallies.find_rallies(seen_block(100, 200, 400), 30.0), [PINNED_30])

    def test_find_rallies_60fps_same_seconds(self):
        ((s, e),) = clean_rallies.find_rallies(seen_block(200, 400, 800), 60.0)
        self.assertLessEqual(abs(s - 2 * PINNED_30[0]), 1)
        self.assertLessEqual(abs(e - 2 * PINNED_30[1]), 1)

    def test_short_rally_dropped_by_time(self):
        # 0.7 s of play: smoothing adds 2*SMOOTH -> 41 / 82 frames, under MIN_LEN 45 / 90
        self.assertEqual(clean_rallies.find_rallies(seen_block(100, 121, 400), 30.0), [])
        self.assertEqual(clean_rallies.find_rallies(seen_block(200, 242, 800), 60.0), [])


class FastFramesTest(unittest.TestCase):
    def test_fast_frames_scaled_speed(self):
        f = np.arange(0, 11)
        d60 = pd.DataFrame({"frame": f, "cx": 100 + 4.0 * f, "cy": 300.0})  # 4 px/frame at 60 fps
        self.assertTrue(clean_rallies.fast_frames(d60, 60.0))
        self.assertFalse(clean_rallies.fast_frames(d60, 30.0))


class ScriptTest(unittest.TestCase):
    def test_module_runs_from_another_directory(self):
        with tempfile.TemporaryDirectory() as d:
            f = np.arange(0, 120)
            rows = pd.DataFrame(
                {
                    "frame": np.tile(f, 3),
                    "camera_id": np.repeat([0, 1, 2], len(f)),
                    "cx": np.tile(100 + 5.0 * f, 3),
                    "cy": 300.0,
                    "kind": "det",
                    "conf": 0.9,
                    "track_id": 1,
                }
            )
            rows.to_csv(Path(d) / "detections.csv", index=False)
            r = subprocess.run(
                [sys.executable, "-m", "linecaller.calls.clean_rallies", d, "60"], cwd=d, capture_output=True, text=True
            )
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue((Path(d) / "rallies.csv").exists())

    def test_main_without_fps_uses_take_rate(self):
        with tempfile.TemporaryDirectory() as d:
            take = Path(d)
            ana = take / "analysis"
            ana.mkdir()
            f = np.arange(0, 3600)
            rows = pd.DataFrame(
                {
                    "frame": np.tile(f, 3),
                    "camera_id": np.repeat([0, 1, 2], len(f)),
                    "cx": np.tile(100 + 5.0 * (f % 200), 3),
                    "cy": 300.0,
                    "kind": "det",
                    "conf": 0.9,
                    "track_id": 1,
                }
            )
            rows.to_csv(ana / "detections.csv", index=False)
            asked = []
            out = io.StringIO()
            with (
                mock.patch.object(clean_rallies, "take_fps", lambda p: asked.append(Path(p)) or 60.0, create=True),
                mock.patch.object(sys, "argv", ["clean_rallies", str(ana)]),
                contextlib.redirect_stdout(out),
            ):
                clean_rallies.main()
            self.assertEqual(asked, [take])
            self.assertIn("3600 frames (1.0 min)", out.getvalue())


if __name__ == "__main__":
    unittest.main()
