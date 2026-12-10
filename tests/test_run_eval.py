import contextlib
import io
import os
import tempfile
import unittest

import pandas as pd

from linecaller.tools import run_eval as re_


def calls(rows):
    """rows: (t, half, call[, flags])"""
    out = []
    for i, r in enumerate(rows):
        flags = r[3] if len(r) > 3 else ""
        out.append(
            dict(
                event=i + 1,
                rally=1,
                t=r[0],
                half=r[1],
                call=r[2],
                flags=flags,
                cams="0",
                x=0.0,
                z=0.0,
                signed_distance=0.0,
            )
        )
    return pd.DataFrame(out)


def lab(frame, label, half="near", close=False):
    return dict(
        session="s",
        take="t",
        half=half,
        frame=frame,
        label=label,
        close=close,
        note="",
        labelled_at="x",
        event_hint=None,
    )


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
        s = re_.score(df, [lab(10.0, "IN", close=True), lab(50.0, "OUT", close=True), lab(90.0, "OUT")])
        self.assertEqual(s["acc_close"], (1, 2))
        self.assertEqual(s["acc_clear"], (1, 1))

    def test_unmatched_label(self):
        df = calls([(10.0, "near", "IN")])
        s = re_.score(df, [lab(10.0, "IN"), lab(200.0, "OUT")])
        self.assertEqual(s["n_unmatched_labels"], 1)
        self.assertEqual(s["n_matched"], 1)
        self.assertEqual(s["n_labelled"], 2)

    def test_by_flag(self):
        df = calls([(10.0, "near", "IN", "suspect_hit single_camera"), (50.0, "near", "OUT", "")])
        s = re_.score(df, [lab(10.0, "OUT"), lab(50.0, "OUT")])
        self.assertEqual(s["by_flag"]["suspect_hit"]["acc"], (0, 1))
        self.assertEqual(s["by_flag"]["not_suspect"]["acc"], (1, 1))
        self.assertEqual(s["by_flag"]["single_camera"]["acc"], (0, 1))
        self.assertEqual(s["by_flag"]["multi_camera"]["acc"], (1, 1))
        self.assertEqual(s["by_flag"]["multi_camera"]["precision"], (1, 1))

    def test_rejected_excluded_and_counted(self):
        df = calls([(10.0, "near", "OUT"), (50.0, "near", "OUT"), (90.0, "near", "IN")])
        df["rejected"] = ["suspect_hit", "suspect_hit", float("nan")]
        s = re_.score(df, [lab(10.0, "NOT_BOUNCE"), lab(50.0, "IN"), lab(90.0, "IN")])
        self.assertEqual(s["precision"], (1, 1))
        self.assertEqual(s["acc_all"], (1, 1))
        self.assertEqual(s["n_rejected"], 2)
        self.assertEqual(s["rejected_real"], (1, 2))  # 1 of 2 scored rejected events was real
        self.assertEqual(s["kept_real"], (1, 2))  # 1 of 2 real bounces survived
        self.assertEqual(s["confusion"]["REJECTED"], {"NOT_BOUNCE": 1, "IN": 1})
        self.assertNotIn("OUT", s["confusion"])
        self.assertEqual(s["by_flag"]["not_suspect"]["precision"], (1, 1))
        txt = re_.report("s", {"a": s})
        self.assertIn("| REJECTED | 1 | 0 | 1 |", txt)
        self.assertIn("rejected by the pipeline: 2 (real bounces among them: 1/2 (50%))", txt)
        self.assertIn("real bounces kept: 1/2 (50%)", txt)

    def test_legacy_calls_nothing_rejected(self):
        s = re_.score(calls([(10.0, "near", "IN")]), [lab(10.0, "IN")])
        self.assertEqual((s["n_rejected"], s["kept_real"]), (0, (1, 1)))

    def test_partial_labelling_warned(self):
        df = calls([(10.0, "near", "IN"), (50.0, "near", "IN")])
        txt = re_.report("s", {"a": re_.score(df, [lab(10.0, "IN")])})
        self.assertIn("WARNING: only 1 of 2 calls labelled", txt)
        none = re_.report("s", {"a": re_.score(df, [])})
        self.assertNotIn("WARNING: only", none)

    def test_empty_labels(self):
        s = re_.score(calls([(10.0, "near", "IN")]), [])
        self.assertEqual(s["acc_all"], (0, 0))
        self.assertEqual(s["n_labelled"], 0)


class ProvenanceTest(unittest.TestCase):
    def prov(self, labels):
        n = len(labels)
        c = calls([(10.0 + 10 * k, "near", "IN") for k in range(n)])
        return re_.score(c, labels)

    def mk(self, k, label, **kw):
        l = lab(10.0 + 10 * k, label)
        l.update(kw)
        return l

    def test_counts(self):
        s = self.prov(
            [
                self.mk(0, "OUT", blind=True, first_label="IN", revealed_label="IN"),  # revised
                self.mk(1, "IN", blind=True, first_label="IN"),  # fine
                self.mk(2, "IN", blind=True, first_label="UNSURE"),  # unsure never revealed
                self.mk(3, "IN", blind=False, first_label="IN"),  # visible
                self.mk(4, "IN"),  # legacy, unknown
                self.mk(5, "OUT"),  # legacy, unknown
                self.mk(6, "OUT", blind=True, first_label="UNSURE", revealed_label="IN"),  # U,I,O revised
                self.mk(7, "OUT", blind=True, first_label="UNSURE"),  # still hidden, not revised
            ]
        )
        self.assertEqual((s["n_revised"], s["n_visible"], s["n_unknown"]), (2, 1, 2))

    def test_report_lines_per_take_and_total(self):
        s = self.prov(
            [
                self.mk(0, "OUT", blind=True, first_label="IN", revealed_label="IN"),
                self.mk(1, "IN", blind=False, first_label="IN"),
            ]
        )
        txt = re_.report("s", {"a": s, "b": s})
        self.assertEqual(txt.count("labels revised after reveal: 1"), 2)  # one per take
        self.assertIn("labels revised after reveal: 2", txt)
        self.assertIn("labels made with call visible: 2", txt)
        self.assertIn("provenance unknown: 0", txt)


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
        self.assertNotIn("70% (70%)", txt)
        self.assertIn("missed bounces are not counted", txt)
        self.assertIn("not recall", txt)


class ModeTest(unittest.TestCase):
    def test_legacy_calls_are_singles(self):
        s = re_.score(calls([(10.0, "near", "IN")]), [lab(10.0, "IN")])
        self.assertEqual((s["mode"], s["n_mode_mismatch"]), ("singles", 0))
        self.assertIn("- mode: singles", re_.report("s", {"a": s}))

    def test_mismatch_counted_and_warned(self):
        df = calls([(10.0, "near", "IN"), (50.0, "near", "OUT")]).assign(mode="doubles")
        labs = [
            dict(lab(10.0, "IN"), mode="singles"),
            dict(lab(50.0, "OUT"), mode="doubles"),
            dict(lab(90.0, "OUT"), mode="singles"),
        ]  # unmatched label still counted
        s = re_.score(df, labs)
        self.assertEqual((s["mode"], s["n_mode_mismatch"]), ("doubles", 2))
        txt = re_.report("s", {"a": s})
        self.assertIn("- mode: doubles", txt)
        self.assertIn("WARNING: 2 labels were made under a different mode", txt)
        self.assertNotIn("different mode", re_.report("s", {"a": re_.score(df, labs[1:2])}))

    def test_total_lists_modes(self):
        a = re_.score(calls([(10.0, "near", "IN")]), [])
        b = re_.score(calls([(10.0, "near", "IN")]).assign(mode="doubles"), [dict(lab(10.0, "IN"), mode="singles")])
        tot = re_._merge([a, b])
        self.assertEqual((tot["mode"], tot["n_mode_mismatch"]), ("doubles, singles", 1))

    def test_mixed_column(self):
        df = calls([(10.0, "near", "IN"), (50.0, "near", "OUT")])
        df["mode"] = ["singles", "doubles"]
        self.assertEqual(re_.calls_mode(df), "invalid (doubles, singles)")
        s = re_.score(df, [dict(lab(10.0, "IN"), mode="singles")])
        self.assertEqual(s["n_mode_mismatch"], 0)
        self.assertIn("mixed or invalid", re_.report("s", {"a": s}))
        self.assertEqual(re_.calls_mode(df.assign(mode="Doubles")), "invalid (Doubles)")


class MainTest(unittest.TestCase):
    def test_main_writes_out(self):
        from linecaller.core import eval_labels as el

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
                re_.main(["--root", d, "--labels", lp, "--session", "s", "--takes", "t1", "t2", "--out", out])
            with open(out) as f:
                txt = f.read()
            self.assertIn("1/1", txt)
            self.assertIn("t2", txt)
            self.assertEqual(buf.getvalue().strip(), txt.strip())

    def test_main_tolerance_follows_take_fps(self):
        """A label 3.5 frames from its event matches in a 60 fps take (tol 4), not at 30 fps (tol 2)."""
        import cv2
        import numpy as np

        from linecaller.core import eval_labels as el

        with tempfile.TemporaryDirectory() as d:
            for take, fps in (("t30", None), ("t60", 60)):
                ad = os.path.join(d, "recordings", "s", take, "analysis")
                os.makedirs(ad)
                calls([(10.0, "near", "IN")]).to_csv(os.path.join(ad, "calls.csv"), index=False)
                if fps:
                    for c in (0, 1):
                        w = cv2.VideoWriter(
                            os.path.join(d, "recordings", "s", take, f"camera_{c}_X.mp4"),
                            cv2.VideoWriter_fourcc(*"mp4v"),
                            fps,
                            (64, 48),
                        )
                        w.write(np.zeros((48, 64, 3), np.uint8))
                        w.release()
            ls = []
            for take in ("t30", "t60"):
                l = lab(13.5, "IN")
                l["take"] = take
                ls.append(l)
            lp = os.path.join(d, "labels.json")
            el.save_labels(lp, ls)
            out = os.path.join(d, "report.md")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                re_.main(["--root", d, "--labels", lp, "--session", "s", "--takes", "t30", "t60", "--out", out])
            txt = open(out).read()
            t30, t60 = txt.split("t60")[0], txt.split("t60")[1].split("## Total")[0]
            self.assertIn("matched: 0", t30)
            self.assertIn("matched: 1", t60)

    def _run(self, d, extra):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            re_.main(["--root", d, "--labels", os.path.join(d, "none.json"), "--session", "s"] + extra)
        return buf.getvalue()

    def test_empty_calls_csv_skipped_with_label_count(self):
        from linecaller.core import eval_labels as el

        with tempfile.TemporaryDirectory() as d:
            ad = os.path.join(d, "recordings", "s", "t1", "analysis")
            os.makedirs(ad)
            open(os.path.join(ad, "calls.csv"), "w").close()
            lp = os.path.join(d, "labels.json")
            ls = []
            for f in (10.0, 20.0):
                l = lab(f, "IN")
                l["take"] = "t1"
                ls.append(l)
            el.save_labels(lp, ls)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                re_.main(["--root", d, "--labels", lp, "--session", "s", "--takes", "t1", "t2"])
            txt = buf.getvalue()
            self.assertIn("calls.csv empty, take skipped", txt)
            self.assertNotIn("missing", txt.split("## t2")[0])
            self.assertEqual(txt.count("labels not scored (take skipped): 2"), 2)  # t1 and Total
            self.assertIn("calls.csv missing, take skipped", txt)
            self.assertIn("labels not scored (take skipped): 0", txt)

    def test_default_takes_union_of_labels_and_dirs(self):
        from linecaller.core import eval_labels as el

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


class CallsOptionTest(unittest.TestCase):
    def test_run_eval_calls_option(self):
        """--calls scores another file under the take (replay output) instead of analysis/calls.csv."""
        from linecaller.core import eval_labels as el

        with tempfile.TemporaryDirectory() as d:
            ad = os.path.join(d, "recordings", "s", "t1", "analysis")
            os.makedirs(os.path.join(ad, "replay"))
            calls([(10.0, "near", "OUT")]).to_csv(os.path.join(ad, "calls.csv"), index=False)
            calls([(10.0, "near", "IN")]).to_csv(os.path.join(ad, "replay", "calls.csv"), index=False)
            lp = os.path.join(d, "labels.json")
            l = lab(10.0, "IN")
            l["take"] = "t1"
            el.save_labels(lp, [l])
            out = os.path.join(d, "report.md")
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                re_.main(
                    [
                        "--root",
                        d,
                        "--labels",
                        lp,
                        "--session",
                        "s",
                        "--takes",
                        "t1",
                        "--calls",
                        "analysis/replay/calls.csv",
                        "--out",
                        out,
                    ]
                )
            txt = open(out).read()
        self.assertIn("1/1", txt)
        self.assertIn("analysis/replay/calls.csv", txt)
