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


class ServerErrorTest(unittest.TestCase):
    """Server must answer {error} (not drop the connection) on failures."""

    def setUp(self):
        import threading
        import urllib.request
        from http.server import ThreadingHTTPServer
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        h = calibrate_court.make_handler(Path(self._tmp.name), Path(self._tmp.name))
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), h)
        self.addCleanup(self.srv.server_close)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.shutdown)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.urlopen = urllib.request

    def post(self, path, body):
        r = self.urlopen.urlopen(self.urlopen.Request(self.url + path, json.dumps(body).encode()))
        return json.loads(r.read())

    def test_stale_frame_click_returns_error(self):
        r = self.post("/click", dict(cam=0, frame=5, kind="point",
                                     name="baseline_far/doubles_left", u=1, v=1))
        self.assertIn("frame mismatch", r["error"])

    def test_non_value_error_in_fit_returns_error(self):
        def boom(*a, **k):
            raise RuntimeError("cv2 exploded")
        orig = calibrate_court.fit_camera
        calibrate_court.fit_camera = boom
        self.addCleanup(setattr, calibrate_court, "fit_camera", orig)
        r = self.post("/fit", dict(cam=0))
        self.assertIn("cv2 exploded", r["error"])


if __name__ == "__main__":
    unittest.main()
