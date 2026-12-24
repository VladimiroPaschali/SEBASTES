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


if __name__ == '__main__':
    unittest.main()
