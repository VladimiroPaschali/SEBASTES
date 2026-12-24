"""A frame that one camera does not have: nothing is matched or marked on the image of the previous frame."""
import unittest

import test_annotation_undo as annotation_fixture


class MissingImageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        annotation_fixture.AnnotationUndoTests.setUpClass()

    setUp = annotation_fixture.AnnotationUndoTests.setUp
    tearDown = annotation_fixture.AnnotationUndoTests.tearDown
    click = annotation_fixture.AnnotationUndoTests.click
    count = annotation_fixture.AnnotationUndoTests.count

    def test_auto_match_and_clicks_need_the_image(self):
        window = self.window
        window.gvRight.clearViewer()
        window.computeMatchBox.setChecked(True)
        self.click(shift=True)
        self.click(right=True)
        self.assertEqual(self.count('targets'), 0)
        self.assertEqual(window.pairPoints, [])
        self.assertIn('right camera', window.statusBar.currentMessage())
        # moving an adjustment does not bring the old frame back
        window.gvRight.image.setBrightness(10)
        window.gvRight.image.updateImage()
        self.assertIsNone(window.gvRight.image.enhancedData)
        # a mark in the image that exists needs no match
        self.click()
        self.assertEqual(self.count('targets'), 1)

    def test_an_unreadable_still_does_not_leave_the_previous_image(self):
        window = self.window
        window.videoMode = False
        window.RPath = 'no such folder/'
        window.leftImageDict = window.rightImageDict = {0: [None, 'no such file.jpg']}
        window.readImage(window.gvRight)
        self.assertIsNone(window.gvRight.image.enhancedData)
        self.assertEqual(len(self.errors), 1)
        self.errors.clear()


if __name__ == '__main__':
    unittest.main()
