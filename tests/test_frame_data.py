"""The comment, the metadata and the grid of a frame are written to that frame and to no other."""
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent

import test_annotation_undo as annotation_fixture


class FrameDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        annotation_fixture.AnnotationUndoTests.setUpClass()

    tearDown = annotation_fixture.AnnotationUndoTests.tearDown
    click = annotation_fixture.AnnotationUndoTests.click
    count = annotation_fixture.AnnotationUndoTests.count

    def setUp(self):
        annotation_fixture.AnnotationUndoTests.setUp(self)
        window = self.window
        window.recordBtn.setChecked(False)
        window.dtString = ''
        window.metadataCheckBox.setChecked(False)
        patch.object(window, 'readImage', return_value='test-image').start()

    def record(self):
        self.window.recordBtn.trigger()

    def press(self, key):
        event = QKeyEvent(QEvent.KeyPress, key, Qt.NoModifier)
        self.window._SEBASTES__keyPressEvent(self.window.gvLeft, event)

    def rows(self, sql):
        return list(self.window.dataDB.dbQuery(sql))

    def comments(self):
        return self.rows('SELECT frame_number,comment FROM frames ORDER BY frame_number')

    def test_turning_record_off_saves_the_comment_and_closes_its_window(self):
        window = self.window
        self.record()
        window.frameCommentDlg.setAttribute(Qt.WA_DontShowOnScreen)
        window.frameCommentBtn.setChecked(True)
        window.getFrameComment()
        window.frameCommentDlg.commentBox.setPlainText('Kelp')
        self.record()
        self.assertEqual(self.comments(), [['0', 'Kelp']])
        self.assertFalse(window.frameCommentDlg.isVisible())
        self.assertFalse(window.frameCommentBtn.isChecked())

    def test_drawing_the_frame_again_keeps_the_comment_being_typed(self):
        window = self.window
        self.record()
        self.click(shift=True)
        window.frameCommentDlg.commentBox.setPlainText('Kelp')
        self.press(Qt.Key_Escape)
        self.assertEqual(window.pairPoints, [])
        self.assertEqual(window.frameCommentDlg.commentBox.toPlainText(), 'Kelp')
        window.changeFrame(1)
        self.assertEqual(window.frameCommentDlg.commentBox.toPlainText(), '')
        window.changeFrame(0)
        self.assertEqual(window.frameCommentDlg.commentBox.toPlainText(), 'Kelp')


if __name__ == '__main__':
    unittest.main()
