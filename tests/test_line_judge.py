import math
import unittest

import numpy as np
import pandas as pd

from linecaller.calls import line_judge
from linecaller.calls.bounce_2d import Bounce2D
from linecaller.core.calibration import CameraCalibration


def B(cam, t, u=640.0, v=360.0, strength=1.0, flags=None):
    return Bounce2D(camera_id=cam, t=t, u=u, v=v, strength=strength,
                    flags=list(flags or []))


def px(x, z):
    return 50.0 * x + 640.0, 50.0 * z + 360.0


def make_cal(cam, flags=None):
    H = np.array([[50.0, 0, 640.0], [0, 50.0, 360.0], [0, 0, 1.0]])
    return CameraCalibration(cam, (1280, 720), H, 0.0, 0.0, (640, 360), 0.5,
                             [], list(flags or ["k1"]), [], [])


def BX(cam, t, x, z, **kw):
    u, v = px(x, z)
    return B(cam, t, u, v, **kw)


def cals_for(*cams, **kw):
    return {c: make_cal(c, **kw) for c in cams}


def rallies(*spans):
    return pd.DataFrame([(i, s, e) for i, (s, e) in enumerate(spans)],
                        columns=["rally", "start", "end"])


MOV_EMPTY = pd.DataFrame(columns=["camera_id", "frame", "kind", "cx", "cy",
                                  "conf", "track_id"])
RAL = rallies((0, 1000))


class TestLineJudge(unittest.TestCase):
    def test_group_never_crosses_halves(self):
        g = line_judge.group_bounces([B(0, 100.0), B(3, 100.5), B(1, 101.0)])
        self.assertEqual(sorted(len(x) for x in g), [1, 2])

    def test_group_keeps_strongest_per_camera(self):
        g = line_judge.group_bounces([B(0, 100.0, strength=1.0),
                                      B(0, 101.0, strength=5.0), B(1, 101.5)])
        self.assertEqual(len(g), 1)
        self.assertEqual(len(g[0]), 2)
        self.assertEqual([b.strength for b in g[0] if b.camera_id == 0], [5.0])

    def test_group_splits_by_window(self):
        g = line_judge.group_bounces([B(0, 100.0), B(1, 200.0)])
        self.assertEqual(len(g), 2)

    def test_combine_weighted_median_and_spread(self):
        cals = cals_for(0, 1, 2)
        grp = [BX(0, 10, 1.0, 0), BX(1, 10, 1.1, 0), BX(2, 10, 3.0, 0)]
        x, z, spread, per = line_judge.combine(grp, cals)
        self.assertAlmostEqual(x, 1.1, places=6)
        self.assertAlmostEqual(spread, 2.0, places=6)
        self.assertEqual(set(per), {0, 1, 2})
        grp = [BX(3, 10, 1.0, 0), BX(4, 10, 2.0, 0)]
        x, z, spread, per = line_judge.combine(grp, cals_for(3, 4))
        self.assertAlmostEqual(x, 1.5, places=6)

    def test_combine_single_and_missing_cal(self):
        x, z, spread, per = line_judge.combine([BX(0, 1, 2.0, 3.0)], cals_for(0))
        self.assertAlmostEqual(x, 2.0)
        self.assertAlmostEqual(z, 3.0)
        self.assertEqual(spread, 0.0)
        x, z, spread, per = line_judge.combine(
            [BX(0, 1, 2.0, 3.0), BX(1, 1, 9.0, 9.0)], cals_for(0))
        self.assertEqual(list(per), [0])

    def test_calls_at_boundary(self):
        c = line_judge.judge([BX(0, 10, 4.115, 0.0), BX(1, 10, 4.115, 0.0)],
                             MOV_EMPTY, RAL, cals_for(0, 1))
        self.assertEqual(c[0].call, "IN")
        self.assertAlmostEqual(c[0].signed_distance, 0.0, places=6)
        c = line_judge.judge([BX(0, 10, 4.2, 0.0), BX(1, 10, 4.2, 0.0)],
                             MOV_EMPTY, RAL, cals_for(0, 1))
        self.assertEqual(c[0].call, "OUT")

    def test_calls_in_doubles_alley(self):
        bs = [BX(0, 10, 5.0, 3.0), BX(1, 10, 5.0, 3.0)]
        c = line_judge.judge(bs, MOV_EMPTY, RAL, cals_for(0, 1))[0]
        self.assertEqual((c.call, c.mode), ("OUT", "singles"))
        self.assertAlmostEqual(c.signed_distance, 0.885, places=6)
        c = line_judge.judge(bs, MOV_EMPTY, RAL, cals_for(0, 1), mode="doubles")[0]
        self.assertEqual((c.call, c.mode), ("IN", "doubles"))
        self.assertAlmostEqual(c.signed_distance, -0.485, places=6)
        c = line_judge.judge([BX(0, 10, 5.6, 3.0), BX(1, 10, 5.6, 3.0)],
                             MOV_EMPTY, RAL, cals_for(0, 1), mode="doubles")[0]
        self.assertEqual(c.call, "OUT")

    def test_suspect_hit_uses_mode_court(self):
        # 7.5 m out: > 3 m outside singles (suspect), < 3 m outside doubles (not)
        bs = [BX(0, 10, 7.5, 3.0), BX(1, 10, 7.5, 3.0)]
        self.assertIn("suspect_hit", line_judge.judge(bs, MOV_EMPTY, RAL, cals_for(0, 1))[0].flags)
        self.assertNotIn("suspect_hit", line_judge.judge(
            bs, MOV_EMPTY, RAL, cals_for(0, 1), mode="doubles")[0].flags)

    def test_bad_mode_raises(self):
        with self.assertRaises(ValueError):
            line_judge.judge([], MOV_EMPTY, RAL, {}, mode="mixed")

    def test_flags(self):
        bs = [BX(0, 10, 2.0, 5.0), BX(1, 10, 2.0, 5.0),
              BX(0, 50, 2.0, 1.0)]
        c = line_judge.judge(bs, MOV_EMPTY, RAL, cals_for(0, 1))
        self.assertEqual([x.event for x in c], [1, 2])
        self.assertIn("rally_start", c[0].flags)
        self.assertNotIn("single_camera", c[0].flags)
        self.assertNotIn("rally_start", c[1].flags)
        self.assertIn("single_camera", c[1].flags)
        self.assertIn("near_net", c[1].flags)

    def test_calib_and_coarse_flags(self):
        cals = cals_for(0)
        cals[1] = make_cal(1, ["k1", "rms_above_target"])
        bs = [BX(0, 10, 2, 5), BX(1, 10, 2, 5, flags=["coarse_timing"])]
        c = line_judge.judge(bs, MOV_EMPTY, RAL, cals)[0]
        self.assertIn("calib_flagged", c.flags)
        self.assertIn("coarse_timing", c.flags)

    def test_suspect_hit_kept(self):
        c = line_judge.judge([BX(0, 10, 0.0, 16.0)], MOV_EMPTY, RAL,
                             cals_for(0))
        self.assertEqual(len(c), 1)
        self.assertEqual(c[0].call, "OUT")
        self.assertIn("suspect_hit", c[0].flags)
        self.assertEqual(c[0].rejected, "suspect_hit")

    def test_ordinary_event_not_rejected(self):
        c = line_judge.judge([BX(0, 10, 2.0, 5.0), BX(1, 10, 2.0, 5.0)], MOV_EMPTY, RAL,
                             cals_for(0, 1))
        self.assertEqual(c[0].rejected, "")

    def test_skip_uncalibrated_and_numbering_and_rally(self):
        bs = [BX(3, 5, 0, 5), BX(0, 20, 0, 5), BX(0, 600, 0, 5)]
        r = rallies((0, 100), (500, 700))
        c = line_judge.judge(bs, MOV_EMPTY, r, cals_for(0))
        self.assertEqual([(x.event, x.rally) for x in c], [(1, 0), (2, 1)])

    def test_agreement_offset(self):
        rows = []
        for f in range(45, 56):
            u0, u1 = (900.0, 900.0) if f == 52 else (700.0, 1000.0)
            rows.append((0, f, "ball", u0, 560.0, 1.0, 1))
            rows.append((1, f, "ball", u1, 560.0, 1.0, 1))
        mov = pd.DataFrame(rows, columns=MOV_EMPTY.columns)
        s, off = line_judge.agreement(mov, [0, 1], cals_for(0, 1), 50.0)
        self.assertAlmostEqual(off, 2.0)
        self.assertLess(s, 0.05)

    def test_agreement_none(self):
        s, off = line_judge.agreement(MOV_EMPTY, [0, 1], cals_for(0, 1), 50.0)
        self.assertTrue(math.isnan(s) and math.isnan(off))

    def _mov(self, per_frame):
        rows = []
        for f, dets in per_frame.items():
            for cam, (x, z) in dets:
                u, v = px(x, z)
                rows.append((cam, f, "ball", u, v, 1.0, 1))
        return pd.DataFrame(rows, columns=MOV_EMPTY.columns)

    def test_agreement_three_cameras_third_disagrees(self):
        mov = self._mov({50: [(0, (0.0, 5.0)), (1, (0.0, 5.0)), (2, (2.0, 5.0))]})
        s, off = line_judge.agreement(mov, [0, 1, 2], cals_for(0, 1, 2), 50.0)
        self.assertAlmostEqual(s, 2.0, places=3)
        self.assertAlmostEqual(off, 0.0)

    def test_agreement_requires_all_cameras_in_frame(self):
        # frame 50 has only cams 0,1 (agree); frame 52 has all three (2 m off)
        mov = self._mov({50: [(0, (0.0, 5.0)), (1, (0.0, 5.0))],
                         52: [(0, (0.0, 5.0)), (1, (0.0, 5.0)), (2, (2.0, 5.0))]})
        s, off = line_judge.agreement(mov, [0, 1, 2], cals_for(0, 1, 2), 50.0)
        self.assertAlmostEqual(s, 2.0, places=3)
        self.assertAlmostEqual(off, 2.0)

    def test_agreement_stray_detection_cannot_hide_a_camera(self):
        # cam0 has a stray detection on top of cam1, but cam2 is still 2 m away
        # from every choice: the max over cameras must include cam2.
        mov = self._mov({50: [(0, (0.0, 5.0)), (0, (2.0, 5.0)),
                              (1, (0.0, 5.0)), (2, (2.0, 5.0))]})
        s, _ = line_judge.agreement(mov, [0, 1, 2], cals_for(0, 1, 2), 50.0)
        self.assertAlmostEqual(s, 2.0, places=3)
        # a stray that makes a perfect choice available legitimately lowers it
        mov = self._mov({50: [(0, (1.0, 5.0)), (0, (2.0, 5.0)),
                              (1, (2.0, 5.0)), (2, (2.0, 5.0))]})
        s, _ = line_judge.agreement(mov, [0, 1, 2], cals_for(0, 1, 2), 50.0)
        self.assertAlmostEqual(s, 0.0, places=3)

    def _single(self, mov, **kw):
        # one camera (0) sees a bounce at (0, 5); cams 1, 2 are calibrated but saw no bounce
        return line_judge.judge([BX(0, 50, 0.0, 5.0)], mov, RAL, cals_for(0, 1, 2), **kw)[0]

    def test_ground_check_other_camera_agrees(self):
        mov = self._mov({50: [(0, (0.0, 5.0)), (1, (0.1, 5.0))]})
        c = self._single(mov)
        self.assertIn("single_camera", c.flags)
        self.assertAlmostEqual(c.ground_gap, 0.1, places=3)
        self.assertEqual(c.ground_n, 1)
        self.assertEqual(c.rejected, "")

    def test_ground_check_best_other_camera_and_same_frame_only(self):
        # cam1 is 3 m off; cam2 agrees, but only in a frame where cam0 has no detection
        mov = self._mov({50: [(0, (0.0, 5.0)), (1, (3.0, 5.0))],
                         51: [(2, (0.0, 5.0))]})
        c = self._single(mov)
        self.assertAlmostEqual(c.ground_gap, 3.0, places=3)
        self.assertEqual(c.ground_n, 1)

    def test_ground_check_ignores_other_half(self):
        mov = self._mov({50: [(0, (0.0, 5.0)), (3, (0.0, 5.0))]})
        c = line_judge.judge([BX(0, 50, 0.0, 5.0)], mov, RAL, cals_for(0, 3))[0]
        self.assertTrue(math.isnan(c.ground_gap))
        self.assertEqual(c.ground_n, 0)

    def test_ground_check_nobody_else_saw_it(self):
        c = self._single(self._mov({50: [(0, (0.0, 5.0))]}), ground_gap_max=1.0)
        self.assertTrue(math.isnan(c.ground_gap))
        self.assertEqual(c.ground_n, 0)
        self.assertEqual(c.rejected, "")  # cannot tell: keep

    def test_ground_check_rejects_air_ball_only_when_enabled(self):
        mov = self._mov({50: [(0, (0.0, 5.0)), (1, (3.0, 5.0))]})
        self.assertEqual(self._single(mov).rejected, "")
        self.assertEqual(self._single(mov, ground_gap_max=1.0).rejected, "air_ball")
        self.assertEqual(self._single(mov, ground_gap_max=4.0).rejected, "")

    def test_ground_check_skipped_for_multi_camera(self):
        mov = self._mov({50: [(0, (0.0, 5.0)), (1, (0.0, 5.0)), (2, (3.0, 5.0))]})
        c = line_judge.judge([BX(0, 50, 0.0, 5.0), BX(1, 50, 0.0, 5.0)], mov, RAL,
                             cals_for(0, 1, 2), ground_gap_max=1.0)[0]
        self.assertTrue(math.isnan(c.ground_gap))
        self.assertEqual(c.rejected, "")

    # cam 1 with a horizon: court z -> image w = 0.05 z + 1, so points past the horizon are NaN
    H_PERSP = np.array([[50.0, 0, 640.0], [0, 50.0, 360.0], [0, 0.05, 1.0]])
    SKY = (640.0, 1100.0)  # beyond cam 1's horizon (checked in _sky_cals)

    def _sky_cals(self):
        cals = cals_for(0, 1, 2)
        cals[1] = CameraCalibration(1, (1280, 720), self.H_PERSP, 0.0, 0.0, (640, 360), 0.5,
                                    [], ["k1"], [], [])
        from linecaller.core.calibration import image_to_court
        self.assertTrue(np.isnan(image_to_court(cals[1], np.array([self.SKY]))[0, 0]))
        self.assertFalse(np.isnan(image_to_court(cals[1], np.array([px(0.0, 5.0)]))[0, 0]))
        return cals

    def _sky_mov(self, rows):
        return pd.DataFrame([(cam, f, "det", u, v, 1.0, -1) for cam, f, (u, v) in rows],
                            columns=MOV_EMPTY.columns)

    def _sky_judge(self, rows, **kw):
        return line_judge.judge([BX(0, 50, 0.0, 5.0)], self._sky_mov(rows), RAL,
                                self._sky_cals(), **kw)[0]

    def test_air_vote_when_other_camera_sees_ball_above_horizon(self):
        c = self._sky_judge([(0, 50, px(0.0, 5.0)), (1, 50, self.SKY), (1, 51, self.SKY)])
        self.assertEqual(c.ground_air, 1)
        self.assertEqual(c.rejected, "air_ball")

    def test_air_vote_disabled(self):
        c = self._sky_judge([(1, 50, self.SKY)], air_votes_min=None)
        self.assertEqual(c.ground_air, 1)
        self.assertEqual(c.rejected, "")

    def test_air_vote_window_and_mixed(self):
        # above the horizon only 2 frames away: outside the +-1 window
        self.assertEqual(self._sky_judge([(1, 52, self.SKY)]).ground_air, 0)
        # one detection on the ground in the window: the camera does not vote air
        c = self._sky_judge([(1, 50, self.SKY), (1, 51, px(0.0, 5.0))])
        self.assertEqual((c.ground_air, c.rejected), (0, ""))

    def test_event_time_is_median_of_contributing_cameras(self):
        cals = cals_for(0, 1)  # cam 2 uncalibrated -> does not contribute
        bs = [BX(0, 10, 2, 5), BX(1, 12, 2, 5), BX(2, 6, 2, 5)]
        c = line_judge.judge(bs, MOV_EMPTY, RAL, cals)[0]
        self.assertEqual(c.cams, [0, 1])
        self.assertAlmostEqual(c.t, 11.0)

    def test_air_ball_window_scales(self):
        rows = [(1, 52, self.SKY)]   # above the horizon 2 frames from the bounce
        self.assertEqual(self._sky_judge(rows, fps=60.0).rejected, "air_ball")   # +-2 frames at 60 fps
        self.assertEqual(self._sky_judge(rows, fps=30.0).rejected, "")           # +-1 frame at 30 fps

    def test_grouping_window_scales(self):
        bs = [BX(0, 100, 2, 5), BX(1, 106, 2, 5)]   # two cameras, 6 frames apart
        self.assertEqual(len(line_judge.judge(bs, MOV_EMPTY, RAL, cals_for(0, 1), fps=60.0)), 1)
        self.assertEqual(len(line_judge.judge(bs, MOV_EMPTY, RAL, cals_for(0, 1), fps=30.0)), 2)


if __name__ == "__main__":
    unittest.main()


class TestJudgeEvent(unittest.TestCase):
    def test_judge_event_matches_judge(self):
        bounces = [BX(0, 100.0, 1.0, 5.0), BX(1, 101.0, 1.1, 5.1),
                   BX(3, 300.0, 9.0, -8.0),
                   BX(0, 1200.0, 2.0, 11.0)]
        cals = cals_for(0, 1, 3)
        ral = rallies((0, 1000), (1100, 1500))
        expected = line_judge.judge(bounces, MOV_EMPTY, ral, cals)
        entries = line_judge.event_entries(bounces, cals, 4.0)
        self.assertEqual(len(entries), len(expected))
        seen = set()
        for n, (t, g, x, z, spread, per) in enumerate(entries, 1):
            rally = next((int(r.rally) for r in ral.itertuples() if r.start <= t < r.end), -1)
            got = line_judge.judge_event(n, t, g, x, z, spread, per, MOV_EMPTY, rally,
                                         rally not in seen, cals, "singles")
            seen.add(rally)
            want = expected[n - 1]
            for k, v in vars(want).items():
                gv = getattr(got, k)
                if isinstance(v, float) and math.isnan(v):
                    self.assertTrue(math.isnan(gv), k)
                else:
                    self.assertEqual(gv, v, k)
