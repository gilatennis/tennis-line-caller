import json
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from linecaller.core import schema
from linecaller.core.calibration import save_calibration
from linecaller.testing import fast_rally_dets, make_cal
from linecaller.tools import replay_take


class TestReplayTake(unittest.TestCase):
    def test_cache_source_yields_every_frame_in_order(self):
        with tempfile.TemporaryDirectory() as d:
            take = Path(d)
            (take / "analysis").mkdir()
            pd.DataFrame(
                [
                    (0, 0, "det", 1.0, 2.0, 0.9, ""),
                    (1, 3, "det", 5.0, 6.0, 0.8, ""),
                    (1, 3, "confirmed", 5.0, 6.0, 0.8, 7),
                    (0, 5, "tentative", 1, 1, 0.1, 2),
                ],
                columns=schema.names(schema.DETECTIONS),
            ).to_csv(take / "analysis/detections.csv", index=False)
            n_frames, cams, frames = replay_take.cache_frames(take)
            got = list(frames)
        self.assertEqual(n_frames, 6)  # last frame + 1 over all row kinds
        self.assertEqual(cams, [0, 1])
        self.assertEqual([f for f, _ in got], [0, 1, 2, 3, 4, 5])
        self.assertEqual(got[0][1], {0: [(1.0, 2.0, 0.9)]})
        self.assertEqual(got[3][1], {1: [(5.0, 6.0, 0.8)]})
        self.assertEqual(got[1][1], {})

    def test_writes_calls_and_summary(self):
        with tempfile.TemporaryDirectory() as d:
            take, calib = Path(d) / "take", Path(d) / "calib"
            (take / "analysis").mkdir(parents=True)
            calib.mkdir()
            fast_rally_dets().to_csv(take / "analysis/detections.csv", index=False)
            for c in (0, 1):
                save_calibration(make_cal(c), calib / f"cam{c}.json")
            s = replay_take.run(take, calib, mode="singles", fps=30.0, quiet=True)
            calls = pd.read_csv(take / "analysis/replay/calls.csv")
            summary = json.loads((take / "analysis/replay/summary.json").read_text())
        self.assertEqual(len(calls), 2)
        self.assertIn("emit_frame", calls.columns)
        self.assertIn("delay_s", calls.columns)
        self.assertEqual(list(calls.call), ["IN", "OUT"])
        self.assertEqual(summary["n_events"], 2)
        self.assertEqual(s["n_events"], 2)
        for k in ("delay_median_s", "delay_p95_s", "delay_max_s", "speed_x_realtime"):
            self.assertIn(k, summary)

    def test_run_writes_to_out_dir(self):
        with tempfile.TemporaryDirectory() as d:
            take, calib = Path(d) / "take", Path(d) / "calib"
            (take / "analysis").mkdir(parents=True)
            calib.mkdir()
            alt = take / "analysis/bench/x/detections.csv"
            alt.parent.mkdir(parents=True)
            fast_rally_dets().to_csv(alt, index=False)
            for c in (0, 1):
                save_calibration(make_cal(c), calib / f"cam{c}.json")
            replay_take.run(take, calib, mode="singles", fps=30.0, quiet=True, detections_path=alt, out_dir=alt.parent)
            calls = pd.read_csv(alt.parent / "calls.csv")
            self.assertFalse((take / "analysis/replay").exists())
        self.assertEqual(list(calls.call), ["IN", "OUT"])

    def test_line_format(self):
        line = replay_take.format_line(
            type("C", (), dict(t=1626.0, half="near", call="IN", signed_distance=-0.31, cams=[0, 1, 2], rejected=""))(),
            delay_s=0.86,
            fps=30.0,
        )
        self.assertEqual(line, "0:54.2  near  IN   -0.31 m  cams 0 1 2  (+0.86 s)")


if __name__ == "__main__":
    unittest.main()
