import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "tools"))
from calibration import save_calibration  # noqa: E402
from replay_fixtures import fast_rally_dets, make_cal  # noqa: E402
from replay_session import ReplaySession  # noqa: E402


def make_take(d, with_dets=True):
    take, calib = Path(d) / "take", Path(d) / "calib"
    (take / "analysis").mkdir(parents=True)
    calib.mkdir()
    if with_dets:
        fast_rally_dets().to_csv(take / "analysis/detections.csv", index=False)
    for c in (0, 1):
        save_calibration(make_cal(c), calib / f"cam{c}.json")
    return take, calib


class TestReplaySession(unittest.TestCase):
    def test_steps_yield_every_frame_then_finish(self):
        with tempfile.TemporaryDirectory() as d:
            take, calib = make_take(d)
            s = ReplaySession(take, calib, mode="singles", fps=30.0)
            frames = [f for f, _ in s.steps()]
        self.assertEqual(frames, list(range(s.n_frames)) + [s.n_frames])

    def test_steps_calls_match_fixture_expectation(self):
        with tempfile.TemporaryDirectory() as d:
            take, calib = make_take(d)
            s = ReplaySession(take, calib, mode="singles", fps=30.0)
            anns = [a for _, step in s.steps() for a in step]
        self.assertEqual([a.call.call for a in anns], ["IN", "OUT"])
        self.assertEqual(s.cameras, [0, 1])
        self.assertEqual(sorted(s.cals), [0, 1])

    def test_missing_detections_raises(self):
        with tempfile.TemporaryDirectory() as d:
            take, calib = make_take(d, with_dets=False)
            with self.assertRaises(FileNotFoundError) as cm:
                ReplaySession(take, calib, mode="singles", fps=30.0)
        self.assertIn("detections.csv", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
