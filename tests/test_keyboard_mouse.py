"""Keys pressed on the widget that has the focus, and the small controls of the main window."""
import unittest
from unittest.mock import patch

import test_annotation_undo as annotation_fixture
from measurementsdock import NAME
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox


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

    def test_a_name_edited_in_the_table_leaves_it_the_keys(self):
        self.measuredFish()
        dock = self.window.measurementsDock
        dock.show()
        for leaveWith in ('Enter', 'a click on the image'):
            dock.table.setFocus()
            dock.table.editItem(dock.table.item(0, NAME))
            editor = QApplication.focusWidget()
            editor.setText(leaveWith)
            if leaveWith == 'Enter':
                QTest.keyClick(editor, Qt.Key_Return)
            else:
                self.window.gvLeft.setFocus()
            QApplication.processEvents()
            self.assertEqual(dock.table.item(0, NAME).text(), leaveWith)
            self.assertIs(QApplication.focusWidget(), dock.table if leaveWith == 'Enter' else self.window.gvLeft)

    def test_a_name_being_typed_is_saved_when_the_deployment_closes(self):
        self.measuredFish()
        dock = self.window.measurementsDock
        dock.show()
        dock.table.setFocus()
        dock.table.editItem(dock.table.item(0, NAME))
        QApplication.focusWidget().setText('typed')
        #  closeDeployment does this while the database is still open
        dock.setDeployment(None, None)
        self.assertEqual(list(self.window.dataDB.dbQuery('SELECT name FROM lines')), [['typed']])

    def test_a_and_z_work_from_the_table_while_recording(self):
        window = self.window
        dock = window.measurementsDock
        window.toggleRecord()
        window.metadataCheckBox.setChecked(False)
        window.computeMatchBox.setEnabled(True)
        self.measuredFish()
        self.measuredFish()
        dock.show()
        dock.table.setFocus()
        dock.table.setCurrentCell(0, NAME)
        QTest.keyClick(dock.table, Qt.Key_Z)
        self.assertEqual(self.count('lines'), 1)
        QTest.keyClick(dock.table, Qt.Key_A)
        self.assertFalse(window.computeMatchBox.isChecked())
        QTest.keyClick(dock.table, Qt.Key_A, Qt.ControlModifier)
        self.assertEqual(len(dock.table.selectionModel().selectedRows()), dock.table.rowCount())
        self.assertFalse(window.computeMatchBox.isChecked())
        # in the middle of a name that is being typed they are letters of it
        QTest.keyClicks(dock.table, 'sa')
        self.assertFalse(window.computeMatchBox.isChecked())

    def test_a_press_on_a_control_ends_the_typing_in_a_field(self):
        window = self.window
        window.toggleRecord()
        window.metadataCheckBox.setChecked(False)
        window.spcSelDlg = type('NoChoice', (), {'exec': lambda self: 0})()
        window.showViews()
        window.metadataDockWidget.show()
        field = window.metadataLineEdits[0]
        controls = (window.spcButtons[0], window.radioBtnTags1[0], window.metadataCheckBoxes[0],
                    window.measurementBox, window.nextFrameBtn, window.mainToolBar.widgetForAction(window.labelCheck))
        for floating in (False, True):
            window.metadataDockWidget.setFloating(floating)
            for control in controls:
                field.window().activateWindow()
                field.setFocus()
                QApplication.processEvents()
                self.assertIs(QApplication.focusWidget(), field)
                with patch.object(window, 'readImage', return_value='test-image'):
                    QTest.mouseClick(control, Qt.LeftButton)
                if QApplication.activePopupWidget():
                    QApplication.activePopupWidget().close()
                    window.activateWindow()  # off screen nothing does it when the list closes
                QApplication.processEvents()
                self.assertIs(QApplication.focusWidget(), window.gvLeft, (control.objectName(), floating))

    def test_the_keys_come_back_to_the_images(self):
        window = self.window
        window.toggleRecord()
        window.dtString = ''
        window.metadataCheckBox.setChecked(False)
        window.metadataDockWidget.show()
        for field in (window.frameBox, window.sampleRateEdit, window.rateOffsetEdit, window.playSpeedBox,
                      window.metadataLineEdits[0]):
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

    def test_a_disabled_control_and_escape_behave(self):
        window = self.window
        window.computeMatchBox.setEnabled(False)
        QTest.keyClick(window.gvLeft, Qt.Key_A)
        self.assertFalse(window.computeMatchBox.isChecked())
        window.closeupCheck.setEnabled(True)
        window.closeupCheck.trigger()
        QTest.keyClick(window.closeup, Qt.Key_Escape)
        self.assertFalse(window.closeupCheck.isChecked())

    def test_the_wheel_zooms_with_the_control_key_of_the_event(self):
        view = self.window.gvLeft
        QTest.keyPress(view, Qt.Key_Control)
        wheeled = []
        view.mouseWheel.connect(lambda *args: wheeled.append(args))

        def wheel(modifiers):
            point = QPointF(view.viewport().rect().center())
            QApplication.sendEvent(view.viewport(), QWheelEvent(point, point, QPoint(), QPoint(0, 120),
                    Qt.NoButton, modifiers, Qt.ScrollPhase.NoScrollPhase, False))

        # Ctrl released where the view could not see it
        wheel(Qt.NoModifier)
        self.assertEqual((view.zoomLevel, len(wheeled)), (0, 1))
        QTest.keyRelease(view, Qt.Key_Control)
        wheel(Qt.ControlModifier)
        self.assertEqual(len(wheeled), 1)

    def test_choosing_mono_twice_keeps_one_image(self):
        window = self.window
        window.defaultMonoCamera = None
        with patch('dialogs.camviewseldlg.CamViewSelDlg') as dialog:
            dialog.return_value.exec.return_value = True
            for left in (True, False):
                dialog.return_value.leftRadio.isChecked.return_value = left
                window.monoRadio.trigger()
                self.assertEqual((window.frameLeft.isHidden(), window.frameRight.isHidden()), (not left, left))

    def test_the_prompt_comes_back_and_play_says_it_is_at_the_end(self):
        window = self.window
        window.toggleRecord()
        window.updateFishGuide()
        prompt = window.statusBar.currentMessage()
        window.statusBar.showMessage('Something else')
        window.statusBar.clearMessage()
        self.assertEqual(window.statusBar.currentMessage(), prompt)
        self.assertEqual(window.cameraWindow.statusBar().currentMessage(), prompt)
        window.recordBtn.setChecked(False)
        with patch.object(window, 'readImage', return_value='test-image'):
            window.imageSlider.setValue(1)
            window.moveSlider()
        self.assertEqual(window.statusBar.currentMessage(), 'Last frame.')

    def test_record_off_closes_the_data_window_and_unchecks_its_button(self):
        window = self.window
        window.toggleRecord()
        window.datadlg = QDialog(window)
        window.datadlg.refreshView = lambda: None
        window.showDataCheck.setEnabled(True)
        window.showDataCheck.setChecked(True)
        self.assertFalse(window.datadlg.isHidden())
        window.recordBtn.setChecked(False)
        window.toggleRecord()
        self.assertTrue(window.datadlg.isHidden())
        self.assertFalse(window.showDataCheck.isChecked())
        window.datadlg = None

    def test_keys_work_after_enter_and_the_timeline_with_the_cameras_detached(self):
        window = self.window
        window.showViews()
        window.minFr, window.maxFr, window.leftImageDict = 0, 1, {}
        for detached in (False, True):
            if detached:
                window.cameraPanelAction.setEnabled(True)
                window.cameraPanelAction.trigger()
            window.activateWindow()
            QApplication.processEvents()
            window.frameBox.setFocus()
            window.frameBox.setText('0')
            with patch.object(QMessageBox, 'warning'):
                QTest.keyClick(window.frameBox, Qt.Key_Return)
            self.assertIsNot(QApplication.focusWidget(), window.frameBox, detached)
        # still detached: Enter in a floating panel
        window.metadataDockWidget.show()
        window.metadataDockWidget.setFloating(True)
        window.metadataDockWidget.activateWindow()
        window.metadataLineEdits[0].setFocus()
        QApplication.processEvents()
        QTest.keyClick(window.metadataLineEdits[0], Qt.Key_Return)
        QApplication.processEvents()
        self.assertIs(QApplication.focusWidget(), window)
        window.cameraWindow.close()
        window.activateWindow()
        window.toggleRecord()
        window.recordBtn.setChecked(False)
        window.toggleRecord()
        window.recordBtn.setEnabled(True)
        window.spcButtons[0].setChecked(False)
        window.showSpeciesButtons(1)
        window.frameBox.setEnabled(True)
        window.frameBox.setFocus()
        QTest.mouseClick(window.imageSlider, Qt.LeftButton)
        with patch.object(window, 'readImage', return_value='test-image'):
            for key in (Qt.Key_R, Qt.Key_1, Qt.Key_R):
                QTest.keyClick(QApplication.focusWidget() or window, key)
                if key == Qt.Key_1:
                    self.assertTrue(window.recordBtn.isChecked())
                    self.assertTrue(window.spcButtons[0].isChecked())
        self.assertFalse(window.recordBtn.isChecked())


if __name__ == '__main__':
    unittest.main()
