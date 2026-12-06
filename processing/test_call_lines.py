import sys
import tempfile
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent / "tools"))
import call_lines  # noqa: E402
from calibration import save_calibration  # noqa: E402
from test_bounce_2d import bouncing_track  # noqa: E402
from test_line_judge import make_cal  # noqa: E402


def make_synthetic_take(tmpdir):
    """Take with bouncing tracks on cameras 0 and 1, calibration for cam0 only.
    Returns (take_dir, calib_dir)."""
    tmpdir = Path(tmpdir)
    take, calib = tmpdir / "take", tmpdir / "calib"
    (take / "analysis").mkdir(parents=True)
    calib.mkdir()
    frames = []
    for cam in (0, 1):
        df = bouncing_track(seed=cam)
        df["camera_id"] = cam
        df["kind"] = "moving"
        df["conf"] = 1.0
        df["track_id"] = 1
        frames.append(df)
    pd.concat(frames)[["camera_id", "frame", "kind", "cx", "cy", "conf",
                       "track_id"]].to_csv(take / "analysis/moving.csv", index=False)
    pd.DataFrame({"rally": [1], "start": [0], "end": [1000]}).to_csv(
        take / "analysis/rallies.csv", index=False)
    save_calibration(make_cal(0), calib / "cam0.json")
    return take, calib


class TestCallLines(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.take, self.calib = make_synthetic_take(self._tmp.name)

    def test_run_writes_outputs_with_columns(self):
        s = call_lines.run(self.take, self.calib)
        df = pd.read_csv(self.take / "analysis/calls.csv")
        self.assertEqual(list(df.columns[:13]), [
            "event", "rally", "t", "half", "cams", "x", "z", "spread",
            "agree_min_spread", "agree_offset", "signed_distance", "call", "flags"])
        self.assertIn("x_cam0", df.columns)
        self.assertIn("z_cam5", df.columns)
        self.assertGreaterEqual(len(df), 1)
        self.assertEqual(s["n_events"], len(df))
        self.assertTrue((self.take / "analysis/court_map.png").exists())

    def test_missing_calibration_camera_skipped(self):
        s = call_lines.run(self.take, self.calib)
        self.assertEqual(s["cameras_missing_calibration"], [1])
        self.assertNotIn(1, s["cameras_used"])
        self.assertEqual(s["cameras_used"], [0])
        self.assertEqual(set(s["camera_weight"]), {0})


if __name__ == "__main__":
    unittest.main()
