"""Apply and cancel image adjustments through the real stereo dialogs."""
import unittest

import numpy as np
import test_annotation_undo as fixture


class ImageAdjustmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.AnnotationUndoTests.setUpClass()

    setUp = fixture.AnnotationUndoTests.setUp
    tearDown = fixture.AnnotationUndoTests.tearDown

    def test_a_frame_is_shown_with_its_own_pixels_and_not_changed(self):
        view = self.window.gvLeft
        frame = np.random.default_rng(1).integers(0, 256, (31, 47, 3), dtype=np.uint8)
        original = frame.copy()
        view.setImageFromCvImage(frame)
        shown = view.imgPixmap.toImage()
        self.assertEqual((shown.width(), shown.height()), (47, 31))
        for row, column in ((0, 0), (0, 46), (30, 0), (30, 46), (17, 23)):
            color = shown.pixelColor(column, row)
            self.assertEqual([color.blue(), color.green(), color.red()], list(original[row, column]))
        # the corrections work on a copy: the frame is kept to be shown again
        view.image.enableBrightnessContrast = True
        view.image.brightness = 30.0
        view.setImageFromCvImage(frame)
        self.assertNotEqual(view.imgPixmap.toImage().pixelColor(23, 17), shown.pixelColor(23, 17))
        np.testing.assert_array_equal(frame, original)

    def test_both_cameras_share_applied_settings_but_not_previews(self):
        window = self.window
        left, right = window.gvLeft, window.gvRight
        leftDialog, rightDialog = left.adjustmentDialog, right.adjustmentDialog
        for dialog in (leftDialog, rightDialog):
            self.addCleanup(dialog.close)

        originalRight = right.image.getParameters()
        originalPixel = right.imgPixmap.toImage().pixelColor(0, 0)
        window.adjLeftBtn.click()
        self.assertTrue(leftDialog.pbApplyBoth.isVisible())
        leftDialog.gbBrightnessContrast.setChecked(True)
        leftDialog.bcManual.click()
        leftDialog.brightnessSlider.setValue(22)
        leftDialog.contrastSlider.setValue(15)
        self.assertEqual(right.image.getParameters(), originalRight)
        leftDialog.pbApplyBoth.click()
        self.assertFalse(leftDialog.isVisible())
        self.assertEqual(left.image.getParameters(), right.image.getParameters())
        self.assertEqual(right.image.getParameters()['Brightness'], 22)
        self.assertEqual(right.imgPixmap.toImage().pixelColor(0, 0), left.imgPixmap.toImage().pixelColor(0, 0))
        self.assertNotEqual(right.imgPixmap.toImage().pixelColor(0, 0), originalPixel)

        window.adjRightBtn.click()
        self.assertEqual(rightDialog.brightnessSlider.value(), 22)
        rightDialog.brightnessSlider.setValue(-20)
        rightDialog.pbCancel.click()
        self.assertEqual(right.image.getParameters(), left.image.getParameters())

        window.adjRightBtn.click()
        rightDialog.brightnessSlider.setValue(32)
        rightDialog.pbApply.click()
        self.assertEqual(left.image.getParameters()['Brightness'], 22)
        self.assertEqual(right.image.getParameters()['Brightness'], 32)

        window.adjRightBtn.click()
        rightDialog.pbApplyBoth.click()
        self.assertEqual(left.image.getParameters(), right.image.getParameters())
        self.assertEqual(left.image.getParameters()['Brightness'], 32)
