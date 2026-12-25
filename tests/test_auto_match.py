"""Auto Match finds the same spot in the other image, also when the search strip is cut at the top of the image."""
import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'application'))
import pyStereoComp

HEIGHT, WIDTH, MARGIN = 600, 900, 100


class AutoMatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        noise = np.random.default_rng(4).integers(0, 256, (HEIGHT + 2 * MARGIN, WIDTH + 2 * MARGIN), np.uint8)
        cls.scene = cv2.normalize(cv2.GaussianBlur(noise, (0, 0), 2), None, 0, 255, cv2.NORM_MINMAX)

    def view(self, dx=0, dy=0):
        return self.scene[MARGIN + dy:MARGIN + dy + HEIGHT, MARGIN + dx:MARGIN + dx + WIDTH]

    def match(self, x, y, dx, dy):
        return pyStereoComp.pyStereoComp().computeMatch(self.view(), self.view(dx, dy), np.array([[x, y]]))

    def test_same_spot_is_found_at_every_height(self):
        heights = (80, 80.4, 95, 119.7, 159, 159.9, 160, 161.3, 300, 500)
        #  lower down the searched window is cut too, and is found as long as the whole of it is in the other image
        for dx, dy, heights in ((40, 0, heights + (560,)), (-60, -12, heights)):
            for y in heights:
                with self.subTest(y=y, dx=dx, dy=dy):
                    found, point, score = self.match(450.25, y, dx, dy)
                    self.assertTrue(found)
                    np.testing.assert_allclose(point, [[450.25 - dx, y - dy]], atol=1e-6)
                    self.assertGreater(score, 0.99)

    def test_a_colour_image_gives_the_same_point(self):
        colour = [cv2.cvtColor(image, cv2.COLOR_GRAY2BGR) for image in (self.view(), self.view(40, 0))]
        found, point, score = pyStereoComp.pyStereoComp().computeMatch(*colour, np.array([[450., 100.]]))
        np.testing.assert_allclose(point, [[410, 100]], atol=1e-6)

    def test_a_point_at_the_very_edge_is_still_refused(self):
        for x, y in ((450, 79.9), (79.9, 300)):
            found, point, message = self.match(x, y, 0, 0)
            self.assertFalse(found)
            self.assertIn('too close', message)


if __name__ == '__main__':
    unittest.main()
