import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "tools"))
import match_settings as ms  # noqa: E402
import migrate_take_json  # noqa: E402


class MigrateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.a = self.root / "2026-01-01/10-00-00"
        self.b = self.root / "2026-01-01/11-00-00"
        self.a.mkdir(parents=True)
        self.b.mkdir(parents=True)
        (self.a / "match.json").write_text('{"mode": "doubles"}')
        (self.a / "camera_moves.json").write_text('{"0": 1100}')

    def test_merges_and_keeps_old_files_as_backup(self):
        migrate_take_json.migrate(self.root)
        self.assertEqual(ms.load_take(self.a), {"mode": "doubles", "camera_moves": {"0": 1100}})
        self.assertFalse((self.a / "match.json").exists())
        self.assertTrue((self.a / "match.json.migrated").exists())
        self.assertTrue((self.a / "camera_moves.json.migrated").exists())
        self.assertFalse((self.b / "take.json").exists())

    def test_dry_run_changes_nothing(self):
        self.assertEqual(migrate_take_json.migrate(self.root, dry_run=True), [self.a])
        self.assertTrue((self.a / "match.json").exists())
        self.assertFalse((self.a / "take.json").exists())

    def test_second_run_changes_nothing(self):
        migrate_take_json.migrate(self.root)
        before = (self.a / "take.json").read_text()
        self.assertEqual(migrate_take_json.migrate(self.root), [])
        self.assertEqual((self.a / "take.json").read_text(), before)

    def test_invalid_settings_raise_before_anything_is_renamed(self):
        (self.a / "match.json").write_text('{"mode": "mixed"}')
        with self.assertRaises(ValueError):
            migrate_take_json.migrate(self.root)
        self.assertTrue((self.a / "match.json").exists())
        self.assertTrue((self.a / "camera_moves.json").exists())
        self.assertFalse((self.a / "take.json").exists())

    def test_existing_take_json_with_unknown_key_raises_before_rename(self):
        (self.a / "take.json").write_text('{"mdoe": "doubles"}')
        with self.assertRaises(ValueError):
            migrate_take_json.migrate(self.root)
        self.assertTrue((self.a / "match.json").exists())

    def test_marks_room_test_excluded(self):
        t = self.root / "2026-09-15/09-20-36"
        t.mkdir(parents=True)
        migrate_take_json.migrate(self.root)
        self.assertTrue(ms.is_excluded(t))
        self.assertIn("room test", json.loads((t / "take.json").read_text())["note"])


if __name__ == "__main__":
    unittest.main()
