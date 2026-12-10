import json
import os
import tempfile
import unittest

from linecaller.core import eval_labels as el


def mk(frame=100.0, half="near", take="t1", session="s1", label="IN", **kw):
    d = dict(
        session=session,
        take=take,
        half=half,
        frame=frame,
        label=label,
        close=False,
        note="",
        labelled_at="2026-01-01T00:00:00",
        event_hint=None,
    )
    d.update(kw)
    return d


class LabelStoreTest(unittest.TestCase):
    def test_round_trip_and_sorting(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "sub", "bounces.json")
            labels = [mk(frame=50.0, take="b"), mk(frame=10.0, take="a"), mk(frame=5.0, take="b")]
            el.save_labels(p, labels)
            with open(p) as f:
                raw = json.load(f)
            self.assertEqual(raw["version"], 1)
            got = el.load_labels(p)
            self.assertEqual([(x["take"], x["frame"]) for x in got], [("a", 10.0), ("b", 5.0), ("b", 50.0)])

    def test_missing_file(self):
        self.assertEqual(el.load_labels("/nonexistent/zzz.json"), [])

    def test_validate_rejects(self):
        el.validate(mk())
        for bad in (mk(label="MAYBE"), mk(half="mid"), mk(frame="x"), mk(close="yes")):
            with self.assertRaises(ValueError):
                el.validate(bad)

    def test_validate_provenance_fields(self):
        el.validate(mk(blind=True, first_label="UNSURE"))
        el.validate(mk(blind=True, first_label="UNSURE", revealed_label="IN"))
        for bad in (mk(blind="yes"), mk(first_label="MAYBE"), mk(revealed_label="MAYBE")):
            with self.assertRaises(ValueError):
                el.validate(bad)

    def test_validate_mode(self):
        el.validate(mk(mode="singles"))
        el.validate(mk(mode="doubles"))
        for bad in ("mixed", "Doubles", None):
            with self.assertRaises(ValueError):
                el.validate(mk(mode=bad))

    def test_upsert_tolerance(self):
        base = [mk(frame=100.0)]
        out = el.upsert(base, mk(frame=101.9, label="OUT"))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["label"], "OUT")
        self.assertEqual(base[0]["label"], "IN")
        self.assertEqual(len(el.upsert(base, mk(frame=102.1))), 2)

    def test_upsert_other_half_or_take_appends(self):
        base = [mk(frame=100.0)]
        self.assertEqual(len(el.upsert(base, mk(frame=100.0, half="far"))), 2)
        self.assertEqual(len(el.upsert(base, mk(frame=100.0, take="t2"))), 2)

    def test_upsert_validates(self):
        with self.assertRaises(ValueError):
            el.upsert([], mk(label="bad"))

    def test_save_atomic_no_tmp(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "b.json")
            el.save_labels(p, [mk()])
            el.save_labels(p, [mk(), mk(frame=300.0)])
            self.assertEqual([n for n in os.listdir(d) if n.endswith(".tmp")], [])
            with open(p) as f:
                self.assertEqual(len(json.load(f)["labels"]), 2)

    def test_find_nearest_within_tol(self):
        labels = [mk(frame=100.0), mk(frame=103.0, label="OUT"), mk(frame=100.5, half="far")]
        self.assertEqual(el.find(labels, "s1", "t1", "near", 101.0)["frame"], 100.0)
        self.assertEqual(el.find(labels, "s1", "t1", "near", 102.2)["frame"], 103.0)
        self.assertIsNone(el.find(labels, "s1", "t1", "near", 106.0))
        self.assertIsNone(el.find(labels, "s1", "t2", "near", 100.0))
        self.assertEqual(el.find(labels, "s1", "t1", "far", 100.0)["frame"], 100.5)


if __name__ == "__main__":
    unittest.main()
