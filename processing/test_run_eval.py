import contextlib
import io
import os
import sys
import tempfile
import unittest

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "eval"))
import run_eval as re_  # noqa: E402


def calls(rows):
    """rows: (t, half, call[, flags])"""
    out = []
    for i, r in enumerate(rows):
        flags = r[3] if len(r) > 3 else ""
        out.append(dict(event=i + 1, rally=1, t=r[0], half=r[1], call=r[2], flags=flags))
    return pd.DataFrame(out)


def lab(frame, label, half="near", close=False):
    return dict(session="s", take="t", half=half, frame=frame, label=label, close=close,
                note="", labelled_at="x", event_hint=None)


class MatchTest(unittest.TestCase):
    def test_other_half_does_not_match(self):
        pairs = re_.match(calls([(100.0, "near", "IN")]), [lab(100.0, "IN", half="far")])
        self.assertIn((0, None), pairs)
        self.assertIn((None, lab(100.0, "IN", half="far")), pairs)

    def test_nearest_only(self):
        df = calls([(100.0, "near", "IN"), (101.0, "near", "OUT")])
        pairs = re_.match(df, [lab(100.8, "OUT")])
        matched = [p for p in pairs if p[0] is not None and p[1] is not None]
        self.assertEqual([m[0] for m in matched], [1])
        self.assertIn((0, None), pairs)

    def test_out_of_tolerance(self):
        pairs = re_.match(calls([(100.0, "near", "IN")]), [lab(103.0, "IN")])
        self.assertEqual(len(pairs), 2)
        self.assertTrue(all(p[0] is None or p[1] is None for p in pairs))


class ScoreTest(unittest.TestCase):
    def test_perfect(self):
        df = calls([(10.0, "near", "IN"), (50.0, "far", "OUT")])
        s = re_.score(df, [lab(10.0, "IN"), lab(50.0, "OUT", half="far")])
        self.assertEqual(s["acc_all"], (2, 2))
        self.assertEqual(s["precision"], (2, 2))
        self.assertEqual(s["n_calls"], 2)
        self.assertEqual(s["n_matched"], 2)
        self.assertEqual(s["n_unmatched_labels"], 0)

    def test_wrong_call_and_confusion(self):
        df = calls([(10.0, "near", "IN"), (50.0, "near", "IN")])
        s = re_.score(df, [lab(10.0, "IN"), lab(50.0, "OUT")])
        self.assertEqual(s["acc_all"], (1, 2))
        self.assertEqual(s["confusion"]["IN"], {"IN": 1, "OUT": 1})

    def test_not_bounce(self):
        df = calls([(10.0, "near", "IN"), (50.0, "near", "OUT")])
        s = re_.score(df, [lab(10.0, "IN"), lab(50.0, "NOT_BOUNCE")])
        self.assertEqual(s["precision"], (1, 2))
        self.assertEqual(s["acc_all"], (1, 1))
        self.assertEqual(s["confusion"]["OUT"], {"NOT_BOUNCE": 1})

    def test_unsure(self):
        df = calls([(10.0, "near", "IN"), (50.0, "near", "OUT")])
        s = re_.score(df, [lab(10.0, "IN"), lab(50.0, "UNSURE")])
        self.assertEqual(s["n_unsure"], 1)
        self.assertEqual(s["acc_all"], (1, 1))
        self.assertEqual(s["precision"], (1, 1))
        self.assertEqual(s["n_labelled"], 2)

    def test_close_clear(self):
        df = calls([(10.0, "near", "IN"), (50.0, "near", "IN"), (90.0, "near", "OUT")])
        s = re_.score(df, [lab(10.0, "IN", close=True), lab(50.0, "OUT", close=True),
                           lab(90.0, "OUT")])
        self.assertEqual(s["acc_close"], (1, 2))
        self.assertEqual(s["acc_clear"], (1, 1))

    def test_unmatched_label(self):
        df = calls([(10.0, "near", "IN")])
        s = re_.score(df, [lab(10.0, "IN"), lab(200.0, "OUT")])
        self.assertEqual(s["n_unmatched_labels"], 1)
        self.assertEqual(s["n_matched"], 1)
        self.assertEqual(s["n_labelled"], 2)

    def test_by_flag(self):
        df = calls([(10.0, "near", "IN", "suspect_hit single_camera"),
                    (50.0, "near", "OUT", "")])
        s = re_.score(df, [lab(10.0, "OUT"), lab(50.0, "OUT")])
        self.assertEqual(s["by_flag"]["suspect_hit"]["acc"], (0, 1))
        self.assertEqual(s["by_flag"]["not_suspect"]["acc"], (1, 1))
        self.assertEqual(s["by_flag"]["single_camera"]["acc"], (0, 1))
        self.assertEqual(s["by_flag"]["multi_camera"]["acc"], (1, 1))
        self.assertEqual(s["by_flag"]["multi_camera"]["precision"], (1, 1))

    def test_empty_labels(self):
        s = re_.score(calls([(10.0, "near", "IN")]), [])
        self.assertEqual(s["acc_all"], (0, 0))
        self.assertEqual(s["n_labelled"], 0)


class ReportTest(unittest.TestCase):
    def test_report(self):
        full = re_.score(calls([(10.0, "near", "IN")]), [lab(10.0, "IN")])
        empty = re_.score(calls([(10.0, "near", "IN")]), [])
        txt = re_.report("s", {"a": full, "b": empty, "c": None})
        self.assertIn("1/1", txt)
        self.assertIn("n/a", txt)
        self.assertIn("c", txt)
        self.assertIn("missing", txt.lower())
        self.assertIn("70%", txt)


class MainTest(unittest.TestCase):
    def test_main_writes_out(self):
        import eval_labels as el
        with tempfile.TemporaryDirectory() as d:
            ad = os.path.join(d, "recordings", "s", "t1", "analysis")
            os.makedirs(ad)
            calls([(10.0, "near", "IN")]).to_csv(os.path.join(ad, "calls.csv"), index=False)
            lp = os.path.join(d, "labels.json")
            l = lab(10.0, "IN")
            l["take"] = "t1"
            el.save_labels(lp, [l])
            out = os.path.join(d, "out", "report.md")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                re_.main(["--root", d, "--labels", lp, "--session", "s",
                          "--takes", "t1", "t2", "--out", out])
            with open(out) as f:
                txt = f.read()
            self.assertIn("1/1", txt)
            self.assertIn("t2", txt)
            self.assertEqual(buf.getvalue().strip(), txt.strip())

    def _run(self, d, extra):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            re_.main(["--root", d, "--labels", os.path.join(d, "none.json"),
                      "--session", "s"] + extra)
        return buf.getvalue()

    def test_empty_calls_csv_treated_as_missing(self):
        with tempfile.TemporaryDirectory() as d:
            ad = os.path.join(d, "recordings", "s", "t1", "analysis")
            os.makedirs(ad)
            open(os.path.join(ad, "calls.csv"), "w").close()
            txt = self._run(d, ["--takes", "t1"])
            self.assertIn("t1", txt)
            self.assertIn("missing", txt.lower())

    def test_default_takes_union_of_labels_and_dirs(self):
        import eval_labels as el
        with tempfile.TemporaryDirectory() as d:
            for t in ("b", "a"):
                ad = os.path.join(d, "recordings", "s", t, "analysis")
                os.makedirs(ad)
                calls([(10.0, "near", "IN")]).to_csv(os.path.join(ad, "calls.csv"), index=False)
            os.makedirs(os.path.join(d, "recordings", "s", "nocalls"))
            lp = os.path.join(d, "labels.json")
            l = lab(10.0, "IN")
            l["take"] = "c"
            el.save_labels(lp, [l])
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                re_.main(["--root", d, "--labels", lp, "--session", "s"])
            txt = buf.getvalue()
            self.assertLess(txt.index("## a"), txt.index("## b"))
            self.assertLess(txt.index("## b"), txt.index("## c"))
            self.assertNotIn("nocalls", txt)
            self.assertIn("n/a", txt)

    def test_default_takes_without_labels(self):
        with tempfile.TemporaryDirectory() as d:
            ad = os.path.join(d, "recordings", "s", "a", "analysis")
            os.makedirs(ad)
            calls([(10.0, "near", "IN")]).to_csv(os.path.join(ad, "calls.csv"), index=False)
            txt = self._run(d, [])
            self.assertIn("## a", txt)
            self.assertIn("n/a", txt)


if __name__ == "__main__":
    unittest.main()
