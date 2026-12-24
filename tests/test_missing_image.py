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


if __name__ == '__main__':
    unittest.main()
