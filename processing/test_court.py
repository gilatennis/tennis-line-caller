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
        self.assertAlmostEqual(court.signed_distance_to_singles(0, 0), -4.115)
        self.assertAlmostEqual(court.signed_distance_to_singles(5.115, 0), 1.0)
        self.assertAlmostEqual(court.signed_distance_to_singles(5.115, 12.885), 2 ** 0.5)
        self.assertAlmostEqual(court.signed_distance_to_singles(4.115, 11.885), 0.0)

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
