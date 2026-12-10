import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from linecaller.paths import REPO_ROOT
from linecaller.tools import process_take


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
        touch(self.code / "calls" / "line_judge.py", self.t0 + 20)
        self.assertEqual(self.names(), ["calls", "render"])

    def test_stage_code_is_the_package_modules(self):
        real = process_take.stages(self.take, self.cal)
        code = {p for s in real for p in s.inputs if p.suffix == ".py"}
        self.assertTrue(code, "stages list no code files")
        missing = [p for p in code if not p.exists()]
        self.assertEqual(missing, [], "process_take watches code files that don't exist")

    def test_stages_run_package_modules(self):
        mods = [s.cmd[s.cmd.index("-m") + 1] for s in self.stages]
        self.assertEqual(
            mods,
            [
                "linecaller.detect.offline_detect",
                "linecaller.calls.clean_rallies",
                "linecaller.calls.call_lines",
                "linecaller.tools.render_demo",
            ],
        )

    def test_missing_output_reruns_stage(self):
        self.finish(self.t0 + 10)
        (self.take / "analysis/rallies.csv").unlink()
        self.assertEqual(self.names(), ["clean", "calls", "render"])

    def test_take_json_reruns_calls(self):
        self.finish(self.t0 + 10)
        touch(self.take / "take.json", self.t0 + 20)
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
    """Runs the module as the user does, from another directory, so a path tied to the cwd fails."""

    TAKE = "2026-09-15/07-06-25"  # a 60 fps take

    def test_dry_run_from_another_directory(self):
        if not (REPO_ROOT / "recordings" / self.TAKE).exists():
            self.skipTest("recording not on this machine")
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run(
                [sys.executable, "-m", "linecaller.tools.process_take", self.TAKE, "--dry-run"],
                cwd=d,
                capture_output=True,
                text=True,
            )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("60 fps", r.stdout)
        self.assertIn("settings are converted from 30 fps", r.stdout)


if __name__ == "__main__":
    unittest.main()
