import contextlib
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

from linecaller.core import eval_labels
from linecaller.tools import review_calls as rc
from tests.test_helpers_calibration import synthetic_cal

NAN = float("nan")


def calls_df():
    cols = [
        "event",
        "rally",
        "t",
        "half",
        "cams",
        "x",
        "z",
        "spread",
        "agree_min_spread",
        "agree_offset",
        "signed_distance",
        "call",
        "flags",
    ] + [f"{a}_cam{c}" for c in range(6) for a in "xz"]
    rows = [
        dict(
            event=1,
            rally=1,
            t=10.2,
            half="near",
            cams="0 1",
            x=1.0,
            z=8.0,
            spread=0.3,
            agree_min_spread=1.0,
            agree_offset=0.1,
            signed_distance=-1.5,
            call="IN",
            flags="suspect_hit",
            x_cam0=1.1,
            z_cam0=8.1,
        ),
        dict(
            event=2,
            rally=1,
            t=20.0,
            half="far",
            cams="3",
            x=-1.0,
            z=-8.0,
            spread=0.0,
            agree_min_spread=NAN,
            agree_offset=NAN,
            signed_distance=0.4,
            call="OUT",
            flags="single_camera",
        ),
    ]
    df = pd.DataFrame(rows, columns=cols)
    return df


def row(**kw):
    d = dict(x=NAN, z=NAN)
    d.update(kw)
    return d


class BouncePointTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cal = synthetic_cal()

    def test_own_cam_preferred_over_combined(self):
        own = rc.bounce_point(row(x=0.0, z=8.0, x_cam0=2.0, z_cam0=8.0), 0, self.cal)
        comb = rc.bounce_point(row(x=2.0, z=8.0), 0, self.cal)
        other = rc.bounce_point(row(x=0.0, z=8.0), 0, self.cal)
        self.assertIsNotNone(own)
        self.assertEqual(own, comb)
        self.assertNotEqual(own, other)

    def test_fallback_to_combined(self):
        self.assertIsNotNone(rc.bounce_point(row(x=0.0, z=8.0, x_cam0=NAN, z_cam0=NAN), 0, self.cal))

    def test_nan_gives_none(self):
        self.assertIsNone(rc.bounce_point(row(), 0, self.cal))

    def test_off_image_gives_none(self):
        self.assertIsNone(rc.bounce_point(row(x=500.0, z=500.0), 0, self.cal))


class CalAtTest(unittest.TestCase):
    def test_moved_camera_has_no_calibration_from_move_frame(self):
        cals = {0: "cal0", 1: "cal1"}
        moves = {0: 100}
        self.assertEqual(rc.cal_at(cals, moves, 0, 99), "cal0")
        self.assertIsNone(rc.cal_at(cals, moves, 0, 100))
        self.assertEqual(rc.cal_at(cals, moves, 1, 500), "cal1")
        self.assertIsNone(rc.cal_at(cals, moves, 2, 5))


class PayloadTest(unittest.TestCase):
    def labels(self):
        return [
            {
                "session": "s",
                "take": "t",
                "half": "near",
                "frame": 10.0,
                "label": "OUT",
                "close": True,
                "note": "n",
                "labelled_at": "x",
                "event_hint": 1,
            }
        ]

    def test_blind_hides_unlabelled(self):
        ev = rc.events_payload(calls_df(), self.labels(), blind=True)
        for k in rc.REVEAL:
            self.assertIn(k, ev[0])
            self.assertNotIn(k, ev[1])
        for k in ("event", "rally", "t", "half", "cams_shown", "cams"):
            self.assertIn(k, ev[1])
        self.assertEqual(ev[0]["label"], "OUT")
        self.assertTrue(ev[0]["close"])
        self.assertEqual(ev[1]["cams_shown"], [3, 4, 5])
        self.assertEqual(ev[1]["cams"], [3])
        self.assertNotIn("OUT", json.dumps(ev[1]))

    def test_unsure_does_not_reveal(self):
        lab = self.labels()
        lab[0]["label"] = "UNSURE"
        ev = rc.events_payload(calls_df(), lab, blind=True)
        self.assertEqual(ev[0]["label"], "UNSURE")
        for k in rc.REVEAL:
            self.assertNotIn(k, ev[0])
        lab[0]["label"] = "NOT_BOUNCE"
        self.assertIn("call", rc.events_payload(calls_df(), lab, blind=True)[0])

    def test_not_blind_includes_all(self):
        ev = rc.events_payload(calls_df(), [], blind=False)
        for e in ev:
            for k in rc.REVEAL:
                self.assertIn(k, e)
        json.dumps(ev)  # NaN-free enough to serialise
        self.assertIsNone(ev[1]["agree_min_spread"])

    def test_label_in_other_half_does_not_match(self):
        lab = self.labels()
        lab[0]["half"] = "far"
        self.assertNotIn("call", rc.events_payload(calls_df(), lab)[0])


def write_video(path, n=30):
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 30, (1280, 720))
    for i in range(n):
        w.write(np.full((720, 1280, 3), 5 * i, np.uint8))
    w.release()


class ExtractTest(unittest.TestCase):
    def test_extract(self):
        with tempfile.TemporaryDirectory() as d:
            take = Path(d)
            for c in (0, 1, 2, 3):
                write_video(take / f"camera_{c}_X.mp4")
            cals = {c: synthetic_cal(camera_id=c) for c in range(6)}
            cache = take / "cache"
            rc.extract(take, calls_df(), cals, cache)
            names = sorted(p.name for p in cache.iterdir())
            want = sorted(
                [
                    f"{k}_{e}_{fr}_{c}.jpg"
                    for k in ("strip", "ctx")
                    for e, fr, cs in ((1, 10, (0, 1, 2)), (2, 20, (3,)))
                    for c in cs
                ]
            )
            self.assertEqual(names, want)
            strip = cv2.imread(str(cache / "strip_1_10_0.jpg"))
            self.assertEqual(strip.shape[:2], (220, 11 * 220))
            self.assertEqual(cv2.imread(str(cache / "ctx_1_10_0.jpg")).shape[1], rc.CTX_W)
            # event 2 is at frame 20, strip covers 15..25; frames 25.. exist (n=30) so not black
            self.assertGreater(cv2.imread(str(cache / "strip_2_20_3.jpg")).mean(), 10)
            mt = {p.name: p.stat().st_mtime_ns for p in cache.iterdir()}
            rc.extract(take, calls_df(), cals, cache)
            self.assertEqual(mt, {p.name: p.stat().st_mtime_ns for p in cache.iterdir()})

    def test_extract_half_window(self):
        with tempfile.TemporaryDirectory() as d:
            take = Path(d)
            write_video(take / "camera_0_X.mp4")
            rc.extract(take, calls_df().iloc[:1], {}, take / "cache", half=10)
            strip = cv2.imread(str(take / "cache" / "strip_1_10_0.jpg"))
            self.assertEqual(strip.shape[1], 21 * 220)

    def test_match_tolerance(self):
        labels = [{"half": "near", "frame": 13.5, "label": "IN"}]
        self.assertIsNotNone(rc._match(labels, "near", 10.0, tol=4.0))
        self.assertIsNone(rc._match(labels, "near", 10.0, tol=2.0))

    def test_changed_t_makes_new_files(self):
        with tempfile.TemporaryDirectory() as d:
            take = Path(d)
            write_video(take / "camera_3_X.mp4")
            df = calls_df()
            rc.extract(take, df, {}, take / "cache")
            df.loc[1, "t"] = 22.0
            rc.extract(take, df, {}, take / "cache")
            names = {p.name for p in (take / "cache").iterdir()}
            self.assertLessEqual({"strip_2_20_3.jpg", "strip_2_22_3.jpg", "ctx_2_22_3.jpg"}, names)
            self.assertFalse([n for n in names if ".tmp" in n])

    def test_ctx_has_no_circle(self):
        with tempfile.TemporaryDirectory() as d:
            take = Path(d)
            write_video(take / "camera_0_X.mp4")
            rc.extract(take, calls_df(), {}, take / "cache")
            ctx = cv2.imread(str(take / "cache" / "ctx_1_10_0.jpg"))
            red = (ctx[..., 2] > 200) & (ctx[..., 1] < 60) & (ctx[..., 0] < 60)
            self.assertEqual(int(red.sum()), 0)

    def test_missing_frames_black(self):
        with tempfile.TemporaryDirectory() as d:
            take = Path(d)
            write_video(take / "camera_3_X.mp4", n=18)  # event 2 needs 15..25
            rc.extract(take, calls_df(), {}, take / "cache")
            strip = cv2.imread(str(take / "cache" / "strip_2_20_3.jpg"))
            self.assertEqual(strip.shape[:2], (220, 11 * 220))
            self.assertEqual(strip[:, -220:].max(), 0)


def req(url, data=None):
    r = urllib.request.Request(url, data=None if data is None else json.dumps(data).encode())
    try:
        with urllib.request.urlopen(r) as f:
            return f.status, json.loads(f.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


class DoublesServerTest(unittest.TestCase):
    def test_doubles_calls_shown_and_stored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            take = root / "rec" / "2026-01-01" / "10-00-00"
            (take / "analysis").mkdir(parents=True)
            calls_df().assign(mode="doubles").to_csv(take / "analysis" / "calls.csv", index=False)
            (root / "calib").mkdir()
            labels = root / "bounces.json"
            srv = rc.make_server(take, root / "calib", labels, 0, blind=True)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                base = f"http://127.0.0.1:{srv.server_address[1]}"
                self.assertIn(">DOUBLES<", page_html(base))
                req(base + "/label", {"event": 2, "label": "OUT"})
                (s,) = eval_labels.load_labels(str(labels))
                self.assertEqual(s["mode"], "doubles")
                # a singles-era label: note/close edits keep its mode, a new label value restamps it
                old = dict(s, mode="singles")
                eval_labels.save_labels(str(labels), [old])
                req(base + "/label", {"event": 2, "note": "alley"})
                req(base + "/label", {"event": 2, "close": True})
                (s,) = eval_labels.load_labels(str(labels))
                self.assertEqual((s["mode"], s["note"], s["close"]), ("singles", "alley", True))
                req(base + "/label", {"event": 2, "label": "IN"})
                (s,) = eval_labels.load_labels(str(labels))
                self.assertEqual(s["mode"], "doubles")
                # a pre-mode label stays without a mode on a note-only edit
                eval_labels.save_labels(str(labels), [{k: v for k, v in s.items() if k != "mode"}])
                req(base + "/label", {"event": 2, "note": "x"})
                (s,) = eval_labels.load_labels(str(labels))
                self.assertNotIn("mode", s)
            finally:
                srv.shutdown()
                srv.server_close()


class OnlyFlagServerTest(unittest.TestCase):
    def test_only_flag_filters_events_and_labels(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            take = root / "rec" / "2026-01-01" / "10-00-00"
            (take / "analysis").mkdir(parents=True)
            df = calls_df()
            df.loc[1, "flags"] = "rally_start single_camera"
            df.to_csv(take / "analysis" / "calls.csv", index=False)
            (root / "calib").mkdir()
            labels = root / "bounces.json"
            srv = rc.make_server(take, root / "calib", labels, 0, blind=True, only="single_camera", host="127.0.0.1")
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                base = f"http://127.0.0.1:{srv.server_address[1]}"
                _, ev = req(base + "/events")
                self.assertEqual([e["event"] for e in ev], [2])
                self.assertEqual(req(base + "/label", {"event": 1, "label": "IN"})[0], 400)
                self.assertEqual(req(base + "/label", {"event": 2, "label": "OUT"})[0], 200)
            finally:
                srv.shutdown()
                srv.server_close()

    def test_calls_file_replaces_the_takes_calls_and_labels_go_to_the_take(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            take = root / "rec" / "2026-01-01" / "10-00-00"
            (take / "analysis").mkdir(parents=True)
            calls_df().to_csv(take / "analysis" / "calls.csv", index=False)
            other = root / "review" / "calls.csv"
            other.parent.mkdir()
            calls_df().iloc[[1]].to_csv(other, index=False)
            (root / "calib").mkdir()
            labels = root / "bounces.json"
            srv = rc.make_server(take, root / "calib", labels, 0, blind=True, calls_path=other)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                base = f"http://127.0.0.1:{srv.server_address[1]}"
                _, ev = req(base + "/events")
                self.assertEqual([e["event"] for e in ev], [2])
                self.assertEqual(req(base + "/label", {"event": 2, "label": "OUT"})[0], 200)
                (lab,) = json.loads(labels.read_text())["labels"]
                self.assertEqual((lab["session"], lab["take"], lab["label"]), ("2026-01-01", "10-00-00", "OUT"))
                self.assertFalse((take / "analysis" / "review_cache").exists())
            finally:
                srv.shutdown()
                srv.server_close()

    def test_only_matches_whole_flag(self):
        df = calls_df()
        df.loc[0, "flags"] = "not_single_camera_x"
        self.assertEqual(list(rc.filter_flag(df, "single_camera")["event"]), [2])
        self.assertEqual(list(rc.filter_flag(df, None)["event"]), [1, 2])


class PageTest(unittest.TestCase):
    def test_js_guards(self):
        for snippet in (
            "const idx=i",
            "E[idx]=j",
            "if(i===idx)draw()",
            "ev.ctrlKey||ev.metaKey||ev.altKey||ev.repeat",
            "no events",
            "catch(err)",
            "e.frame",
            "let Q=Promise.resolve()",
            "Q=Q.then(f,f)",
            "enqueue(()=>save({label:map[k]}))",
            "enqueue(()=>save({note:v}))",
            'id="hint"',
        ):
            self.assertIn(snippet, rc.PAGE)
        self.assertNotIn("E[i]=j", rc.PAGE)


def page_html(base):
    with urllib.request.urlopen(base + "/") as f:
        return f.read().decode()


class CallsModeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_column_wins(self):
        (self.d / "take.json").write_text('{"mode": "singles"}')
        df = calls_df().assign(mode="doubles")
        self.assertEqual(rc.calls_mode(df, self.d), "doubles")

    def test_legacy_calls_are_singles_even_if_take_json_says_doubles(self):
        self.assertEqual(rc.calls_mode(calls_df(), self.d), "singles")
        (self.d / "take.json").write_text('{"mode": "doubles"}')
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(rc.calls_mode(calls_df(), self.d), "singles")
        self.assertIn("re-run call_lines", out.getvalue())

    def test_mixed_or_bad_column_raises(self):
        df = calls_df()
        df["mode"] = ["singles", "doubles"]
        with self.assertRaises(ValueError):
            rc.calls_mode(df, self.d)
        with self.assertRaises(ValueError):
            rc.calls_mode(calls_df().assign(mode="mixed"), self.d)


class Server60fpsTest(unittest.TestCase):
    def test_relabel_replaces_label_within_60fps_tolerance(self):
        """At 60 fps a label 3 frames from its event (tol 4) is edited in place, not duplicated."""
        from unittest import mock

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            take = root / "rec" / "2026-01-01" / "10-00-00"
            (take / "analysis").mkdir(parents=True)
            calls_df().to_csv(take / "analysis" / "calls.csv", index=False)
            (root / "calib").mkdir()
            labels = root / "eval" / "bounces.json"
            t = float(calls_df().iloc[0]["t"])
            eval_labels.save_labels(
                str(labels),
                [
                    {
                        "session": "2026-01-01",
                        "take": "10-00-00",
                        "half": "near",
                        "frame": t - 3.0,
                        "label": "IN",
                        "close": False,
                        "note": "",
                        "labelled_at": "x",
                        "event_hint": 1,
                    }
                ],
            )
            with mock.patch.object(rc, "take_fps", return_value=60.0):
                srv = rc.make_server(take, root / "calib", labels, 0, blind=True)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                code, _ = req(f"http://127.0.0.1:{srv.server_address[1]}/label", {"event": 1, "label": "OUT"})
            finally:
                srv.shutdown()
                srv.server_close()
            self.assertEqual(code, 200)
            saved = eval_labels.load_labels(str(labels))
            self.assertEqual([l["label"] for l in saved], ["OUT"])


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.take = root / "rec" / "2026-01-01" / "10-00-00"
        (self.take / "analysis").mkdir(parents=True)
        calls_df().to_csv(self.take / "analysis" / "calls.csv", index=False)
        (root / "calib").mkdir()
        self.labels = root / "eval" / "bounces.json"
        self.srv = rc.make_server(self.take, root / "calib", self.labels, 0, blind=True)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def test_blind_then_label_reveals(self):
        _, ev = req(self.base + "/events")
        self.assertNotIn("call", ev[0])
        code, out = req(self.base + "/label", {"event": 1, "label": "IN", "close": True, "note": "hi"})
        self.assertEqual(code, 200)
        self.assertEqual(out["call"], "IN")
        self.assertEqual(out["label"], "IN")
        saved = eval_labels.load_labels(str(self.labels))
        self.assertEqual(len(saved), 1)
        s = saved[0]
        self.assertEqual((s["session"], s["take"], s["half"]), ("2026-01-01", "10-00-00", "near"))
        self.assertAlmostEqual(s["frame"], 10.2)
        self.assertTrue(s["close"])
        _, ev = req(self.base + "/events")
        self.assertIn("call", ev[0])
        self.assertNotIn("call", ev[1])

    def test_legacy_calls_are_singles_on_page_and_label(self):
        self.assertIn(">SINGLES<", page_html(self.base))
        req(self.base + "/label", {"event": 1, "label": "IN"})
        (s,) = eval_labels.load_labels(str(self.labels))
        self.assertEqual(s["mode"], "singles")

    def test_provenance_first_write_and_carry_forward(self):
        req(self.base + "/label", {"event": 1, "label": "IN"})
        req(self.base + "/label", {"event": 1, "label": "OUT"})
        req(self.base + "/label", {"event": 1, "close": True})
        (s,) = eval_labels.load_labels(str(self.labels))
        self.assertEqual((s["label"], s["blind"], s["first_label"]), ("OUT", True, "IN"))

    def test_u_then_i_then_o_records_revealed_label(self):
        req(self.base + "/label", {"event": 1, "label": "UNSURE"})
        (s,) = eval_labels.load_labels(str(self.labels))
        self.assertNotIn("revealed_label", s)
        req(self.base + "/label", {"event": 1, "label": "IN"})
        req(self.base + "/label", {"event": 1, "label": "OUT"})
        (s,) = eval_labels.load_labels(str(self.labels))
        self.assertEqual((s["label"], s["first_label"], s["revealed_label"]), ("OUT", "UNSURE", "IN"))

    def test_first_write_revealing_sets_revealed_label(self):
        req(self.base + "/label", {"event": 1, "label": "OUT"})
        req(self.base + "/label", {"event": 1, "label": "IN"})
        (s,) = eval_labels.load_labels(str(self.labels))
        self.assertEqual(s["revealed_label"], "OUT")

    def test_provenance_unsure_first_then_label(self):
        req(self.base + "/label", {"event": 1, "label": "UNSURE"})
        _, ev = req(self.base + "/events")
        self.assertNotIn("call", ev[0])
        req(self.base + "/label", {"event": 1, "label": "IN"})
        (s,) = eval_labels.load_labels(str(self.labels))
        self.assertEqual(s["first_label"], "UNSURE")

    def test_legacy_label_stays_unknown(self):
        row = {
            "session": "2026-01-01",
            "take": "10-00-00",
            "half": "near",
            "frame": 10.2,
            "label": "IN",
            "close": False,
            "note": "",
            "labelled_at": "x",
            "event_hint": 1,
        }
        eval_labels.save_labels(str(self.labels), [row])
        req(self.base + "/label", {"event": 1, "close": True})
        (s,) = eval_labels.load_labels(str(self.labels))
        self.assertNotIn("blind", s)
        self.assertNotIn("first_label", s)

    def test_toggle_close_keeps_label(self):
        req(self.base + "/label", {"event": 1, "label": "OUT"})
        code, out = req(self.base + "/label", {"event": 1, "close": True})
        self.assertEqual((code, out["label"], out["close"]), (200, "OUT", True))
        self.assertEqual(len(eval_labels.load_labels(str(self.labels))), 1)

    def test_bad_requests(self):
        for body in ({"event": 1, "label": "MAYBE"}, {"event": 1}, {"event": 99, "label": "IN"}, {"label": "IN"}):
            code, out = req(self.base + "/label", body)
            self.assertEqual(code, 400, body)
            self.assertIn("error", out)
        self.assertEqual(eval_labels.load_labels(str(self.labels)), [])

    def test_payload_frame(self):
        self.assertEqual(req(self.base + "/events")[1][0]["frame"], 10)

    def test_path_traversal(self):
        for p in (
            "/img/../../x",
            "/img/..%2F..%2Fx",
            "/img/%2e%2e/analysis/calls.csv",
            "/img/nothing.jpg",
            "/img/strip_1_10_0.tmp.jpg",
        ):
            code, _ = req(self.base + p)
            self.assertGreaterEqual(code, 400, p)
            self.assertLess(code, 500, p)

    def test_concurrent_posts(self):
        codes = []

        def go(i):
            codes.append(req(self.base + "/label", {"event": 1 + i % 2, "label": "IN" if i % 3 else "OUT"})[0])

        ts = [threading.Thread(target=go, args=(i,)) for i in range(20)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(codes, [200] * 20)
        saved = json.loads(self.labels.read_text())["labels"]
        self.assertEqual(len(saved), 2)
        self.assertEqual(sorted(l["half"] for l in saved), ["far", "near"])
        self.assertEqual([p.name for p in self.labels.parent.iterdir()], ["bounces.json"])


if __name__ == "__main__":
    unittest.main()
