"""Auto Match finds the same spot in the other image: along the epipolar curve, and only when it is sure (automatch), or
anywhere in a strip of the image (computeMatch of pyStereoComp, which needs no calibration)."""
import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'application'))
import automatch
import epipolar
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


def texture(seed, size):
    noise = np.random.default_rng(seed).integers(0, 256, (size, size), np.uint8)
    return cv2.normalize(cv2.GaussianBlur(noise, (0, 0), 2), None, 0, 255, cv2.NORM_MINMAX)


class EpipolarMatchTests(unittest.TestCase):
    """Two parallel cameras 300 mm apart in front of a textured wall at 4 m, which is 60 px further left in the right image;
    a fish at 2 m is 120 px further left."""

    K = np.array([[800., 0, WIDTH / 2], [0, 800, HEIGHT / 2], [0, 0, 1]])
    calData = dict(cameraMatrixL=K, cameraMatrixR=K, distCoeffsL=np.zeros(5), distCoeffsR=np.zeros(5),
                   R=np.eye(3), T=np.array([[-300.], [0], [0]]))
    setUpClass = classmethod(AutoMatchTests.setUpClass.__func__)
    view = AutoMatchTests.view

    def images(self):
        return self.view().copy(), self.view(60).copy()

    def put(self, image, x, y, patch):
        half = len(patch) // 2
        image[y - half:y - half + len(patch), x - half:x - half + len(patch)] = patch

    def space(self, x, y, z):
        """The point seen at (x, y) in the left image, z mm away."""
        return z * np.array([(x - WIDTH / 2) / 800, (y - HEIGHT / 2) / 800, 1])

    def find(self, left, right, point, fromCam='L', known=None):
        images = (left, right) if fromCam == 'L' else (right, left)
        return automatch.findMatch(self.calData, *images, point, fromCam, known)

    def test_the_point_is_found_from_either_image(self):
        left, right = self.images()
        fish = texture(1, 80)
        self.put(left, 500, 300, fish)
        self.put(right, 380, 300, fish)
        #  inside the fish and on its tip, where half of the square is the wall, which is elsewhere in the other image
        for x, y in ((500.25, 300.5), (462, 290)):
            for z in (None, 2000):
                known = None if z is None else self.space(530, 310, z)
                with self.subTest(x=x, y=y, z=z):
                    np.testing.assert_allclose(self.find(left, right, (x, y), known=known), (x - 120, y), atol=0.01)
                    np.testing.assert_allclose(self.find(left, right, (x - 120, y), 'R', known), (x, y), atol=0.01)
        #  the wall, up to the corners of the image
        for x, y in ((700, 100), (898, 1), (90, 590)):
            np.testing.assert_allclose(self.find(left, right, (x, y)), (x - 60, y), atol=0.01)

    def test_colour_images_give_the_same_point(self):
        left, right = [cv2.cvtColor(image, cv2.COLOR_GRAY2BGR) for image in self.images()]
        np.testing.assert_allclose(self.find(left, right, (700, 100)), (640, 100), atol=0.01)

    def test_a_better_copy_away_from_the_curve_is_not_looked_at(self):
        left, right = self.images()
        self.put(right, 300, 450, left[260:341, 460:541])
        self.put(right, 440, 300, cv2.addWeighted(left[260:341, 460:541], 0.6, texture(2, 81), 0.4, 0))
        np.testing.assert_allclose(self.find(left, right, (500, 300)), (440, 300), atol=0.01)

    def test_a_better_copy_near_a_slanting_curve_is_not_taken(self):
        #  the right camera is also 150 mm lower: the wall is 60 px further left and 30 px higher
        cal = dict(self.calData, T=np.array([[-300.], [-150], [0]]))
        left, right = self.view(), self.view(60, 30).copy()
        self.put(right, 440, 270, cv2.addWeighted(left[285:316, 485:516], 0.6, texture(2, 31), 0.4, 0))
        self.put(right, 440, 210, left[270:331, 470:531])
        np.testing.assert_allclose(automatch.findMatch(cal, left, right, (500, 300), 'L'), (440, 270), atol=0.01)

    def test_two_alike_places_are_not_sure_unless_the_distance_of_the_fish_tells_them_apart(self):
        left, right = self.images()
        fish = texture(3, 80)
        self.put(left, 500, 300, fish)
        self.put(right, 380, 300, fish)
        self.put(right, 200, 300, fish)
        self.assertIsNone(self.find(left, right, (500, 300)))
        np.testing.assert_allclose(self.find(left, right, (500, 300), known=self.space(560, 300, 2000)), (380, 300), atol=0.01)
        np.testing.assert_allclose(self.find(left, right, (500, 300), known=self.space(530, 300, 800)), (200, 300), atol=0.01)

    def test_a_match_that_leads_back_to_another_point_is_not_taken(self):
        left, right = self.images()
        fish = texture(5, 80)
        #  two alike fish of which the right camera sees only the second one
        self.put(left, 300, 300, cv2.addWeighted(fish, 0.8, texture(6, 80), 0.2, 0))
        self.put(left, 700, 300, fish)
        self.put(right, 580, 300, fish)
        self.assertIsNone(self.find(left, right, (300, 300)))
        np.testing.assert_allclose(self.find(left, right, (700, 300)), (580, 300), atol=0.01)

    def test_nothing_is_found_where_there_is_nothing_to_compare(self):
        left, right = self.images()
        plain = np.full((HEIGHT, WIDTH), 90, np.uint8)
        with np.errstate(all='raise'):
            self.assertIsNone(self.find(plain, plain, (500, 300)))
            self.assertIsNone(self.find(plain, right, (500, 300)))
            self.assertIsNone(self.find(left, plain, (500, 300)))
            #  images smaller than the square, and a fish at the border of the other image, out of it and far out of it
            self.assertIsNone(self.find(left[:40, :40], right[:40, :40], (20, 20)))
            for z in (4000, 2000, 800):
                self.assertIsNone(self.find(left, right, (60, 300), known=self.space(61, 300, z)))

    def test_a_distance_behind_the_camera_is_not_used(self):
        left, right = self.images()
        np.testing.assert_allclose(self.find(left, right, (500, 300), known=[0, 0, -2000]), (440, 300), atol=0.01)

    def test_cameras_turned_towards_each_other(self):
        R = cv2.Rodrigues(np.array([0, np.radians(12), 0]))[0]
        T = -R @ np.array([[600.], [0], [0]])
        cal = dict(self.calData, R=R, T=T)
        left = self.view()
        #  the wall at 2 m as the right camera sees it
        plane = self.K @ (R + T @ np.array([[0, 0, 1 / 2000]])) @ np.linalg.inv(self.K)
        right = cv2.warpPerspective(left, plane, (WIDTH, HEIGHT))
        for x, y in ((500, 200), (620, 420)):
            expected = plane @ (x, y, 1)
            expected = expected[:2] / expected[2]
            np.testing.assert_allclose(automatch.findMatch(cal, left, right, (x, y), 'L'), expected, atol=1.5)
            np.testing.assert_allclose(automatch.findMatch(cal, right, left, expected, 'R'), (x, y), atol=1.5)

    def test_the_depths_of_a_fish_come_from_how_long_it_looks(self):
        #  500 mm to the side at 2 m, seen along the axis of the left camera: it can be turned by 60 degrees
        depths = automatch.fishDepths(self.calData, np.array([500., 0, 2000]), (WIDTH / 2, HEIGHT / 2), 'L')
        np.testing.assert_allclose(depths, (2000 - 500 * 3 ** 0.5, 2000 + 500 * 3 ** 0.5))
        #  200 mm to the side of the right camera, which is 300 mm to the right
        depths = automatch.fishDepths(self.calData, np.array([500., 0, 2000]), (WIDTH / 2, HEIGHT / 2), 'R')
        np.testing.assert_allclose(depths, (2000 - 200 * 3 ** 0.5, 2000 + 200 * 3 ** 0.5))
        curve = epipolar.epipolarCurve(self.calData, (450, 300), 'L', (WIDTH, HEIGHT), depths=(1000, 3000))
        np.testing.assert_allclose(curve[[0, -1]], [[450 - 240, 300], [450 - 80, 300]])


if __name__ == '__main__':
    unittest.main()
