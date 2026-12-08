import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "tools"))
import process_take  # noqa: E402


def touch(p, t):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("x")
    os.utime(p, (t, t))


class PlanTest(unittest.TestCase):
    """plan() decides which stages run, from file times alone."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.take = root / "recordings/2026-01-01/10-00-00"
        self.cal = root / "calibration/2026-01-01"
        self.code = root / "code"
        self.t0 = time.time() - 1000
        for c in range(2):
            touch(self.take / f"camera_{c}_X.mp4", self.t0)
        touch(self.cal / "cam0.json", self.t0)
        self.stages = process_take.stages(self.take, self.cal, code_dir=self.code)
        for s in self.stages:
            for p in s.inputs:
                if not p.exists() and not p.is_relative_to(self.take / "analysis"):
                    touch(p, self.t0)

    def tearDown(self):
        self.tmp.cleanup()

    def finish(self, t):
        """Write every stage's outputs at time t."""
        for s in self.stages:
            for p in s.outputs:
                touch(p, t)

    def names(self, **kw):
        return [s.name for s, _ in process_take.plan(self.stages, **kw)]

    def test_fresh_take_runs_everything(self):
        self.assertEqual(self.names(), ["detect", "clean", "calls", "render"])

    def test_up_to_date_take_runs_nothing(self):
        self.finish(self.t0 + 10)
        self.assertEqual(self.names(), [])

    def test_newer_input_reruns_that_stage_and_everything_after(self):
        self.finish(self.t0 + 10)
        touch(self.cal / "cam0.json", self.t0 + 20)
        self.assertEqual(self.names(), ["calls", "render"])

    def test_code_change_reruns_stage(self):
        self.finish(self.t0 + 10)
        touch(self.code / "line_judge.py", self.t0 + 20)
        self.assertEqual(self.names(), ["calls", "render"])

    def test_missing_output_reruns_stage(self):
        self.finish(self.t0 + 10)
        (self.take / "analysis/rallies.csv").unlink()
        self.assertEqual(self.names(), ["clean", "calls", "render"])

    def test_camera_moves_file_reruns_calls(self):
        self.finish(self.t0 + 10)
        touch(self.take / "camera_moves.json", self.t0 + 20)
        self.stages = process_take.stages(self.take, self.cal, code_dir=self.code)
        self.assertEqual(self.names(), ["calls", "render"])

    def test_from_forces_stage_and_later(self):
        self.finish(self.t0 + 10)
        self.assertEqual(self.names(start="clean"), ["clean", "calls", "render"])

    def test_no_render(self):
        self.assertEqual(self.names(render=False), ["detect", "clean", "calls"])

    def test_reason_names_the_newer_input(self):
        self.finish(self.t0 + 10)
        touch(self.cal / "cam0.json", self.t0 + 20)
        reason = dict((s.name, r) for s, r in process_take.plan(self.stages))["calls"]
        self.assertIn("cam0.json", reason)


class CheckTest(unittest.TestCase):
    def test_missing_videos_and_calibration(self):
        with tempfile.TemporaryDirectory() as d:
            take, cal = Path(d) / "take", Path(d) / "cal"
            take.mkdir()
            problems = process_take.check(take, cal)
            self.assertTrue(any("camera_*.mp4" in p for p in problems))
            self.assertTrue(any("calibrate_court.py" in p for p in problems))

    def test_ok(self):
        with tempfile.TemporaryDirectory() as d:
            take, cal = Path(d) / "take", Path(d) / "cal"
            touch(take / "camera_0_X.mp4", time.time())
            touch(cal / "cam0.json", time.time())
            self.assertEqual(process_take.check(take, cal), [])


class ScriptTest(unittest.TestCase):
    """Runs the script as the user does, from the repo root, so a missing sys.path line fails."""
    TAKE = "2026-09-15/07-06-25"   # a 60 fps take

    def test_dry_run_from_repo_root(self):
        root = Path(__file__).resolve().parents[1]
        if not (root / "recordings" / self.TAKE).exists():
            self.skipTest("recording not on this machine")
        r = subprocess.run([sys.executable, "processing/tools/process_take.py", self.TAKE, "--dry-run"],
                           cwd=root, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("60 fps", r.stdout)
        self.assertIn("settings are converted from 30 fps", r.stdout)


if __name__ == "__main__":
    unittest.main()
