import unittest

import numpy as np
import pandas as pd

import bounce_2d

GRAVITY_CURVATURE = 0.2  # d²v/df², px/frame²

rallies_one = pd.DataFrame({"rally": [1], "start": [0], "end": [1000]})


def bouncing_track(t_bounce=20.4, v_floor=600, vy_in=15.0, frames=range(0, 41),
                   noise=0.5, seed=0):
    """One ball bouncing in the image: u moves right at 10 px/frame; v falls
    (grows) at vy_in px/frame at contact, reaches v_floor at t_bounce, then
    rises at 0.7*vy_in. Both arcs have curvature GRAVITY_CURVATURE."""
    f = np.asarray(list(frames), dtype=float)
    rng = np.random.default_rng(seed)
    half = 0.5 * GRAVITY_CURVATURE
    d = f - t_bounce
    before = v_floor - vy_in * (-d) + half * d ** 2
    after = v_floor - 0.7 * vy_in * d + half * d ** 2
    v = np.where(d < 0, before, after)
    u = 100 + 10 * f
    return pd.DataFrame({
        "frame": f.astype(int),
        "cx": u + rng.normal(0, noise, len(f)),
        "cy": v + rng.normal(0, noise, len(f)),
    })


def straight_track(u0=100.0, v0=300.0, du=10.0, dv=3.0, frames=range(0, 30),
                   noise=0.5, seed=1):
    f = np.asarray(list(frames), dtype=float)
    rng = np.random.default_rng(seed)
    return pd.DataFrame({
        "frame": f.astype(int),
        "cx": u0 + du * f + rng.normal(0, noise, len(f)),
        "cy": v0 + dv * f + rng.normal(0, noise, len(f)),
    })


class TestBounce2D(unittest.TestCase):
    def test_detects_single_bounce_subframe(self):
        tracks = bounce_2d.link_tracks(bouncing_track())
        self.assertEqual(len(tracks), 1)                      # not split at the bounce
        b = bounce_2d.detect_bounces(tracks[0], 1)
        self.assertEqual(len(b), 1)
        self.assertAlmostEqual(b[0].t, 20.4, delta=0.3)
        self.assertAlmostEqual(b[0].v, 600, delta=3)
        self.assertNotIn("coarse_timing", b[0].flags)
        self.assertEqual(b[0].camera_id, 1)
        self.assertGreater(b[0].strength, 0)

    def test_track_format(self):
        tr = bounce_2d.link_tracks(bouncing_track())[0]
        self.assertEqual(tr.shape, (41, 4))
        self.assertTrue(np.all(np.diff(tr[:, 0]) > 0))
        self.assertEqual(tr[0, 3], 0.0)

    def test_slow_and_fast_bounces(self):
        for vy_in in (8.0, 30.0):
            with self.subTest(vy_in=vy_in):
                tracks = bounce_2d.link_tracks(bouncing_track(vy_in=vy_in))
                self.assertEqual(len(tracks), 1)
                b = bounce_2d.detect_bounces(tracks[0], 1)
                self.assertEqual(len(b), 1)
                self.assertLess(abs(b[0].t - 20.4), 0.5)

    def test_sharp_flip_from_slow_descent_is_joined(self):
        # Slow image descent (5 px/f) flipping to a fast rise (40 px/f) while
        # u also reverses (10 -> -20 px/f), as seen on cams 2-4 of 10-58-29:
        # neither the normal gate nor the -rho*dv hypothesis reaches frame 21,
        # so the filter alone splits the track here.
        f = np.arange(0, 41, dtype=float)
        rng = np.random.default_rng(3)
        d = f - 20.4
        v = np.where(d < 0, 600 + 5 * d, 600 - 40 * d)
        u = np.where(d < 0, 300 + 10 * d, 300 - 20 * d)
        dets = pd.DataFrame({"frame": f.astype(int),
                             "cx": u + rng.normal(0, 0.5, len(f)),
                             "cy": v + rng.normal(0, 0.5, len(f))})
        tracks = bounce_2d.link_tracks(dets)
        self.assertEqual(len(tracks), 1)
        self.assertEqual(len(tracks[0]), 41)
        self.assertEqual(int(np.isinf(tracks[0][:, 3]).sum()), 1)
        b = bounce_2d.detect_bounces(tracks[0], 1)
        self.assertEqual(len(b), 1)
        self.assertLess(abs(b[0].t - 20.4), 0.5)
        self.assertNotIn("weak_break", b[0].flags)

    def test_horizontal_reversal_is_not_bounce(self):
        f = np.arange(0, 30, dtype=float)
        u = np.where(f < 15, 300 + 12 * f, 300 + 12 * 15 - 12 * (f - 15))
        v = 200 + 4 * f + 0.1 * f ** 2
        dets = pd.DataFrame({"frame": f.astype(int), "cx": u, "cy": v})
        tracks = bounce_2d.link_tracks(dets)
        self.assertGreater(len(tracks), 0)
        for tr in tracks:
            self.assertEqual(bounce_2d.detect_bounces(tr, 0), [])

    def test_links_across_gap(self):
        dets = straight_track()
        dets = dets[~dets["frame"].isin([10, 11])]
        tracks = bounce_2d.link_tracks(dets)
        self.assertEqual(len(tracks), 1)
        self.assertEqual(len(tracks[0]), 28)

    def test_two_simultaneous_balls_two_tracks(self):
        a = straight_track(v0=200.0, seed=1)
        b = straight_track(v0=500.0, seed=2)
        dets = pd.concat([a, b]).sort_values("frame", kind="stable")
        tracks = bounce_2d.link_tracks(dets)
        self.assertEqual(len(tracks), 2)
        self.assertEqual(sorted(len(t) for t in tracks), [30, 30])

    def test_empty_input_returns_no_bounces(self):
        empty = pd.DataFrame(columns=["camera_id", "frame", "cx", "cy"])
        self.assertEqual(bounce_2d.detect_camera_bounces(empty, rallies_one, 2), [])

    def test_camera_filter(self):
        tr = bouncing_track()
        mov = pd.concat([tr.assign(camera_id=1), tr.assign(camera_id=2, cy=tr["cy"] * 0 + 50)])
        b1 = bounce_2d.detect_camera_bounces(mov, rallies_one, 1)
        self.assertEqual(len(b1), 1)
        self.assertEqual(bounce_2d.detect_camera_bounces(mov, rallies_one, 2), [])
        outside = pd.DataFrame({"rally": [1], "start": [25], "end": [1000]})
        self.assertEqual(bounce_2d.detect_camera_bounces(mov, outside, 1), [])

    def test_short_tail_falls_back_to_flip_frame(self):
        tr = bounce_2d.link_tracks(bouncing_track(frames=range(0, 23)))[0]   # only ~2 points after the bounce
        b = bounce_2d.detect_bounces(tr, 1)
        self.assertEqual(len(b), 1)
        self.assertIn("coarse_timing", b[0].flags)


def bouncing_track_at(fps, seconds=41 / 30, t_bounce_s=20.4 / 30, noise=0.5, seed=0):
    """bouncing_track's physical motion (defined at 30 fps) sampled at `fps`."""
    k = 30.0 / fps                      # 30-fps frames per frame at `fps`
    n = int(round(seconds * fps))
    f30 = np.arange(n) * k              # time of each sample, in 30-fps frames
    rng = np.random.default_rng(seed)
    half = 0.5 * GRAVITY_CURVATURE
    d = f30 - t_bounce_s * 30
    v = np.where(d < 0, 600 + 15.0 * d + half * d ** 2, 600 - 10.5 * d + half * d ** 2)
    return pd.DataFrame({"frame": np.arange(n),
                         "cx": 100 + 10 * f30 + rng.normal(0, noise, n),
                         "cy": v + rng.normal(0, noise, n)})


class TestFrameRate(unittest.TestCase):
    def test_default_fps_unchanged(self):
        tr = bounce_2d.link_tracks(bouncing_track())[0]
        self.assertEqual(bounce_2d.detect_bounces(tr, 0, fps=30.0), bounce_2d.detect_bounces(tr, 0))
        a, b = bounce_2d.link_tracks(bouncing_track(), fps=30.0), bounce_2d.link_tracks(bouncing_track())
        self.assertTrue(all(np.array_equal(x, y) for x, y in zip(a, b)))

    def test_same_bounce_found_at_60fps(self):
        b30 = [b for tr in bounce_2d.link_tracks(bouncing_track_at(30), 30.0)
               for b in bounce_2d.detect_bounces(tr, 0, 30.0)]
        b60 = [b for tr in bounce_2d.link_tracks(bouncing_track_at(60), 60.0)
               for b in bounce_2d.detect_bounces(tr, 0, 60.0)]
        self.assertEqual((len(b30), len(b60)), (1, 1))
        self.assertAlmostEqual(b30[0].t / 30, b60[0].t / 60, delta=1 / 60)

    def test_slow_bounce_needs_scaled_vy_min(self):
        # 60 fps track: falls at 1.2 px/frame, rises at 1.0 px/frame (2.4 / 2.0 at 30 fps)
        f = np.arange(0, 41, dtype=float)
        v = np.where(f < 20, 500 + 1.2 * (f - 20), 500 - 1.0 * (f - 20))
        tr = np.column_stack([f, 100 + 2 * f, v, np.zeros_like(f)])
        self.assertEqual(len(bounce_2d.detect_bounces(tr, 0, 60.0)), 1)
        self.assertEqual(len(bounce_2d.detect_bounces(tr, 0, 30.0)), 0)

    def test_gap_tolerance_scales(self):
        dets = straight_track(du=5.0, dv=1.5, frames=list(range(0, 31)) + list(range(36, 61)))
        self.assertEqual(len(bounce_2d.link_tracks(dets, 60.0)), 1)
        self.assertEqual(len(bounce_2d.link_tracks(dets, 30.0)), 2)


if __name__ == "__main__":
    unittest.main()
