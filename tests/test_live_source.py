import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from linecaller.calls.live_source import LiveSession, LiveStats, live_frames
from linecaller.core.calibration import save_calibration
from linecaller.testing import fast_rally_dets, make_cal


def fr(cam, key, capture_ns=0):
    """A stand-in for stream_receiver.Frame; `data` is a key the fake detector looks up."""
    return SimpleNamespace(camera_id=cam, data=key, capture_ns=capture_ns)


class FakeDetector:
    def __init__(self, by_key=None):
        self.by_key = by_key or {}
        self.calls = []

    def detect(self, images):
        self.calls.append(list(images))
        return [list(self.by_key.get(k, [])) for k in images]


class TestLiveFrames(unittest.TestCase):
    def test_keeps_every_second_slot_with_no_gaps_in_frame_numbers(self):
        batches = [[{0: fr(0, ("a", i))} for i in range(4)], [{0: fr(0, ("b", i))} for i in range(4)]]
        det = FakeDetector()
        got = [f for f, _ in live_frames(batches, [0], det.detect)]
        self.assertEqual(got, [0, 1, 2, 3])

    def test_behind_only_the_newest_kept_slot_is_searched(self):
        det = FakeDetector({("x", 4): [(10.0, 20.0, 0.9)], ("x", 0): [(1.0, 1.0, 0.9)]})
        stats = LiveStats()
        batch = [{0: fr(0, ("x", i))} for i in range(6)]  # kept slots 0, 2, 4
        got = list(live_frames([batch], [0], det.detect, stats=stats))
        self.assertEqual(got, [(0, {}), (1, {}), (2, {0: [(10.0, 20.0, 0.9)]})])
        self.assertEqual(det.calls, [[("x", 4)]])
        self.assertEqual(stats.dropped, 2)

    def test_record_sees_every_frame_searched_or_not(self):
        det = FakeDetector({("b", 6): [(10.0, 20.0, 0.9)]})
        b1 = [{0: fr(0, ("a", 0), 100), 1: fr(1, ("a", 1), 300)}, {0: None}]
        b2 = [{0: fr(0, ("b", i), 500 + i), 1: fr(1, ("b", i), 400)} for i in range(8)]  # kept slots 0, 2, 4, 6
        rows = []
        out = list(live_frames([b1, b2], [0, 1], det.detect, record=lambda *a: rows.append(a)))
        self.assertEqual([r[0] for r in rows], [f for f, _ in out])
        self.assertEqual([r[2] for r in rows], [True, False, False, False, True])
        self.assertEqual(rows[1][4], {})
        self.assertEqual(rows[1][3], [0, 1])
        self.assertEqual(rows[0][1], 300)
        self.assertEqual(rows[4][1], 506)

    def test_other_cameras_are_ignored_and_a_missing_camera_gives_nothing(self):
        det = FakeDetector({"c0": [(5.0, 6.0, 0.8)], "c4": [(7.0, 8.0, 0.8)]})
        batch = [{0: fr(0, "c0"), 1: None, 4: fr(4, "c4")}]
        stats = LiveStats()
        got = list(live_frames([batch], [0, 1, 2], det.detect, stats=stats))
        self.assertEqual(got, [(0, {0: [(5.0, 6.0, 0.8)]})])
        self.assertEqual(det.calls, [["c0"]])
        self.assertEqual(stats.cams_seen, {0})

    def test_lag_is_now_minus_the_slot_capture_time(self):
        stats = LiveStats()
        batch = [{0: fr(0, "k", capture_ns=1_000_000_000)}]
        list(live_frames([batch], [0], FakeDetector().detect, stats=stats, clock_ns=lambda: 1_500_000_000))
        self.assertAlmostEqual(stats.lag_s, 0.5)


class TestLiveSession(unittest.TestCase):
    def test_calls_match_the_replay_of_the_same_detections(self):
        df = fast_rally_dets()
        df = df[df.kind == "det"]
        by = {}
        for c, f, x, y, p in df[["camera_id", "frame", "cx", "cy", "conf"]].itertuples(index=False):
            by.setdefault((int(c), int(f)), []).append((float(x), float(y), float(p)))
        n = int(df.frame.max()) + 1
        # 60 fps slots: 30 fps frame f is slot 2f (kept) and 2f + 1 (skipped); one slot per batch
        batches = [[{c: fr(c, (c, s // 2)) for c in (0, 1)}] for s in range(2 * n + 40)]
        det = FakeDetector({(c, f): v for (c, f), v in by.items()})
        with tempfile.TemporaryDirectory() as d:
            for c in (0, 1):
                save_calibration(make_cal(c), Path(d) / f"cam{c}.json")
            s = LiveSession(Path(d), [0, 1], live_frames(batches, [0, 1], det.detect), mode="singles")
            anns = [a for _, step in s.steps() for a in step]
        self.assertEqual(s.fps, 30.0)
        self.assertEqual(sorted(s.cals), [0, 1])
        self.assertEqual([a.call.call for a in anns], ["IN", "OUT"])


if __name__ == "__main__":
    unittest.main()
