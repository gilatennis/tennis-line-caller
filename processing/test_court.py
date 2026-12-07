import unittest

import court


class TestCourt(unittest.TestCase):
    def test_is_in_boundaries(self):
        self.assertTrue(court.is_in(4.115, 0.0))
        self.assertFalse(court.is_in(4.12, 0.0))
        self.assertTrue(court.is_in(0.0, -11.885))
        self.assertFalse(court.is_in(0.0, 11.9))
        self.assertFalse(court.is_in(5.0, 3.0))

    def test_signed_distance(self):
        self.assertAlmostEqual(court.signed_distance(0, 0), -4.115)
        self.assertAlmostEqual(court.signed_distance(5.115, 0), 1.0)
        self.assertAlmostEqual(court.signed_distance(5.115, 12.885), 2 ** 0.5)
        self.assertAlmostEqual(court.signed_distance(4.115, 11.885), 0.0)

    def test_doubles_mode_widens_sidelines_only(self):
        self.assertTrue(court.is_in(5.485, 0.0, "doubles"))
        self.assertTrue(court.is_in(5.0, 3.0, "doubles"))
        self.assertFalse(court.is_in(5.49, 0.0, "doubles"))
        self.assertFalse(court.is_in(0.0, 11.9, "doubles"))
        self.assertTrue(court.is_in(4.115, 0.0, "singles"))
        self.assertFalse(court.is_in(5.0, 3.0, "singles"))

    def test_signed_distance_doubles(self):
        self.assertAlmostEqual(court.signed_distance(0, 0, "doubles"), -5.485)
        self.assertAlmostEqual(court.signed_distance(5.0, 0, "doubles"), -0.485)
        self.assertAlmostEqual(court.signed_distance(6.485, 0, "doubles"), 1.0)
        self.assertAlmostEqual(court.signed_distance(0, 0, "singles"), -4.115)

    def test_bad_mode_raises(self):
        with self.assertRaises(ValueError):
            court.is_in(0, 0, "mixed")
        with self.assertRaises(ValueError):
            court.signed_distance(0, 0, "Doubles")

    def test_key_points(self):
        self.assertEqual(court.KEY_POINTS["baseline_near/singles_left"], (4.115, 11.885))
        self.assertEqual(court.KEY_POINTS["centre_service/service_far"], (0.0, -6.4))
        self.assertNotIn("baseline_near/baseline_far", court.KEY_POINTS)

    def test_key_point_naming(self):
        for name in court.KEY_POINTS:
            a, b = name.split("/")
            self.assertLess(a, b)
        far = [n for n in court.KEY_POINTS if n.startswith("baseline_far/")]
        self.assertEqual(len(far), 4)

    def test_half_of_camera(self):
        self.assertEqual([court.half_of_camera(c) for c in range(6)], ["near"] * 3 + ["far"] * 3)


if __name__ == "__main__":
    unittest.main()
