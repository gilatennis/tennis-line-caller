import contextlib
import json
import tempfile
import unittest
from pathlib import Path

from linecaller.core import rig


class TestRig(unittest.TestCase):
    def _write(self, cams):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = Path(d.name) / "cameras.json"
        p.write_text(json.dumps({"cameras": cams}))
        return p

    def test_repo_rig_matches_old_rule(self):
        r = rig.load_rig()
        self.assertEqual(r.ids, (0, 1, 2, 3, 4, 5))
        self.assertEqual([r.half_of(c) for c in r.ids], ["near"] * 3 + ["far"] * 3)

    def test_half_follows_position_not_id(self):
        p = self._write([{"id": 1, "position": "BASELINE_FAR"}, {"id": 4, "position": "NET_NEAR_LEFT"}])
        r = rig.load_rig(p)
        self.assertEqual(r.half_of(1), "far")
        self.assertEqual(r.half_of(4), "near")
        self.assertEqual(r.ids, (1, 4))

    def test_bad_position_fails_naming_camera(self):
        p = self._write([{"id": 2, "position": "NET_MIDDLE"}])
        with self.assertRaisesRegex(ValueError, "camera 2"):
            rig.load_rig(p)

    def test_duplicate_id_fails_naming_file_and_id(self):
        p = self._write([{"id": 3, "position": "BASELINE_FAR"}, {"id": 3, "position": "NET_NEAR_LEFT"}])
        with self.assertRaisesRegex(ValueError, r"cameras\.json.*duplicate.*3"):
            rig.load_rig(p)

    def test_missing_key_fails_naming_file_and_key(self):
        for entry, key in (({"id": 1}, "position"), ({"position": "BASELINE_FAR"}, "id")):
            with self.subTest(key=key):
                p = self._write([entry])
                with self.assertRaisesRegex(ValueError, rf"cameras\.json.*{key}"):
                    rig.load_rig(p)

    def test_unknown_camera_id(self):
        with self.assertRaisesRegex(KeyError, "9"):
            rig.load_rig().half_of(9)

    def test_default_path_independent_of_cwd(self):
        with tempfile.TemporaryDirectory() as d, contextlib.chdir(d):
            self.assertEqual(rig.load_rig().ids, (0, 1, 2, 3, 4, 5))

    def test_half_of_camera_shortcut(self):
        self.assertEqual([rig.half_of_camera(c) for c in range(6)], ["near"] * 3 + ["far"] * 3)


if __name__ == "__main__":
    unittest.main()
