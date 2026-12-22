import math
import tempfile
import unittest

import pandas as pd

from linecaller.calls.replay import Replay
from linecaller.testing import batch_reference, fast_rally_dets, frames_of, make_cal


def run_replay(dets, cams, calibrated, n_frames=None, moves=None, fps=30.0):
    rp = Replay({c: make_cal(c) for c in calibrated}, cams, "singles", fps, moves)
    n_frames = n_frames or int(dets.frame.max()) + 1
    bf = frames_of(dets)
    out = []
    for f in range(n_frames):
        for a in rp.push(f, bf.get(f, {})):
            out.append((f, a))
    out += [(None, a) for a in rp.finish(n_frames)]
    return out


class TestReplay(unittest.TestCase):
    def assertMatchesBatch(self, announced, batch):
        calls = sorted((a.call for _, a in announced), key=lambda c: c.t)
        self.assertEqual(len(calls), len(batch))
        for c, (_, b) in zip(calls, batch.sort_values("t").iterrows()):
            self.assertAlmostEqual(c.t, b.t, delta=2.0)
            self.assertEqual(c.half, b.half)
            self.assertEqual(" ".join(map(str, c.cams)), str(b.cams))
            self.assertEqual(c.call, b.call)
            self.assertAlmostEqual(c.x, b.x, delta=0.01)
            self.assertAlmostEqual(c.z, b.z, delta=0.01)
            self.assertEqual(c.rejected or "", "" if pd.isna(b.rejected) else b.rejected)
            for k in ("agree_min_spread", "ground_gap"):
                if math.isnan(b[k]):
                    self.assertTrue(math.isnan(getattr(c, k)), k)
                else:
                    self.assertAlmostEqual(getattr(c, k), b[k], places=6, msg=k)

    def test_fixture_matches_batch_chain(self):
        dets = fast_rally_dets()
        with tempfile.TemporaryDirectory() as d:
            batch, _ = batch_reference(d, dets, [0, 1])
        self.assertEqual(len(batch), 2)
        self.assertMatchesBatch(run_replay(dets, [0, 1], [0, 1]), batch)

    def test_moved_camera_still_keeps_rally_active(self):
        dets = fast_rally_dets()
        with tempfile.TemporaryDirectory() as d:
            batch, rallies = batch_reference(d, dets, [0, 1], camera_moves={1: 0})
        self.assertEqual(len(rallies), 1)  # needs both cameras (min_rally_cams = 2)
        self.assertEqual(set(batch.cams.astype(str)), {"0"})
        self.assertMatchesBatch(run_replay(dets, [0, 1], [0, 1], moves={1: 0}), batch)

    def test_bounce_after_rally_end_not_announced(self):
        fast = fast_rally_dets(frames=range(0, 120))
        # a slow ball (not "fast") bouncing in the rally's trailing gap, before it closes
        slow = fast_rally_dets(frames=range(131, 240), bounces_at=(165.4,), du=3.0, u0=-300.0, seed=1)
        dets = pd.concat([fast, slow])
        with tempfile.TemporaryDirectory() as d:
            batch, rallies = batch_reference(d, dets, [0, 1])
        self.assertEqual(len(rallies), 1)
        ann = run_replay(dets, [0, 1], [0, 1])
        self.assertTrue(all(a.call.t < rallies[0][1] for _, a in ann))
        self.assertMatchesBatch(ann, batch)

    def test_take_ending_mid_rally_flushes(self):
        dets = fast_rally_dets(frames=range(0, 96))
        with tempfile.TemporaryDirectory() as d:
            batch, _ = batch_reference(d, dets, [0, 1])
        ann = run_replay(dets, [0, 1], [0, 1])
        self.assertEqual(len(batch), 2)
        self.assertTrue(any(f is None for f, _ in ann))  # the last one came from finish()
        self.assertMatchesBatch(ann, batch)

    def test_unconfirmed_rally_announces_nothing(self):
        dets = fast_rally_dets(frames=range(0, 30), bounces_at=(18.4,))
        with tempfile.TemporaryDirectory() as d:
            batch, rallies = batch_reference(d, dets, [0, 1])
        self.assertEqual((len(batch), len(rallies)), (0, 0))
        self.assertEqual(run_replay(dets, [0, 1], [0, 1]), [])

    def test_late_confirmation_still_has_mov_rows(self):
        # 4 cameras need 3 per rally: cams 0 and 1 make the rally active; cams 2 and 3 join late,
        # so confirmation waits for them
        dets = fast_rally_dets(
            cams=(0, 1, 2, 3), frames=range(0, 220), bounces_at=(40.4, 85.6, 130.6), seen_from={2: 100, 3: 100}
        )
        with tempfile.TemporaryDirectory() as d:
            batch, rallies = batch_reference(d, dets, [0, 1])
        self.assertEqual(len(rallies), 1)
        ann = run_replay(dets, [0, 1, 2, 3], [0, 1])
        first = min(ann, key=lambda fa: fa[1].call.t)
        self.assertGreater(first[0] - first[1].call.t, 60)  # held until the late confirmation
        self.assertMatchesBatch(ann, batch)

    def test_emit_frame_is_push_frame(self):
        ann = run_replay(fast_rally_dets(frames=range(0, 200)), [0, 1], [0, 1])
        self.assertEqual(len(ann), 2)
        for f, a in ann:
            self.assertEqual(a.emit_frame, f)
            self.assertGreater(a.emit_frame, a.call.t)
            self.assertAlmostEqual(a.delay_s, (a.emit_frame - a.call.t) / 30.0)


if __name__ == "__main__":
    unittest.main()


class TestRallyBoundaryState(unittest.TestCase):
    """Bounces the old rally's live linker found after the close decision must not leak."""

    def _replay_with_leftover(self):
        from linecaller.calls.bounce_2d import Bounce2D, TrackLinker

        rp = Replay({0: make_cal(0)}, [0], "singles", 30.0)
        rp.linkers, rp.emitted = {0: TrackLinker(30.0)}, {0: []}
        rp.pending = [Bounce2D(0, 180.0, 600.0, 600.0, 5.0, [])]  # t after the rally's end (130)
        return rp

    def test_close_drops_live_bounces_of_that_rally(self):
        from linecaller.calls.stream_rallies import RallyEvent

        rp = self._replay_with_leftover()
        rp._search = lambda now: None
        rp._on_rally(RallyEvent("close", 1, 0, 130))
        self.assertEqual(rp.pending, [])

    def test_discard_drops_live_bounces_of_that_rally(self):
        from linecaller.calls.stream_rallies import RallyEvent

        rp = self._replay_with_leftover()
        rp._on_rally(RallyEvent("discard", -1, 0, 130))
        self.assertEqual(rp.pending, [])
