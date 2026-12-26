'''
automatch finds the point clicked in one image in the image of the other camera, and says when it isn't sure.
The match lies on the epipolar curve of the click (epipolar.py), so the square around the click is compared only with
those along the curve and a little beside it, as clicks and calibrations are not perfect. Every place along the curve
has a small reprojection error, which therefore says nothing about the match: a match is sure when no other place is
nearly as similar and the search from it back to the first image ends where the click was.
'''

import numpy as np
import cv2

import epipolar

#  half the side (px) of the square compared: a larger one holds, around the tip of a fish, mostly background
HALF = 24

#  how far (px) from the curve the match can be
BESIDE = 8

#  how much more similar than any other place (normalised correlation, 1 = the same image) the match must be, and from
#  how far away (px) it is another place
LEAD = 0.02
APART = 20

#  how far (px) from the click the way back can end
WAY_BACK = 25

#  the points of a fish are at about the same distance: turned away from the camera it looks at most this many times shorter
SHORTER = 2.0


def gray(image):
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim > 2 else image


def mostSimilar(image, otherImage, pixel, curve):
    '''
    The pixel of otherImage, along the (N, 2) curve, with the square most similar to the one around pixel in image, and
    how much more similar it is than any other place. None when there is no place to compare.
    '''
    if len(curve) < 2:
        return None
    left, top = np.maximum(np.floor(curve.min(axis=0)).astype(int) - BESIDE - HALF, 0)
    right, bottom = np.minimum(np.ceil(curve.max(axis=0)).astype(int) + BESIDE + HALF + 1, otherImage.shape[::-1])
    if min(right - left, bottom - top) < 2 * HALF + 1:
        return None
    x, y = pixel
    similarity = cv2.matchTemplate(otherImage[top:bottom, left:right], image[y - HALF:y + HALF + 1, x - HALF:x + HALF + 1],
                                   cv2.TM_CCOEFF_NORMED)
    first = np.array([left + HALF, top + HALF])
    along = np.zeros(similarity.shape, np.uint8)
    cv2.polylines(along, [np.rint(curve - first).astype(np.int32)], False, 255, 2 * BESIDE + 1)
    similarity[along == 0] = -1
    _, best, _, place = cv2.minMaxLoc(similarity)
    cv2.circle(similarity, place, APART, -1, cv2.FILLED)
    return first + place, best - float(similarity.max())


def fishDepths(calData, known, point, fromCam):
    '''
    The nearest and the farthest depth, from the fromCam camera, of the pixel point of a fish that has another point at
    known, in space. None when known is behind the camera.
    '''
    p = epipolar.calParams(calData)
    K, dist = p['KL'], p['dL']
    if fromCam == 'R':
        K, dist, known = p['KR'], p['dR'], p['R'] @ known + p['T']
    if not known[2] > 0:
        return None
    ray = np.append(cv2.undistortPoints(np.array([[point]], dtype=np.float64), K, dist).ravel(), 1.0)
    #  as far from known as the fish looks long, and then as much deeper as it can be turned
    looks = np.linalg.norm(np.cross(known, ray)) / np.linalg.norm(ray)
    deeper = np.sqrt(SHORTER ** 2 - 1) * looks
    return max(known[2] - deeper, 0.1 * known[2]), known[2] + deeper


def findMatch(calData, image, otherImage, point, fromCam, known=None):
    '''
    The (x, y) of otherImage that matches the pixel point of image, taken by the fromCam camera ('L' or 'R'), or None when
    it isn't sure. known is another point of the same fish, in the coordinates of the left camera: the match is then
    looked for only at about its distance.
    '''
    image, otherImage = gray(image), gray(otherImage)
    #  at the border of the image, the nearest pixel with a whole square around it
    pixel = np.clip(np.rint(point).astype(int), HALF, np.array(image.shape[::-1]) - HALF - 1)

    def search(image, otherImage, pixel, fromCam):
        depths = None if known is None else fishDepths(calData, known, pixel, fromCam)
        curve = epipolar.epipolarCurve(calData, pixel, fromCam, otherImage.shape[::-1], depths=depths)
        return mostSimilar(image, otherImage, pixel, curve)

    found = search(image, otherImage, pixel, fromCam)
    if found is None or found[1] < LEAD:
        return None
    match = found[0]
    back = search(otherImage, image, match, 'R' if fromCam == 'L' else 'L')
    if back is None or np.hypot(*(back[0] - pixel)) > WAY_BACK:
        return None
    x, y = match + point - pixel
    return float(x), float(y)
