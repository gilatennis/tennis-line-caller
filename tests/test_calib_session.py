import tempfile
import time
import unittest
from pathlib import Path

import cv2
import numpy as np

from linecaller.core import court
from linecaller.core.calibration import load_calibration
from linecaller.testing import make_cal


def write_video(path, n=5):
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (1280, 720))
    for _ in range(n):
        w.write(np.zeros((720, 1280, 3), np.uint8))
    w.release()


class CalibSessionTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.take = self.root / "take"
        self.take.mkdir()
        self.calib = self.root / "calib"
        self.calib.mkdir()

    def session(self, **kw):
        from linecaller.core.calib_session import CalibSession

        return CalibSession(self.take, self.calib, range(6), **kw)

    def test_calib_session_click_persist_reload(self):
        s = self.session()
        r = s.click(0, "point", "baseline_far/doubles_left", 11.0, 22.0, 0)
        self.assertEqual(r["points"][0]["name"], "baseline_far/doubles_left")
        v = self.session().view(0)
        self.assertEqual([(p["u"], p["v"]) for p in v["points"]], [(11.0, 22.0)])
        for k in ("frame", "lines", "cal", "has_overlay", "key_points", "key_pts_xz", "line_geom"):
            self.assertIn(k, v)

    def test_frame_mismatch_raises(self):
        with self.assertRaisesRegex(ValueError, "frame mismatch; reload the page"):
            self.session().click(0, "point", "baseline_far/doubles_left", 1, 1, 5)

    def test_bad_inputs_raise(self):
        s = self.session()
        with self.assertRaisesRegex(ValueError, "unknown point nope"):
            s.click(0, "point", "nope", 1, 1, 0)
        with self.assertRaisesRegex(ValueError, "bad camera 9"):
            s.click(9, "point", "x", 1, 1, 0)

    def test_fit_writes_same_files_as_tool(self):
        write_video(self.take / "camera_0_BASELINE_NEAR.mp4")
        cal = make_cal(0)
        s = self.session()
        n = 0
        for name, (x, z) in court.KEY_POINTS.items():
            u, v = cal.project(x, z) if hasattr(cal, "project") else (50 * x + 640, 50 * z + 360)
            if 0 < u < 1280 and 0 < v < 720:
                s.click(0, "point", name, float(u), float(v), 0)
                n += 1
        self.assertGreaterEqual(n, 6)
        r = s.fit(0)
        self.assertEqual(set(r), {"rms_px", "flags", "k1", "k2"})
        self.assertTrue((self.calib / "cam0.json").exists())
        self.assertTrue((self.calib / "overlay_cam0.png").exists())
        self.assertTrue(load_calibration(self.calib / "cam0.json"))
        self.assertTrue(s.view(0)["has_overlay"])

    def test_fit_uses_given_take_dir(self):
        other = self.root / "other"
        other.mkdir()
        write_video(other / "camera_0_BASELINE_NEAR.mp4")
        seen = []
        s = self.session(fit_fn=lambda take, calib, cam: seen.append(take) or make_cal(cam))
        s.fit(0, take_dir=other)
        s.fit(0)
        self.assertEqual(seen, [other, self.take])

    def test_a_new_still_drops_the_clicks_and_refuses_clicks_on_the_old_one(self):
        s = self.session()
        a = s.set_still(0, np.zeros((720, 1280, 3), np.uint8))
        self.assertTrue(a["has_still"])
        s.click(0, "point", "baseline_far/doubles_left", 1, 1, a["frame"])
        (self.calib / "overlay_cam0.png").write_bytes(b"old")
        b = s.set_still(0, np.full((720, 1280, 3), 9, np.uint8))
        self.assertEqual((b["points"], b["has_overlay"]), ([], False))
        with self.assertRaisesRegex(ValueError, "frame mismatch"):
            s.click(0, "point", "baseline_far/doubles_left", 1, 1, a["frame"])

    def test_pictures_of_two_days_never_share_a_number(self):
        from linecaller.core.calib_session import CalibSession

        img = np.zeros((720, 1280, 3), np.uint8)
        frames = []
        for day in ("d1", "d2"):
            (self.calib / day).mkdir(parents=True)
            frames.append(CalibSession(None, self.calib / day, [0]).set_still(0, img)["frame"])
            time.sleep(0.002)
        self.assertNotEqual(*frames)

    def test_fit_uses_the_still_without_a_take(self):
        from linecaller.core.calib_session import CalibSession

        s = CalibSession(None, self.calib, range(6))
        with self.assertRaisesRegex(ValueError, "camera 0 has no picture yet"):
            s.fit(0)
        f = s.set_still(0, np.zeros((720, 1280, 3), np.uint8))["frame"]
        for name, (x, z) in court.KEY_POINTS.items():
            u, v = 50 * x + 640, 50 * z + 360
            if 0 < u < 1280 and 0 < v < 720:
                s.click(0, "point", name, u, v, f)
        s.fit(0)
        self.assertTrue(s.view(0)["has_overlay"])

    def test_choosing_a_video_frame_removes_the_still(self):
        s = self.session()
        s.set_still(0, np.zeros((720, 1280, 3), np.uint8))
        v = s.set_frame(0, 1)
        self.assertEqual((v["has_still"], v["points"]), (False, []))


if __name__ == "__main__":
    unittest.main()
