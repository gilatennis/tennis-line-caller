import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "tools"))
from compare_calls import compare  # noqa: E402


def df(rows):
    """rows: (t, half, call, rejected)"""
    return pd.DataFrame([dict(event=i + 1, t=t, half=h, call=c, rejected=r)
                         for i, (t, h, c, r) in enumerate(rows)])


OFF = df([(100.0, "near", "IN", ""), (200.0, "far", "OUT", "suspect_hit"), (300.0, "near", "OUT", "")])


class TestCompare(unittest.TestCase):
    def test_identical_files_match_fully(self):
        r = compare(OFF, OFF.copy(), 30.0)
        self.assertEqual((r["n_offline"], r["n_replay"], r["matched"]), (3, 3, 3))
        self.assertEqual((r["same_call"], r["same_rejected"]), (3, 3))
        self.assertEqual((len(r["only_offline"]), len(r["only_replay"])), (0, 0))

    def test_shifted_event_within_tolerance(self):
        rep = OFF.copy()
        rep.loc[0, "t"] = 101.9
        rep.loc[2, "t"] = 302.5  # outside +-2 frames
        r = compare(OFF, rep, 30.0)
        self.assertEqual(r["matched"], 2)
        self.assertEqual([x["t"] for x in r["only_offline"]], [300.0])
        self.assertEqual([x["t"] for x in r["only_replay"]], [302.5])
        self.assertEqual(compare(OFF, rep, 60.0)["matched"], 3)  # tolerance is 4 frames at 60 fps

    def test_other_half_never_matches(self):
        rep = OFF.copy()
        rep.loc[0, "half"] = "far"
        self.assertEqual(compare(OFF, rep, 30.0)["matched"], 2)

    def test_extra_replay_event_listed(self):
        rep = pd.concat([OFF, df([(150.0, "near", "IN", "")])], ignore_index=True)
        r = compare(OFF, rep, 30.0)
        self.assertEqual(r["matched"], 3)
        self.assertEqual([x["t"] for x in r["only_replay"]], [150.0])

    def test_rejection_and_call_differences_counted(self):
        rep = OFF.copy()
        rep.loc[0, "call"] = "OUT"
        rep.loc[1, "rejected"] = float("nan")  # read back from csv as NaN = kept
        r = compare(OFF, rep, 30.0)
        self.assertEqual((r["same_call"], r["same_rejected"]), (2, 2))
        self.assertEqual(len(r["differ"]), 2)


if __name__ == "__main__":
    unittest.main()
