import tempfile
import unittest
from pathlib import Path

import numpy as np

from linecaller.core import calibration, court
from tests.test_helpers_calibration import (
    CENTER,
    HT,
    SyntheticCamera,
    W,
    make_obs,
    net_camera,
    project_truth,
    synthetic_camera,
)

SIZE = (W, HT)


class TestCalibration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cam = synthetic_camera(-0.15)
        cls.pts, cls.lines = make_obs(cls.cam, 0.5, 0)
        cls.cal = calibration.fit_calibration(0, SIZE, cls.pts, cls.lines)

    def test_precondition_radius(self):
        uv = np.array([[p.u, p.v] for p in self.pts] + [[l.u, l.v] for l in self.lines])
        r = np.linalg.norm(uv - np.array(CENTER), axis=1) / W
        self.assertGreaterEqual(r.max(), 0.4)

    def test_fit_recovers_synthetic_camera(self):
        cal = self.cal
        self.assertLess(cal.rms_px, 1.0)
        self.assertAlmostEqual(cal.k1, -0.15, delta=0.03)
        xz = calibration.image_to_court(cal, calibration.court_to_image(cal, np.array([[2.0, 8.0]])))
        np.testing.assert_allclose(xz, [[2.0, 8.0]], atol=1e-6)
        truth_uv = project_truth(np.array([[2.0, 8.0]]))
        np.testing.assert_allclose(calibration.image_to_court(cal, truth_uv), [[2.0, 8.0]], atol=0.03)

    def test_save_load_roundtrip(self):
        cal = self.cal
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "cal.json"
            calibration.save_calibration(cal, p)
            c2 = calibration.load_calibration(p)
        self.assertEqual(c2.camera_id, cal.camera_id)
        self.assertEqual(tuple(c2.image_size), tuple(cal.image_size))
        np.testing.assert_allclose(c2.H, cal.H)
        self.assertEqual((c2.k1, c2.k2, tuple(c2.center)), (cal.k1, cal.k2, tuple(cal.center)))
        self.assertEqual(c2.rms_px, cal.rms_px)
        self.assertEqual(c2.residuals, cal.residuals)
        self.assertEqual(c2.flags, cal.flags)
        self.assertEqual(c2.points, cal.points)
        self.assertEqual(c2.lines, cal.lines)

    def test_fit_rejects_degenerate(self):
        with self.assertRaises(ValueError):
            calibration.fit_calibration(0, SIZE, self.pts[:3], [])
        collinear = [p for p in self.pts if p.name.startswith("baseline_far/")]
        self.assertEqual(len(collinear), 4)
        with self.assertRaises(ValueError):
            calibration.fit_calibration(0, SIZE, collinear, [])

    def test_image_to_court_above_horizon_is_nan(self):
        horizon_v = self.cam.K[1, 2] - 500.0 * np.tan(np.arcsin(3.5 / np.hypot(3.5, 15.5)))
        self.assertGreater(horizon_v, 0.0)  # row 0 above the horizon
        out = calibration.image_to_court(self.cal, np.array([[640.0, 0.0], [640.0, 600.0]]))
        self.assertTrue(np.isnan(out[0]).all())
        self.assertFalse(np.isnan(out[1]).any())

    def test_flags_and_weight(self):
        pts, lines = make_obs(self.cam, 20.0, 1)
        cal = calibration.fit_calibration(0, SIZE, pts, lines)
        self.assertIn("rms_above_target", cal.flags)
        self.assertEqual(calibration.weight_of(cal), 0.3)
        self.assertEqual(calibration.weight_of(self.cal), 1.0)

    def test_stage2_kept_when_it_halves_rms_with_sane_centre(self):
        cam = SyntheticCamera((0.0, 3.5, 15.5), (0.0, 0.0, 0.0), 500.0, -0.15, 0.6, (690.0, 390.0))
        pts, lines = make_obs(cam, 0.2, 0)
        cal = calibration.fit_calibration(0, SIZE, pts, lines)
        self.assertEqual(cal.flags, ["k1_k2_center"])
        self.assertLess(cal.rms_px, 1.0)
        self.assertLess(np.hypot(cal.center[0] - 690.0, cal.center[1] - 390.0), 25.0)

    def test_k1_only_camera_keeps_stage1(self):
        pts, lines = make_obs(self.cam, 0.3, 2)
        cal = calibration.fit_calibration(0, SIZE, pts, lines)
        self.assertEqual(cal.flags, ["k1"])
        self.assertEqual(cal.center, CENTER)
        self.assertEqual(cal.k2, 0.0)

    def test_rms_above_target_flag_refers_to_kept_result(self):
        pts, lines = make_obs(self.cam, 0.3, 2)
        cal = calibration.fit_calibration(0, SIZE, pts, lines, target_rms=0.01)
        self.assertEqual(cal.flags, ["k1", "rms_above_target"])

    def test_net_camera_fit_ignores_points_behind(self):
        cam = net_camera(-0.15)
        pts, lines = make_obs(cam, 0.5, 2)
        # some generated line obs are on lines partly behind the camera
        partly = [l for l in lines
                  if (cam.project(_samples(l.line))[1] <= 0).any()]
        self.assertGreater(len(partly), 0)
        # no ghosts: every obs un-distorts back onto its own line / key point
        for l in lines:
            self.assertLess(_dist_to_line(cam, l), 3.0, l)  # ghosts are 100s of px off
        for p in pts:
            tuv = cam.project(np.array([court.KEY_POINTS[p.name]]))[0][0]
            self.assertLess(np.linalg.norm(tuv - [p.u, p.v]), 5.0, p)
        cal = calibration.fit_calibration(1, SIZE, pts, lines)
        self.assertLess(cal.rms_px, 1.0)
        self.assertFalse(any(np.isnan(cal.residuals)))
        behind = None
        for name, (a, b) in court.LINES.items():
            for pt in (a, b):
                if cam.project(np.array([pt]))[1][0] <= 0:
                    behind = pt
        self.assertIsNotNone(behind)
        self.assertTrue(np.isnan(calibration.court_to_image(cal, np.array([behind]))).all())

    def test_far_offframe_point_is_nan_not_folded_back(self):
        cam = net_camera(-0.15)
        cal = calibration.fit_calibration(1, SIZE, *make_obs(cam, 0.5, 2))
        found = 0
        for name, (a, b) in court.LINES.items():
            xz = _samples(name)
            p = np.column_stack([xz, np.ones(len(xz))]) @ cam.H.T
            ok = p[:, 2] > 0
            und = p[ok, :2] / p[ok, 2:3]
            far = np.linalg.norm(und - np.array(CENTER), axis=1) > 2000
            if far.any():
                out = calibration.court_to_image(cal, xz[ok][far])
                self.assertTrue(np.isnan(out).all(), name)
                found += far.sum()
        self.assertGreater(found, 0)


def _samples(name, n=200):
    a, b = court.LINES[name]
    t = np.linspace(0, 1, n)[:, None]
    return np.array(a)[None] + t * (np.array(b) - np.array(a))[None]


def _dist_to_line(cam, l):
    """Distance in px from the obs to the true projected polyline (visible samples)."""
    uv = cam.project(_samples(l.line, 20000))[0]
    uv = uv[~np.isnan(uv).any(axis=1)]
    return float(np.min(np.linalg.norm(uv - [l.u, l.v], axis=1)))


if __name__ == "__main__":
    unittest.main()
