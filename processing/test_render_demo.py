import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).parent / "tools"))
import call_lines  # noqa: E402
import render_demo  # noqa: E402
from test_call_lines import make_synthetic_take  # noqa: E402


def write_black(path, n=60):
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30, (1280, 720))
    for _ in range(n):
        w.write(np.zeros((720, 1280, 3), np.uint8))
    w.release()


class TestRenderDemo(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.take, self.calib = make_synthetic_take(self._tmp.name)
        for cam in range(6):
            write_black(self.take / f"camera_{cam}_TEST.mp4")
        call_lines.run(self.take, self.calib)

    def test_render_frame_count_and_size(self):
        out = self.take / "analysis/demo.mp4"
        n = render_demo.render(self.take, self.calib, out, 0, 60)
        self.assertEqual(n, 60)
        cap = cv2.VideoCapture(str(out))
        self.assertEqual((int(cap.get(3)), int(cap.get(4))), (1740, 540))

    def test_output_fps_follows_take(self):
        out = self.take / "analysis/demo60.mp4"
        render_demo.render(self.take, self.calib, out, 0, 10, fps=60.0)
        self.assertEqual(cv2.VideoCapture(str(out)).get(cv2.CAP_PROP_FPS), 60.0)
        out = self.take / "analysis/demo30.mp4"
        render_demo.render(self.take, self.calib, out, 0, 10)   # read from the 30 fps videos
        self.assertEqual(cv2.VideoCapture(str(out)).get(cv2.CAP_PROP_FPS), 30.0)

    def test_missing_video_does_not_crash(self):
        (self.take / "camera_5_TEST.mp4").unlink()
        out = self.take / "analysis/demo2.mp4"
        self.assertEqual(render_demo.render(self.take, self.calib, out, 10, 30), 20)

    def test_spokes_stored_and_markers_only_for_contributing_cameras(self):
        import pandas as pd
        from calibration import load_calibration
        cals = {0: load_calibration(self.calib / "cam0.json")}
        ev = render_demo._events(self.take, cals)
        df = pd.read_csv(self.take / "analysis/calls.csv")
        self.assertEqual(len(ev), len(df))
        for e, r in zip(ev, df.itertuples()):
            n = sum(1 for c in range(6) if getattr(r, f"x_cam{c}") == getattr(r, f"x_cam{c}"))
            self.assertEqual(len(e["spokes"]), n)
            self.assertTrue(set(e["pts"]) <= {0})
        # cam0 has no own point -> no marker even though it is calibrated
        df["x_cam0"] = np.nan
        df["z_cam0"] = np.nan
        df.to_csv(self.take / "analysis/calls.csv", index=False)
        ev = render_demo._events(self.take, cals)
        self.assertTrue(all(0 not in e["pts"] for e in ev))

    def test_single_camera_flag_reaches_events_and_marker_differs(self):
        import pandas as pd
        ev = render_demo._events(self.take, {})
        df = pd.read_csv(self.take / "analysis/calls.csv")
        self.assertEqual([e["single"] for e in ev],
                         [isinstance(f, str) and "single_camera" in f.split()
                          for f in df["flags"]])
        mp = render_demo.MapPanel()
        a, b = mp.base.copy(), mp.base.copy()
        mp.add(a, 0.0, 5.0, "IN", False)
        mp.add(b, 0.0, 5.0, "IN", False, single=True)
        self.assertFalse((a == b).all())
        # square marker fills the corner of its bounding box, a circle does not
        cx, cy = mp._p(0.0, 5.0)
        self.assertTrue((b[cy - 4, cx - 4] != mp.base[cy - 4, cx - 4]).any())
        self.assertTrue((a[cy - 4, cx - 4] == mp.base[cy - 4, cx - 4]).all())

    def test_map_spoke_pixels(self):
        mp = render_demo.MapPanel()
        a, b = mp.base.copy(), mp.base.copy()
        mp.add(a, 0.0, 5.0, "IN", False)
        mp.add(b, 0.0, 5.0, "IN", False, spokes=[(3.0, 5.0)])
        mid = mp._p(1.5, 5.0)
        self.assertTrue((a[mid[1], mid[0]] == mp.base[mid[1], mid[0]]).all())
        self.assertTrue((b[mid[1], mid[0]] < 250).all())


if __name__ == "__main__":
    unittest.main()
