import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "tools"))
from clean_rallies import find_rallies  # noqa: E402
from stream_rallies import RallyTracker  # noqa: E402


def run(seen, fps=30.0):
    rt = RallyTracker(len(seen), fps)
    events = []
    for f in range(seen.shape[1]):
        events += rt.push(f, seen[:, f])
    events += rt.finish(seen.shape[1])
    return rt, events


def closes(events, confirmed_only=True):
    ok = {e.start for e in events if e.kind == "confirm"}
    return [(e.start, e.end) for e in events
            if e.kind == "close" and (e.start in ok or not confirmed_only)]


def steady(n_cams, n, spans, every=2):
    seen = np.zeros((n_cams, n), bool)
    for s, e in spans:
        seen[:, s:e:every] = True
    return seen


class TestRallyTracker(unittest.TestCase):
    def test_matches_find_rallies_on_steady_segments(self):
        seen = steady(4, 1000, [(100, 300), (500, 800)])
        _, ev = run(seen)
        self.assertEqual(closes(ev), [(int(s), int(e)) for s, e in find_rallies(seen)])
        self.assertEqual(len(closes(ev)), 2)

    def test_short_gap_merges_emits_gap_merged(self):
        seen = steady(4, 800, [(100, 300), (320, 500)])
        _, ev = run(seen)
        self.assertIn("gap_merged", [e.kind for e in ev])
        self.assertEqual(closes(ev), [(int(s), int(e)) for s, e in find_rallies(seen)])
        self.assertEqual(len(closes(ev)), 1)

    def test_short_segment_discarded(self):
        seen = steady(4, 400, [(100, 120)])
        _, ev = run(seen)
        self.assertEqual(find_rallies(seen), [])
        self.assertEqual([e.kind for e in ev], ["open", "discard"])

    def test_confirm_at_min_len(self):
        seen = steady(4, 1000, [(100, 600)])
        rt = RallyTracker(4, 30.0)
        confirm_push = None
        for f in range(1000):
            if any(e.kind == "confirm" for e in rt.push(f, seen[:, f])):
                confirm_push = f
                break
        start = 100 - 10  # smoothing widens the active span by SMOOTH frames
        self.assertEqual(confirm_push, start + 45 - 1 + 10)  # min_len, plus the smoothing delay
        self.assertEqual(rt.open[1], True)

    def test_streaming_superset_when_coverage_fades(self):
        # strong start on all cameras, then a long weak tail seen by one camera only
        seen = np.zeros((4, 3000), bool)
        seen[:, 100:200] = True
        seen[0, 200:2000:20] = True
        seen[1, 200:2000:20] = True
        self.assertEqual(find_rallies(seen), [])  # whole-rally coverage too low
        _, ev = run(seen)
        self.assertEqual(len(closes(ev)), 1)     # streaming confirmed it early

    def test_single_camera_rig_lowered_thresholds(self):
        seen = steady(1, 600, [(100, 400)])
        _, ev = run(seen)
        self.assertEqual(closes(ev), [(int(s), int(e)) for s, e in find_rallies(seen)])
        self.assertEqual(len(closes(ev)), 1)

    def test_rally_at(self):
        seen = steady(4, 1000, [(100, 300)])
        rt, ev = run(seen)
        s, e = closes(ev)[0]
        self.assertEqual(rt.rally_at(s + 10.4), s)
        self.assertIs(rt.rally_at(e + 5), False)
        rt2 = RallyTracker(4, 30.0)
        rt2.push(0, seen[:, 0])
        self.assertIsNone(rt2.rally_at(500))     # not decided yet

    def test_fps60(self):
        rt = RallyTracker(4, 60.0)
        self.assertEqual(rt.delay, 20)


if __name__ == "__main__":
    unittest.main()
