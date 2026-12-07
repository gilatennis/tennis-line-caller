import json
import tempfile
import unittest
from pathlib import Path

import match_settings as ms


class TestMatchSettings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_missing_file_is_singles(self):
        self.assertEqual(ms.load_mode(self.d), "singles")

    def test_reads_file(self):
        (self.d / "match.json").write_text('{"mode": "doubles"}')
        self.assertEqual(ms.load_mode(self.d), "doubles")

    def test_override_wins(self):
        (self.d / "match.json").write_text('{"mode": "doubles"}')
        self.assertEqual(ms.load_mode(self.d, "singles"), "singles")

    def test_save_round_trip(self):
        ms.save_mode(self.d, "doubles")
        self.assertEqual(json.loads((self.d / "match.json").read_text()), {"mode": "doubles"})
        self.assertEqual(ms.load_mode(self.d), "doubles")

    def test_bad_values_raise(self):
        for text in ('{"mode": "mixed"}', '{"mode": "Doubles"}', '{}', '["doubles"]', 'not json'):
            (self.d / "match.json").write_text(text)
            with self.assertRaises(ValueError, msg=text):
                ms.load_mode(self.d)
        with self.assertRaises(ValueError):
            ms.load_mode(self.d, "mixed")
        with self.assertRaises(ValueError):
            ms.save_mode(self.d, "triples")


if __name__ == "__main__":
    unittest.main()
