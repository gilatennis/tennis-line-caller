import contextlib
import io
import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

from linecaller.calls import call_lines, clean_rallies
from linecaller.calls.line_judge import BounceCall
from linecaller.core.calibration import save_calibration
from tests.test_bounce_2d import bouncing_track
from tests.test_line_judge import make_cal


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
    pd.concat(frames)[["camera_id", "frame", "kind", "cx", "cy", "conf", "track_id"]].to_csv(
        take / "analysis/moving.csv", index=False
    )
    pd.DataFrame({"rally": [1], "start": [0], "end": [1000], "start_s": [0.0], "dur_s": [33.3], "cams": ["0"]}).to_csv(
        take / "analysis/rallies.csv", index=False
    )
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
        self.assertEqual(
            list(df.columns[:18]),
            [
                "event",
                "rally",
                "t",
                "half",
                "cams",
                "x",
                "z",
                "spread",
                "agree_min_spread",
                "agree_offset",
                "signed_distance",
                "call",
                "flags",
                "mode",
                "rejected",
                "ground_gap",
                "ground_n",
                "ground_air",
            ],
        )
        self.assertEqual(set(df["mode"]), {"singles"})
        self.assertEqual(s["mode"], "singles")
        self.assertIn("x_cam0", df.columns)
        self.assertIn("z_cam5", df.columns)
        self.assertGreaterEqual(len(df), 1)
        self.assertEqual(s["n_events"], len(df))
        self.assertTrue((self.take / "analysis/court_map.png").exists())

    def test_run_reports_fps(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(call_lines.run(self.take, self.calib)["fps"], 30.0)  # no videos: fallback
        self.assertIn("30", err.getvalue())

    def test_run_passes_fps(self):
        with (
            mock.patch.object(call_lines, "detect_camera_bounces", return_value=[]) as dcb,
            mock.patch.object(call_lines, "judge", return_value=[]) as jg,
        ):
            s = call_lines.run(self.take, self.calib, fps=60.0)
        self.assertEqual(dcb.call_args.kwargs["fps"], 60.0)
        self.assertEqual(jg.call_args.kwargs["fps"], 60.0)
        self.assertEqual(s["fps"], 60.0)

    def test_camera_moves_drops_detections_after_move(self):
        """cam0 is the only calibrated camera; once it moved at frame 0 nothing is left to call."""
        before = call_lines.run(self.take, self.calib)["n_events"]
        self.assertGreater(before, 0)
        (self.take / "take.json").write_text('{"camera_moves": {"0": 0}}')
        s = call_lines.run(self.take, self.calib)
        self.assertEqual(s["n_events"], 0)
        self.assertEqual(s["camera_moves"], {0: 0})

    def test_take_without_ball_gives_zero_events(self):
        """A take with no moving ball (e.g. a setup clip) still writes calls.csv."""
        ana = self.take / "analysis"
        mov = pd.read_csv(ana / "moving.csv")
        mov.iloc[0:0].to_csv(ana / "moving.csv", index=False)
        clean_rallies.write_rallies([], [], ana / "rallies.csv", 30.0)
        s = call_lines.run(self.take, self.calib)
        self.assertEqual(s["n_events"], 0)
        self.assertEqual(len(pd.read_csv(ana / "calls.csv")), 0)

    def test_mode_from_take_json_and_override(self):
        (self.take / "take.json").write_text('{"mode": "doubles"}')
        s = call_lines.run(self.take, self.calib)
        df = pd.read_csv(self.take / "analysis/calls.csv")
        self.assertEqual(s["mode"], "doubles")
        self.assertEqual(set(df["mode"]), {"doubles"})
        s = call_lines.run(self.take, self.calib, "singles")
        self.assertEqual(set(pd.read_csv(self.take / "analysis/calls.csv")["mode"]), {"singles"})

    def test_bad_take_json_fails_before_writing(self):
        (self.take / "take.json").write_text('{"mode": "mixed"}')
        with self.assertRaises(ValueError):
            call_lines.run(self.take, self.calib)
        self.assertFalse((self.take / "analysis/calls.csv").exists())

    def test_missing_calibration_camera_skipped(self):
        s = call_lines.run(self.take, self.calib)
        self.assertEqual(s["cameras_missing_calibration"], [1])
        self.assertNotIn(1, s["cameras_used"])
        self.assertEqual(s["cameras_used"], [0])
        self.assertEqual(set(s["camera_weight"]), {0})

    def test_half_medians_by_camera_half_multi_camera_only(self):
        def mk(half, cams, spread, z):
            return BounceCall(1, 1, 0.0, half, cams, {}, 0.0, z, spread, 0.0, 0.0, 0.0, "IN", [])

        calls = [
            mk("near", [0, 1], 0.4, -1.0),  # near half, z < 0: still near
            mk("near", [0, 1], 0.6, 2.0),
            mk("near", [0], 0.0, 2.0),  # single camera: ignored
            mk("far", [3], 0.0, -2.0),
        ]  # only single: nan
        m = call_lines.half_spread_medians(calls)
        self.assertAlmostEqual(m["near"], 0.5)
        self.assertTrue(math.isnan(m["far"]))
        self.assertEqual(call_lines._fmt(m["far"]), "n/a")


if __name__ == "__main__":
    unittest.main()


class HalvesWithoutCamerasTest(unittest.TestCase):
    def test_full_rig(self):
        self.assertEqual(call_lines.halves_without_cameras([0, 1, 2, 3, 4, 5]), [])

    def test_near_side_only(self):
        self.assertEqual(call_lines.halves_without_cameras([0, 1, 2]), ["far"])

    def test_far_side_only(self):
        self.assertEqual(call_lines.halves_without_cameras([4]), ["near"])

    def test_none(self):
        self.assertEqual(call_lines.halves_without_cameras([]), ["near", "far"])
