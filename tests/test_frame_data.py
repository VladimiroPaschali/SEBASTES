"""The comment, the metadata and the grid of a frame are written to that frame and to no other."""
import unittest
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent

import test_annotation_undo as annotation_fixture
from dbConnection import execute


FIELDS = [('ExclusiveRadioBox1', 'Bottom', 'Sand'), ('ExclusiveRadioBox1', 'Bottom', 'Rock'),
          ('ExclusiveRadioBox2', 'Slope', 'Steep'), ('CheckBox', 'Biota', 'Kelp'), ('CheckBox', 'Biota', 'Reef'),
          ('LineEdit', 'Numbers', 'Depth'), ('LineEdit', 'Numbers', 'Note')]


class FrameDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        annotation_fixture.AnnotationUndoTests.setUpClass()

    tearDown = annotation_fixture.AnnotationUndoTests.tearDown
    click = annotation_fixture.AnnotationUndoTests.click
    count = annotation_fixture.AnnotationUndoTests.count
    undoKey = annotation_fixture.AnnotationUndoTests.undoKey

    def setUp(self):
        annotation_fixture.AnnotationUndoTests.setUp(self)
        window = self.window
        window.recordBtn.setChecked(False)
        window.dtString = ''
        window.metadataCheckBox.setChecked(False)
        patch.object(window, 'readImage', return_value='test-image').start()

    def record(self):
        self.window.recordBtn.trigger()

    def loadMetadata(self, group, fields):
        window = self.window
        for order, (element, kind, tag) in enumerate(fields):
            window.appDB.dbExec("INSERT INTO FRAME_METADATA_SETUP VALUES('%s','%s','%s','','%s',%d)" % (group, tag, kind, element, order))
        window.appDB.dbExec("INSERT INTO PROFILE_SETTINGS (PROFILE, SETTING, VALUE) VALUES('%s','CollectMetadata','Yes')" % group)
        window.activeProfile = window.metadataGroup = group
        window.speciesCollection = 'none'
        self.assertTrue(window.loadProfile())

    def fill(self):
        window = self.window
        window.radioButton1_2.click()
        window.radioButton2_1.click()
        window.checkBox1_2.setChecked(True)
        window.lineEdit1_1.setText('12')
        window.lineEdit1_2.setText('cold')

    def metadata(self, frame):
        return sorted(self.rows("SELECT metadata_tag,metadata_value FROM FRAME_METADATA WHERE frame_number=%d" % frame))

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
        # Esc in the comment window
        window.frameCommentDlg.reject()
        self.assertFalse(window.frameCommentBtn.isChecked())
        window.frameCommentBtn.setChecked(True)
        window.getFrameComment()
        window.frameCommentDlg.commentBox.setPlainText('Kelp')
        self.record()
        self.assertEqual(self.comments(), [['0', 'Kelp']])
        self.assertFalse(window.frameCommentDlg.isVisible())
        self.assertFalse(window.frameCommentBtn.isChecked())

    def test_drawing_the_frame_again_keeps_the_comment_and_metadata_being_typed(self):
        window = self.window
        self.loadMetadata('Seabed', FIELDS)
        self.record()
        self.fill()
        window.changeFrame(1)
        window.changeFrame(0)
        window.radioButton1_1.click()
        window.lineEdit1_1.setText('30')
        self.click(shift=True)
        window.frameCommentDlg.commentBox.setPlainText('Kelp')
        self.press(Qt.Key_Escape)
        self.assertEqual(window.pairPoints, [])
        self.assertEqual(window.frameCommentDlg.commentBox.toPlainText(), 'Kelp')
        self.assertEqual([window.radioButton1_1.isChecked(), window.lineEdit1_1.text()], [True, '30'])
        window.changeFrame(1)
        self.assertEqual(window.frameCommentDlg.commentBox.toPlainText(), '')
        window.changeFrame(0)
        self.assertEqual(window.frameCommentDlg.commentBox.toPlainText(), 'Kelp')

    def test_create_training_set_only_changes_what_is_drawn(self):
        window = self.window
        self.loadMetadata('Seabed', FIELDS)
        window.annotator = 'Anna'
        self.record()
        self.fill()
        window.frameCommentDlg.commentBox.setPlainText('Kelp')
        window.changeFrame(1)
        saved = self.metadata(0)
        window.annotator = 'Test'
        window.trainBtn.trigger()
        window.changeFrame(0)
        window.changeFrame(1)
        self.assertEqual(self.metadata(0), saved)
        self.assertEqual(self.rows('SELECT comment,annotator FROM frames WHERE frame_number=0'), [['Kelp', 'Anna|Test']])
        window.changeFrame(0)
        window.frameCommentDlg.commentBox.setPlainText('typed')
        self.press(Qt.Key_Escape)
        window.trainBtn.trigger()
        self.assertEqual(window.frameCommentDlg.commentBox.toPlainText(), 'typed')

    def test_values_typed_with_the_dock_closed_are_saved_and_stepping_keeps_them(self):
        window = self.window
        self.loadMetadata('Seabed', FIELDS)
        self.record()
        window.metadataDockWidget.close()
        self.fill()
        window.changeFrame(1)
        self.assertEqual(window.lineEdit1_1.text(), '')
        self.assertFalse(window.checkBox1_2.isChecked())
        saved = self.metadata(0)
        self.assertEqual(saved, [['Depth', '12'], ['Kelp', 'Unchecked'], ['Note', 'cold'], ['Reef', 'Checked'],
                                 ['Rock', 'Checked'], ['Steep', 'Checked']])
        window.changeFrame(0)
        window.changeFrame(1)
        self.assertEqual(self.metadata(0), saved)

    def test_what_has_no_field_in_the_panel_stays_when_its_frame_is_recorded(self):
        window = self.window
        self.loadMetadata('Seabed', FIELDS)
        for kind, tag in (('Check Box', 'Trawlable'), ('Biota', 'Kelp')):
            execute(window.dataDB.db, "INSERT INTO FRAME_METADATA VALUES(?,?,0,'Seabed',?,?,'Checked','Anna')",
                    (window.activeProject, window.deployment, tag, kind))
        self.record()
        self.assertTrue(window.checkBox1_1.isChecked())
        window.checkBox1_1.setChecked(False)
        window.changeFrame(1)
        self.assertEqual(self.metadata(0), [['Depth', ''], ['Kelp', 'Unchecked'], ['Note', ''], ['Reef', 'Unchecked'],
                                            ['Trawlable', 'Checked']])

    def test_retained_selection_fills_only_frames_without_metadata(self):
        window = self.window
        self.loadMetadata('Seabed', FIELDS)
        self.record()
        window.changeFrame(1)
        window.changeFrame(0)
        # frame 1 was saved with no bottom type
        window.metadataStickyBox.setChecked(True)
        window.radioButton1_2.click()
        window.changeFrame(1)
        self.assertFalse(window.radioButton1_2.isChecked())
        window.changeFrame(0)
        self.assertNotIn(['Rock', 'Checked'], self.metadata(1))
        # unticking keeps what is stored for the frame on screen
        window.metadataStickyBox.setChecked(False)
        window.changeFrame(1)
        self.assertIn(['Rock', 'Checked'], self.metadata(0))

    def test_values_do_not_move_to_the_next_frame_when_metadata_are_not_collected(self):
        window = self.window
        self.loadMetadata('Seabed', FIELDS)
        self.record()
        self.fill()
        window.metadataCheckBox.setChecked(False)
        window.changeFrame(1)
        window.metadataCheckBox.setChecked(True)
        window.changeFrame(0)
        self.assertEqual(self.metadata(1), [['Depth', ''], ['Kelp', 'Unchecked'], ['Note', ''], ['Reef', 'Unchecked']])

    def test_each_profile_shows_its_own_fields(self):
        self.loadMetadata('Small', [('CheckBox', 'Biota', 'Kelp'), ('LineEdit', 'Numbers', 'Depth')])
        self.loadMetadata('Seabed', FIELDS + [('ExclusiveRadioBox3', 'Trawl', 'Yes')])
        window = self.window
        self.record()
        window.checkBox1_2.setChecked(True)
        window.lineEdit1_2.setText('cold')
        window.radioButton3_1.click()
        self.record()
        saved = self.metadata(0)
        self.assertIn(['Reef', 'Checked'], saved)
        self.assertIn(['Note', 'cold'], saved)
        self.assertIn(['Yes', 'Checked'], saved)

    def test_the_next_deployment_starts_without_the_values_typed_in_this_one(self):
        self.loadMetadata('Seabed', FIELDS)
        self.loadMetadata('Other', FIELDS[:2])
        window = self.window
        window.activeProfile = window.metadataGroup = 'Seabed'
        self.assertTrue(window.loadProfile())
        window.metadataStickyBox.setChecked(True)
        self.record()
        self.fill()
        first = window.dataDB
        with patch.object(window, 'writeDatatoCSV'), patch.object(window, 'releaseLock'):
            window.closeDeployment()
        self.assertEqual([window.lineEdit1_1.text(), window.checkBox1_2.isChecked(), window.radioButton1_2.isChecked()],
                         ['', False, False])
        window.activeProfile = window.metadataGroup = 'Other'
        self.assertTrue(window.loadProfile())
        self.assertEqual(window.metadataTypesDict, {'ExclusiveRadioBox1': 'Bottom'})
        window.dataDB = first
        first.dbOpen()

    def test_grid_species_stay_on_their_frame_when_record_is_turned_off(self):
        window = self.window
        show = lambda view: view.setImageFromCvImage(np.zeros((200, 300, 3), dtype=np.uint8))
        patch.object(window, 'readImage', side_effect=show).start()
        window.gridSetup.update(GridSize='2x2', RandomizeCell=False, PersistentGrid=False, CellBoundary=False)
        self.record()
        window.gridCheck.setChecked(True)
        self.click()
        self.record()
        window.changeFrame(1)
        self.assertEqual(self.rows("SELECT frame_number,metadata_value FROM FRAME_METADATA WHERE metadata_type='SpeciesInGrid'"),
                         [['0', 'Fish']])

    def test_each_frame_keeps_its_own_grid_cell_and_species(self):
        window = self.window
        show = lambda view: view.setImageFromCvImage(np.zeros((200, 300, 3), dtype=np.uint8))
        patch.object(window, 'readImage', side_effect=show).start()
        window.gridSetup.update(GridSize='2x2', RandomizeCell=True, PersistentGrid=True, CellBoundary=True)
        self.record()
        with patch('random.randrange', return_value=0):
            window.gridCheck.setChecked(True)
            self.click()
            window.changeFrame(1)
        with patch('random.randrange', return_value=3):
            window.changeFrame(0)
            # the cell of frame 0 is still the top left one
            self.click(x=90)
        self.assertEqual(self.count('targets'), 2)
        species = "SELECT metadata_value FROM FRAME_METADATA WHERE metadata_type='SpeciesInGrid' AND frame_number=%d"
        self.assertEqual(self.rows(species % 0), [['Fish']])
        self.assertEqual(self.rows(species % 1), [['']])

    def test_a_grid_size_used_again_on_a_frame_keeps_its_number_cell_and_species(self):
        window = self.window
        show = lambda view: view.setImageFromCvImage(np.zeros((200, 300, 3), dtype=np.uint8))
        patch.object(window, 'readImage', side_effect=show).start()
        window.gridSetup.update(GridSize='2x2', RandomizeCell=True, PersistentGrid=True, CellBoundary=False)
        self.record()
        with patch('random.randrange', return_value=0):
            window.gridCheck.setChecked(True)
            self.click()
            window.gridCheck.setChecked(False)
            window.gridSetup['GridSize'] = '3x3'
            window.gridCheck.setChecked(True)
            self.click(x=90)
            # a species not saved yet survives drawing the frame again
            self.press(Qt.Key_Escape)
            window.gridCheck.setChecked(False)
        window.changeFrame(1)
        window.changeFrame(0)
        with patch('random.randrange', return_value=3):
            window.gridCheck.setChecked(True)
            window.changeFrame(1)
        self.assertEqual(self.rows("SELECT metadata_tag,metadata_type,metadata_value FROM FRAME_METADATA WHERE frame_number=0 "
                                   "AND metadata_type IN ('GridSize','RandomCell','SpeciesInGrid') ORDER BY 1,2"),
                         [['1', 'GridSize', '2x2'], ['1', 'RandomCell', '0'], ['1', 'SpeciesInGrid', 'Fish'],
                          ['2', 'GridSize', '3x3'], ['2', 'RandomCell', '0'], ['2', 'SpeciesInGrid', 'Fish']])

    def test_a_persistent_grid_comes_back_with_record_and_keeps_its_cell(self):
        window = self.window
        show = lambda view: view.setImageFromCvImage(np.zeros((200, 300, 3), dtype=np.uint8))
        patch.object(window, 'readImage', side_effect=show).start()
        window.gridSetup.update(GridSize='2x2', RandomizeCell=True, PersistentGrid=True, CellBoundary=False)
        self.record()
        with patch('random.randrange', return_value=0):
            window.gridCheck.setChecked(True)
        with patch('random.randrange', return_value=3):
            self.press(Qt.Key_Escape)
            self.assertEqual(window.randomCell, 0)
            self.record()
            self.record()
            self.assertEqual(window.randomCell, 0)
            self.assertTrue(all(line.scene() is not None for line in window.gridLines[window.gvLeft]))
            window.changeFrame(1)
            self.assertEqual(window.randomCell, 3)

    def test_species_stay_with_their_grid_when_another_size_is_chosen(self):
        window = self.window
        show = lambda view: view.setImageFromCvImage(np.zeros((200, 300, 3), dtype=np.uint8))
        patch.object(window, 'readImage', side_effect=show).start()
        window.gridSetup.update(GridSize='2x2', RandomizeCell=True, CellBoundary=False)

        def choose(dialog):
            dialog.gridSizeBox.setCurrentText('3x3')
            dialog.okBtn.click()
            return dialog.result()

        for frame, persistent in enumerate((False, True)):
            window.gridSetup.update(GridSize='2x2', PersistentGrid=persistent)
            window.changeFrame(frame)
            if not window.recordBtn.isChecked():
                self.record()
            with patch('random.randrange', return_value=0):
                window.gridCheck.setChecked(True)
            self.click()
            with patch('random.randrange', return_value=3), patch('dialogs.gridsetupdlg.GridSetupDlg.exec', choose):
                window.actionGrid_setup.trigger()
            window.gridCheck.setChecked(False)
            self.assertEqual(self.rows("SELECT metadata_type,metadata_value FROM FRAME_METADATA WHERE frame_number=%d "
                                       "AND metadata_type IN ('GridSize','RandomCell','SpeciesInGrid') ORDER BY 1" % frame),
                             [['GridSize', '2x2'], ['RandomCell', '0'], ['SpeciesInGrid', 'Fish']], persistent)

    def test_the_grid_window_saves_the_counts_only_of_a_grid_that_is_replaced(self):
        window = self.window
        show = lambda view: view.setImageFromCvImage(np.zeros((200, 300, 3), dtype=np.uint8))
        patch.object(window, 'readImage', side_effect=show).start()
        window.gridSetup.update(GridSize='2x2', RandomizeCell=False, PersistentGrid=True, CellBoundary=False)
        grid = lambda frame: self.rows("SELECT metadata_type,metadata_value FROM FRAME_METADATA WHERE frame_number=%d "
                                       "AND metadata_type IN ('GridSize','RandomCell','SpeciesInGrid') ORDER BY 1" % frame)

        def choose(size):
            def ok(dialog):
                dialog.randomCheck.setChecked(True)
                dialog.gridSizeBox.setCurrentText(size)
                dialog.okBtn.click()
                return dialog.result()
            with patch('random.randrange', return_value=3), patch('dialogs.gridsetupdlg.GridSetupDlg.exec', ok):
                window.actionGrid_setup.trigger()

        self.record()
        window.gridCheck.setChecked(True)
        self.click()
        choose('2x2')
        self.click(x=200, y=150)
        self.click(x=220, y=150)
        window.gridCheck.setChecked(False)
        # the square drawn after OK is the one that is stored
        self.assertEqual(grid(0), [['GridSize', '2x2'], ['RandomCell', '3'], ['SpeciesInGrid', 'Fish']])
        # an undo brings the species back with Grid off: the next frame has none
        self.undoKey()
        window.changeFrame(1)
        choose('2x2')
        choose('3x3')
        self.assertEqual(grid(1), [])

    def test_an_annotator_question_that_is_cancelled_is_asked_again(self):
        window = self.window
        window.annotator = None
        window.appSettings.remove('annotator')
        with patch('dialogs.annotatorDlg.AnnotatorDlg.exec', lambda dialog: 0):
            window.setAnnotator()
        self.assertEqual(window.annotator, 'UNID')
        self.assertIsNone(window.appSettings.value('annotator'))

    def test_selecting_a_fish_does_not_change_who_annotated_the_frame(self):
        window = self.window
        self.record()
        self.click()
        window.changeFrame(1)
        window.changeFrame(0)
        self.record()
        window.annotator = 'Second annotator'
        self.record()
        mark = next(mark for mark, info in window.pointMarks.items() if info[1] is window.gvLeft)
        window.imageClick(window.gvLeft, QPointF(60, 60), Qt.RightButton, Qt.NoModifier, [mark])
        window.changeFrame(1)
        self.assertEqual(self.rows('SELECT annotator FROM frames WHERE frame_number=0'), [['Test annotator|Second annotator']])


if __name__ == '__main__':
    unittest.main()
