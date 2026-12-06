import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent / "tools"))
import calibrate_court
from calibration import PointObs, LineObs
from test_helpers_calibration import synthetic_cal


class CalibrateCourtTest(unittest.TestCase):
    def test_load_clicks_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "clicks_cam0.json"
            p.write_text(json.dumps({
                "frame": 12,
                "points": [{"name": "baseline_far/doubles_left", "u": 10.5, "v": 20},
                           {"name": "baseline_far/singles_left", "u": 30, "v": 40.25}],
                "lines": [{"line": "centre_service", "u": 100, "v": 200}]}))
            frame, pts, lines = calibrate_court.load_clicks(p)
        self.assertEqual(frame, 12)
        self.assertEqual(len(pts), 2)
        self.assertIsInstance(pts[0], PointObs)
        self.assertEqual((pts[1].u, pts[1].v), (30.0, 40.25))
        self.assertEqual(lines, [LineObs("centre_service", 100.0, 200.0)])

    def test_load_clicks_missing_file(self):
        self.assertEqual(calibrate_court.load_clicks(Path("/nonexistent/x.json")), (0, [], []))

    def test_draw_court_overlay_draws_lines(self):
        img = np.zeros((720, 1280, 3), np.uint8)
        out = calibrate_court.draw_court_overlay(img, synthetic_cal())
        self.assertGreater((out[..., 1] > 0).sum(), 1000)
        self.assertEqual(img.sum(), 0)


if __name__ == "__main__":
    unittest.main()
