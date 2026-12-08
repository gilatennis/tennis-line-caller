import os
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "tools"))
import clean_rallies  # noqa: E402
from stream_motion import MotionFilter  # noqa: E402


def random_dets(n_frames=300, cams=(0, 1), seed=0):
    """Fast balls, noise, and a parked ball at (500, 400) on every camera."""
    rng = np.random.default_rng(seed)
    rows = []
    for c in cams:
        for f in range(n_frames):
            if rng.random() < 0.7:  # moving ball
                rows.append((c, f, 100 + 9.0 * f + rng.normal(0, 1), 200 + 3.0 * f, 0.9))
            if 60 <= f < 160 and rng.random() < 0.6:  # parked ball
                rows.append((c, f, 500 + rng.normal(0, 1), 400 + rng.normal(0, 1), 0.5))
            if rng.random() < 0.1:  # clutter
                rows.append((c, f, rng.uniform(0, 1280), rng.uniform(0, 720), 0.3))
    return pd.DataFrame(rows, columns=["camera_id", "frame", "cx", "cy", "conf"])


def by_frame(df):
    out = {}
    for c, f, x, y, p in df[["camera_id", "frame", "cx", "cy", "conf"]].itertuples(index=False):
        out.setdefault(int(f), {}).setdefault(int(c), []).append((x, y, p))
    return out


def run_stream(df, cams, fps=30.0, n_frames=None):
    mf = MotionFilter(cams, fps)
    bf = by_frame(df)
    n_frames = n_frames or int(df.frame.max()) + 1
    moving, seen, log = [], [], []
    for f in range(n_frames):
        m, s = mf.push(f, bf.get(f, {}))
        moving += m
        seen += s
        log.append((f, [r[0] for r in m], [r[0] for r in s]))
    m, s = mf.finish()
    return moving + m, seen + s, log


class TestMotionFilter(unittest.TestCase):
    def setUp(self):
        self.df = random_dets()
        self.cams = [0, 1]

    def batch_moving(self):
        out = []
        for c in self.cams:
            d = self.df[self.df.camera_id == c].reset_index(drop=True)
            out.append(d[~clean_rallies.static_mask(d)])
        return pd.concat(out)

    def test_moving_matches_static_mask(self):
        moving, _, _ = run_stream(self.df, self.cams)
        got = sorted((int(c), int(f), round(x, 6), round(y, 6)) for f, c, x, y, _ in moving)
        want = sorted((int(c), int(f), round(x, 6), round(y, 6))
                      for c, f, x, y in self.batch_moving()[["camera_id", "frame", "cx", "cy"]]
                      .itertuples(index=False))
        self.assertEqual(got, want)
        self.assertLess(len(got), len(self.df))  # the parked ball was removed

    def test_seen_matches_fast_frames(self):
        _, seen, _ = run_stream(self.df, self.cams)
        n = int(self.df.frame.max()) + 1
        self.assertEqual([f for f, _ in seen], list(range(n)))
        mov = self.batch_moving()
        for i, c in enumerate(self.cams):
            want = {f for f in clean_rallies.fast_frames(mov[mov.camera_id == c]) if f < n}
            got = {f for f, v in seen if v[i]}
            self.assertEqual(got, want)

    def test_release_delays(self):
        _, _, log = run_stream(self.df, self.cams)
        mf = MotionFilter(self.cams, 30.0)
        self.assertEqual((mf.static_delay, mf.seen_delay), (15, 18))
        for pushed, mframes, sframes in log:
            self.assertTrue(all(f <= pushed - 15 for f in mframes))
            self.assertTrue(all(f <= pushed - 18 for f in sframes))
        self.assertIn(100, log[115][1])
        self.assertIn(100, log[118][2])

    def test_fps60_delays_double(self):
        mf = MotionFilter([0], 60.0)
        self.assertEqual((mf.static_delay, mf.seen_delay), (30, 36))


if __name__ == "__main__":
    unittest.main()
