"""Keys pressed on the widget that has the focus, and the small controls of the main window."""
import unittest
from unittest.mock import patch

import test_annotation_undo as annotation_fixture
from measurementsdock import NAME
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox


class KeyboardMouseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        annotation_fixture.AnnotationUndoTests.setUpClass()

    tearDown = annotation_fixture.AnnotationUndoTests.tearDown
    click = annotation_fixture.AnnotationUndoTests.click
    count = annotation_fixture.AnnotationUndoTests.count

    def setUp(self):
        annotation_fixture.AnnotationUndoTests.setUp(self)
        self.window.show()
        self.window.activateWindow()
        QApplication.processEvents()

    def press(self, key):
        QTest.keyClick(QApplication.focusWidget() or self.window, key)

    def measuredFish(self):
        self.window.computeMatchBox.setChecked(True)
        self.click(shift=True)
        self.click(x=130)
        self.window.measurementsDock.refresh()

    def test_delete_in_the_table_deletes_its_rows_and_not_the_selected_fish(self):
        dock = self.window.measurementsDock
        self.measuredFish()
        for floating in (False, True):
            # the fish marked last stays selected in the images while a row of another one is highlighted
            self.measuredFish()
            selected = self.window.currentTarget
            dock.setFloating(floating)
            dock.show()
            dock.activateWindow()
            dock.table.setFocus()
            QApplication.processEvents()
            row, = [row for row in range(dock.table.rowCount()) if dock.observationAt(row)[1] != selected]
            dock.table.selectRow(row)
            with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes) as confirm:
                QTest.keyClick(dock.table, Qt.Key_Delete)
            confirm.assert_called_once()
            self.assertEqual(list(self.window.dataDB.dbQuery('SELECT target_number FROM lines')), [[str(selected)]])
            self.assertEqual(self.count('targets'), 1)

    def test_the_keys_come_back_to_the_images(self):
        window = self.window
        window.toggleRecord()
        window.dtString = ''
        window.metadataCheckBox.setChecked(False)
        for field in (window.frameBox, window.sampleRateEdit, window.rateOffsetEdit, window.playSpeedBox):
            field.setFocus()
            QTest.keyClick(field, Qt.Key_Return)
            self.assertIs(QApplication.focusWidget(), window.gvLeft, field.objectName())
        window.showViews()
        QApplication.processEvents()
        window.frameBox.setFocus()
        QTest.mouseClick(window.imageSlider, Qt.LeftButton)
        self.assertIs(QApplication.focusWidget(), window.gvLeft)
        window.changeFrame(0)
        for widget in (window.spcButtons[0], window.measurementBox, window.imageSlider):
            self.assertEqual(widget.focusPolicy(), Qt.FocusPolicy.NoFocus, widget.objectName())
        self.measuredFish()
        dock = window.measurementsDock
        dock.table.setFocus()
        dock.table.selectRow(0)
        with patch.object(window, 'readImage', return_value='test-image'):
            QTest.keyClick(dock.table, Qt.Key_Right)
            self.assertEqual(window.frameText(), '1')
            QTest.keyClick(dock.table, Qt.Key_Left)
            self.assertEqual(window.frameText(), '0')
            dock.table.editItem(dock.table.item(0, NAME))
            QTest.keyClick(QApplication.focusWidget(), Qt.Key_Right)
            self.assertEqual(window.frameText(), '0')


if __name__ == '__main__':
    unittest.main()
