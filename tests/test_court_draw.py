import unittest

import numpy as np

from linecaller.core import court_draw
from tests.test_helpers_calibration import synthetic_cal


class CourtDrawTest(unittest.TestCase):
    def test_draw_court_overlay_draws_lines(self):
        img = np.zeros((720, 1280, 3), np.uint8)
        out = court_draw.draw_court_overlay(img, synthetic_cal())
        self.assertGreater((out[..., 1] > 0).sum(), 1000)
        self.assertEqual(img.sum(), 0)

    def test_input_image_untouched(self):
        img = np.zeros((720, 1280, 3), np.uint8)
        court_draw.draw_court_overlay(img, synthetic_cal())
        self.assertEqual(int(img.sum()), 0)


if __name__ == "__main__":
    unittest.main()
