import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import match_settings as ms
import rig


def _rig(*ids):
    return rig.Rig(tuple(rig.Camera(i, "BASELINE_NEAR", "near") for i in ids))


class TestMatchSettings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_file_is_singles(self):
        self.assertEqual(ms.load_mode(self.d), "singles")

    def test_reads_file(self):
        (self.d / "take.json").write_text('{"mode": "doubles"}')
        self.assertEqual(ms.load_mode(self.d), "doubles")

    def test_override_wins(self):
        (self.d / "take.json").write_text('{"mode": "doubles"}')
        self.assertEqual(ms.load_mode(self.d, "singles"), "singles")

    def test_save_round_trip(self):
        ms.save_mode(self.d, "doubles")
        self.assertEqual(json.loads((self.d / "take.json").read_text()), {"mode": "doubles"})
        self.assertEqual(ms.load_mode(self.d), "doubles")

    def test_bad_values_raise(self):
        for text in ('{"mode": "mixed"}', '{"mode": "Doubles"}', '["doubles"]', 'not json'):
            (self.d / "take.json").write_text(text)
            with self.assertRaises(ValueError, msg=text):
                ms.load_mode(self.d)
        with self.assertRaises(ValueError):
            ms.load_mode(self.d, "mixed")
        with self.assertRaises(ValueError):
            ms.save_mode(self.d, "triples")


if __name__ == "__main__":
    unittest.main()


class TestCameraMoves(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.take = Path(self._tmp.name)

    def test_missing_file_is_empty(self):
        self.assertEqual(ms.load_camera_moves(self.take), {})

    def test_reads_file(self):
        (self.take / "take.json").write_text('{"camera_moves": {"0": 4508}}')
        self.assertEqual(ms.load_camera_moves(self.take), {0: 4508})

    def test_bad_file_raises(self):
        for moves in ('[1]', '{"x": 1}', '{"0": "a"}', '{"0": -1}', '{"9": 5}'):
            bad = '{"camera_moves": %s}' % moves
            (self.take / "take.json").write_text(bad)
            with self.assertRaises(ValueError, msg=bad):
                ms.load_camera_moves(self.take)
        (self.take / "take.json").write_text("nope")
        with self.assertRaises(ValueError):
            ms.load_camera_moves(self.take)

    def test_rejects_camera_not_in_rig(self):
        # rig has ids 0-5; 6 is not a camera
        (self.take / "take.json").write_text('{"camera_moves": {"6": 100}}')
        with self.assertRaisesRegex(ValueError, "bad camera '6'"):
            ms.load_camera_moves(self.take)

    def test_accepts_rig_ids(self):
        with mock.patch.object(ms.rig, "load_rig", return_value=_rig(1, 7)):
            (self.take / "take.json").write_text('{"camera_moves": {"7": 100}}')
            self.assertEqual(ms.load_camera_moves(self.take), {7: 100})

    def test_calibration_valid(self):
        moves = {0: 100}
        self.assertTrue(ms.calibration_valid(moves, 0, 99))
        self.assertFalse(ms.calibration_valid(moves, 0, 100))
        self.assertTrue(ms.calibration_valid(moves, 1, 10_000))

    def test_drop_moved(self):
        import pandas as pd
        mov = pd.DataFrame({"camera_id": [0, 0, 1, 1], "frame": [99, 100, 99, 100]})
        out = ms.drop_moved(mov, {0: 100})
        self.assertEqual(list(zip(out.camera_id, out.frame)), [(0, 99), (1, 99), (1, 100)])


class TestTakeFile(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.take = Path(self._tmp.name)

    def test_missing_file_gives_defaults(self):
        self.assertEqual(ms.load_take(self.take), {})
        self.assertEqual(ms.load_mode(self.take), "singles")
        self.assertEqual(ms.load_camera_moves(self.take), {})
        self.assertFalse(ms.is_excluded(self.take))

    def test_reads_all_keys(self):
        (self.take / "take.json").write_text('{"mode": "doubles", "camera_moves": {"0": 1100}, "excluded": true, "note": "x"}')
        self.assertEqual(ms.load_mode(self.take), "doubles")
        self.assertEqual(ms.load_camera_moves(self.take), {0: 1100})
        self.assertTrue(ms.is_excluded(self.take))

    def test_unknown_key_rejected(self):
        (self.take / "take.json").write_text('{"mdoe": "doubles"}')
        with self.assertRaisesRegex(ValueError, "mdoe"):
            ms.load_take(self.take)

    def test_save_mode_keeps_other_keys(self):
        ms.update_take(self.take, camera_moves={"0": 1100}, note="bumped")
        ms.save_mode(self.take, "doubles")
        self.assertEqual(ms.load_take(self.take), {"camera_moves": {"0": 1100}, "note": "bumped", "mode": "doubles"})

    def test_old_files_are_an_error(self):
        for name in ("match.json", "camera_moves.json"):
            with self.subTest(name=name):
                (self.take / name).write_text("{}")
                with self.assertRaisesRegex(ValueError, "migrate_take_json"):
                    ms.load_mode(self.take)
                (self.take / name).unlink()

    def test_update_leaves_no_temp_file(self):
        ms.update_take(self.take, mode="doubles")
        self.assertEqual(sorted(p.name for p in self.take.iterdir()), ["take.json"])
