"""Auto Match in the guided marking and in Measure Target: what it isn't sure of is left to the user, without a dialog."""
import unittest
from unittest.mock import patch

import test_annotation_undo as annotation_fixture
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

main = annotation_fixture.main


class AutoMatchMarkingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        annotation_fixture.AnnotationUndoTests.setUpClass()

    tearDown = annotation_fixture.AnnotationUndoTests.tearDown
    click = annotation_fixture.AnnotationUndoTests.click
    count = annotation_fixture.AnnotationUndoTests.count
    undoKey = annotation_fixture.AnnotationUndoTests.undoKey

    def setUp(self):
        annotation_fixture.AnnotationUndoTests.setUp(self)
        #  wide enough for the notice and the prompt beside each other, also with the large fonts of the offscreen platform
        self.window.resize(4000, 900)
        self.window.show()
        self.window.computeMatchBox.setChecked(True)
        self.sure = True
        self.asked = []
        for change in (patch.object(main.automatch, 'findMatch', self.find),
                       patch.object(main.QMessageBox, 'warning', side_effect=AssertionError('Unexpected dialog'))):
            change.start()
            self.addCleanup(change.stop)

    def find(self, calData, image, otherImage, point, fromCam, known=None):
        self.asked.append((fromCam, None if known is None else list(known)))
        return annotation_fixture.matchBeside(calData, image, otherImage, point, fromCam) if self.sure else None

    def drag(self, view, x1, x2):
        """A line of Measure Target from (x1, 60) to (x2, 60)."""
        self.window.rubberBanding = True
        line = view.addDimensionLine(QPointF(x1, 60), QPointF(x2, 60))
        self.window.lineMarks[line] = [self.window.currentTarget, view, 'length']
        with patch.object(view, 'endDimensionLine', return_value=line):
            self.window.imageUnClick(view, QPointF(), Qt.LeftButton, Qt.NoModifier)

    def measureTarget(self):
        window = self.window
        window.measureBtn.setEnabled(True)
        window.measureBtn.setChecked(True)
        window.toggleMeasure()
        self.assertTrue(window.measureBtn.isChecked())

    def assertAsks(self, prompt):
        self.assertEqual(self.window.statusBar.currentMessage(), main.MATCH_UNSURE + prompt)
        self.assertTrue(self.window.computeMatchBox.isChecked())

    def rows(self, sql):
        return [[float(value) for value in row] for row in self.window.dataDB.dbQuery(sql)]

    def test_the_points_it_is_not_sure_of_are_clicked_by_hand(self):
        window = self.window
        self.sure = False
        self.click(shift=True)
        self.assertEqual((window.fishStep, len(window.pairPoints), self.count('targets')), (1, 1, 0))
        self.assertAsks(main.FISH_PROMPTS[1])
        self.click(right=True, x=52)
        self.assertEqual((window.fishStep, self.count('targets')), (2, 1))
        self.click(x=130)
        self.assertEqual((window.fishStep, self.count('lines')), (3, 0))
        self.assertAsks(main.FISH_PROMPTS[3])
        self.click(right=True, x=121)
        self.assertEqual((window.fishStep, self.count('lines')), (0, 1))
        self.assertEqual(self.rows('SELECT LX, RX FROM points'), [[60, 52]])
        self.assertEqual(self.rows('SELECT LX1, RX1, LX2, RX2 FROM lines'), [[60, 52, 130, 121]])
        for step in (3, 2, 1, 0):
            self.undoKey()
            self.assertEqual(window.fishStep, step)
        self.assertEqual((self.count('targets'), len(window.pointMarks), window.lineMarks), (0, 0, {}))

    def test_a_tail_can_be_found_after_a_head_clicked_by_hand(self):
        self.sure = False
        self.click(shift=True)
        self.click(right=True, x=52)
        self.sure = True
        self.click(x=130)
        self.assertEqual(self.rows('SELECT LX1, RX1, LX2, RX2 FROM lines'), [[60, 52, 130, 125]])
        #  the head, which the stand-in calibration puts at 1000 mm, says how far the tail is
        self.assertEqual(self.asked, [('L', None), ('L', [60, 60, 1000])])

    def test_a_match_over_the_threshold_is_left_to_the_user(self):
        window = self.window
        with patch.object(window.stereoComp, 'computeError', return_value=5.0, create=True):
            for threshold, step in (('4', 1), ('5', 2), ('', 2)):
                window.matchThresholdEdit.setText(threshold)
                self.click(shift=True)
                self.assertEqual(window.fishStep, step, threshold)
                self.undoKey()

    def test_nothing_is_marked_when_the_other_camera_is_not_on_screen(self):
        window = self.window
        window.monoRadio.setChecked(True)
        items = len(window.gvLeft.scene.items())
        self.sure = False
        self.click(shift=True)
        self.assertEqual((window.pairPoints, window.pointMarks, self.count('targets')), ([], {}, 0))
        self.assertEqual(len(window.gvLeft.scene.items()), items)
        self.assertIn('nothing was marked', window.statusBar.currentMessage())
        self.assertEqual(window.markUndoHistory, [])
        self.sure = True
        self.click(shift=True)
        self.assertEqual((self.count('targets'), window.currentTarget), (1, 1))
        #  no target is left chosen, neither the one before nor the one that was not made
        self.sure = False
        self.click(shift=True, x=200)
        self.assertEqual((self.count('targets'), window.currentTarget, list(window.activeMark.values())), (1, 0, [None, None]))
        window.stereoRadio.setChecked(True)
        window.measureBtn.setChecked(True)
        with patch.object(main.QMessageBox, 'warning') as warning:
            window.toggleMeasure()
        self.assertIn('select a target', warning.call_args.args[2])
        self.assertFalse(window.measureBtn.isChecked())

    def test_the_prompt_that_comes_back_after_a_notice_is_the_one_of_the_step(self):
        window = self.window
        self.sure = False
        with patch.object(main, 'NOTICE_TIME', 1), patch.object(window, 'statusMessageRoom', return_value=0):
            self.click(shift=True)
            self.click(right=True, x=52)
            self.click(x=130)
            self.assertAsks('')
            QTest.qWait(50)
        self.assertEqual(window.statusBar.currentMessage(), main.FISH_PROMPTS[3])

    def test_measure_target_waits_for_the_other_line(self):
        window = self.window
        for first, second, side in ((window.gvLeft, window.gvRight, 'RIGHT'), (window.gvRight, window.gvLeft, 'LEFT')):
            self.sure = True
            self.click(shift=True)
            self.click(x=130)
            self.sure = False
            self.measureTarget()
            self.drag(first, 70, 110)
            self.assertAsks('Drag the line in the ' + side + ' image too. Esc cancels.')
            self.assertTrue(window.measureBtn.isChecked())
            saved = self.rows('SELECT LX1 FROM lines ORDER BY rowid')
            self.assertEqual(saved[-1], [60], 'the old line stays until the new one is saved')
            self.drag(second, 72, 112)
            self.assertFalse(window.measureBtn.isChecked())
            x = 70 if first is window.gvLeft else 72
            self.assertEqual(self.rows('SELECT LX1, RX1 FROM lines ORDER BY rowid')[-1], [x, 142 - x])

    def test_measure_target_looks_at_the_distance_of_the_target(self):
        window = self.window
        self.click(shift=True)
        self.click(x=130)
        self.measureTarget()
        self.asked.clear()
        self.drag(window.gvRight, 70, 110)
        self.assertEqual(self.asked, [('R', [60, 60, 1000])] * 2)
        self.assertEqual(self.rows('SELECT LX1, LX2, RX1, RX2 FROM lines'), [[65, 105, 70, 110]])
        self.assertFalse(window.measureBtn.isChecked())


if __name__ == '__main__':
    unittest.main()
