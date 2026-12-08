import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "tools"))
import clean_rallies  # noqa: E402


class RallyThresholdsTest(unittest.TestCase):
    def test_full_rig_unchanged(self):
        for n in (3, 4, 5, 6):
            self.assertEqual(clean_rallies.rally_thresholds(n), (clean_rallies.MIN_CAMS, clean_rallies.MIN_RALLY_CAMS))

    def test_two_cameras_can_still_find_rallies(self):
        self.assertEqual(clean_rallies.rally_thresholds(2), (2, 2))

    def test_one_camera(self):
        self.assertEqual(clean_rallies.rally_thresholds(1), (1, 1))


if __name__ == "__main__":
    unittest.main()
