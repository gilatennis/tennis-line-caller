import tempfile
import unittest
from pathlib import Path

from linecaller.calls.replay_session import ReplaySession
from linecaller.core.calibration import save_calibration
from linecaller.testing import fast_rally_dets, make_cal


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


class TestAlternateDetections(unittest.TestCase):
    def test_cache_frames_reads_given_path(self):
        import pandas as pd

        from linecaller.calls.replay_session import cache_frames

        with tempfile.TemporaryDirectory() as d:
            take, _ = make_take(d, with_dets=False)
            cols = ["camera_id", "frame", "kind", "cx", "cy", "conf", "track_id"]
            pd.DataFrame([[0, 0, "det", 1.0, 1.0, 0.9, ""]], columns=cols).to_csv(
                take / "analysis/detections.csv", index=False
            )
            alt = take / "analysis/bench/x/detections.csv"
            alt.parent.mkdir(parents=True)
            pd.DataFrame([[0, 0, "det", 500.0, 400.0, 0.8, ""]], columns=cols).to_csv(alt, index=False)
            _, _, it = cache_frames(take, detections_path=alt)
            got = list(it)
        self.assertEqual(got, [(0, {0: [(500.0, 400.0, 0.8)]})])

    def test_session_replays_the_given_file(self):
        with tempfile.TemporaryDirectory() as d:
            take, calib = make_take(d, with_dets=False)
            alt = take / "analysis/bench/x/detections.csv"
            alt.parent.mkdir(parents=True)
            fast_rally_dets().to_csv(alt, index=False)
            s = ReplaySession(take, calib, mode="singles", fps=30.0, detections_path=alt)
            anns = [a for _, step in s.steps() for a in step]
        self.assertEqual([a.call.call for a in anns], ["IN", "OUT"])
