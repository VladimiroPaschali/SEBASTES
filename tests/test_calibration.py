"""The calibration of a deployment: its copy in the data folder, the mark of each length, changing it."""
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import unittest
from contextlib import closing
from unittest.mock import patch

import test_profiles as profiles
import MainWindow as main
import calibration
import numpy as np
from PySide6.QtCore import QPointF
from PySide6.QtTest import QTest


class CalibrationCase(unittest.TestCase):
    '''A deployment D with the calibrations A and B (twice the baseline of A: every length doubles).'''
    setUpClass = classmethod(profiles.ProfileTests.setUpClass.__func__)
    tearDown = profiles.ProfileTests.tearDown
    addProfile = profiles.ProfileTests.addProfile
    rows = profiles.ProfileTests.rows
    load = profiles.ProfileTests.load
    click = profiles.ProfileTests.click
    measure = profiles.ProfileTests.measure

    def setUp(self):
        profiles.ProfileTests.setUp(self)
        # a fresh copy of the repository has no db folder: SEBASTES says so when it starts
        self.fixture.warning.reset_mock()
        self.data = self.deploymentPath + '/data/'
        self.calibrations = str(Path(self.deploymentPath).parent / 'calibrations') + '/'

    def warned(self):
        texts = [call.args[2] for call in self.fixture.warning.call_args_list]
        # the images of the test have no time
        return [text for text in texts if not text.startswith('Timestamp')]

    def write(self, *statements):
        '''Writes to the data database of the deployment, which is closed.'''
        with closing(sqlite3.connect(self.data + 'P_D.db')) as connection, connection:
            for statement in statements:
                connection.execute(statement)

    def read(self, statement):
        with closing(sqlite3.connect(self.data + 'P_D.db')) as connection:
            return [list(row) for row in connection.execute(statement)]

    def marks(self):
        return [row[0] for row in self.rows('SELECT calibration FROM lines ORDER BY rowid')]

    def measuredDeployment(self):
        '''One length computed with A, and the deployment closed.'''
        self.load()
        self.window.recordBtn.trigger()
        length = self.measure()
        self.window.recordBtn.trigger()
        self.window.closeDeployment()
        return length


class OpeningTests(CalibrationCase):
    def test_the_first_opening_copies_the_calibration_and_later_ones_use_the_copy(self):
        self.load()
        window = self.window
        self.assertEqual((window.mode, window.calibrationName), ('stereo', 'A.npz'))
        self.assertEqual(Path(self.data + 'A.npz').read_bytes(), Path(self.calibrations + 'A.npz').read_bytes())
        self.assertEqual(self.rows('SELECT calibration FROM deployment'), [['A.npz']])
        window.closeDeployment()
        # the profile names another file and SEBASTES/calibrations lost this one
        window.appDB.dbExec("UPDATE PROFILE_SETTINGS SET value='B.npz' WHERE setting='CalibrationFileName'")
        os.remove(self.calibrations + 'A.npz')
        self.load()
        self.assertEqual((window.mode, window.calibrationName), ('stereo', 'A.npz'))
        self.assertEqual(window.stereoComp.calData['T'][0][0], -100.)
        self.assertEqual(self.warned(), [])

    def test_another_file_with_the_name_of_the_profile_one_is_not_overwritten(self):
        os.makedirs(self.data)
        shutil.copy(self.calibrations + 'B.npz', self.data + 'A.npz')
        self.load()
        self.assertEqual(self.window.calibrationName, 'A (2).npz')
        self.assertEqual(Path(self.data + 'A.npz').read_bytes(), Path(self.calibrations + 'B.npz').read_bytes())
        self.assertEqual(calibration.copyTo(self.calibrations + 'A.npz', self.data), 'A (2).npz')
        self.assertEqual(calibration.copyTo(self.calibrations + 'B.npz', self.data), 'B.npz')

    def test_a_copy_that_fails_is_told_and_the_file_is_used_where_it_is(self):
        with patch.object(calibration, 'copyTo', side_effect=OSError('disk full')):
            self.load()
        self.assertEqual((self.window.mode, self.window.calibrationName), ('stereo', 'A.npz'))
        self.assertIn('disk full', self.warned()[-1])

    def test_a_failed_copy_does_not_borrow_the_name_of_another_file(self):
        os.makedirs(self.data)
        shutil.copy(self.calibrations + 'B.npz', self.data + 'A.npz')
        with patch.object(calibration, 'copyTo', side_effect=OSError('disk full')):
            self.load()
        self.assertEqual((self.window.mode, self.window.calibrationName, self.window.missingCalibration), ('mono', None, 'A.npz'))
        self.assertIn('opens without 3D measurements', self.warned()[-1])
        self.assertEqual(self.rows('SELECT calibration FROM deployment'), [[None]])

    def test_a_database_that_cannot_be_written_opens(self):
        self.measuredDeployment()
        # something to write at the opening: the name of the deployment, the mark of its length
        self.write('UPDATE deployment SET calibration=NULL', 'UPDATE lines SET calibration=NULL')
        for recorded in (False, True):
            os.chmod(self.data + 'P_D.db', stat.S_IREAD)
            try:
                self.load()
                self.assertFalse(self.window.noLoad)
                self.assertEqual((self.window.mode, self.window.calibrationName), ('stereo', 'A.npz'))
                self.assertEqual(self.marks(), ['A.npz'] if recorded else [None])
                self.window.closeDeployment()
            finally:
                os.chmod(self.data + 'P_D.db', stat.S_IREAD | stat.S_IWRITE)
            if not recorded:
                self.load()
                self.window.closeDeployment()
                self.assertEqual(self.read('SELECT calibration FROM deployment UNION ALL SELECT calibration FROM lines'), [['A.npz']] * 2)

    def test_opening_writes_nothing_when_nothing_changes(self):
        self.measuredDeployment()
        with closing(sqlite3.connect(self.data + 'P_D.db', isolation_level=None)) as other:
            other.execute('BEGIN IMMEDIATE')
            self.load()
            other.execute('ROLLBACK')
        self.assertFalse(self.window.noLoad)
        self.assertEqual((self.window.mode, self.warned()), ('stereo', []))

    def test_a_copy_that_stops_half_way_leaves_no_file(self):
        with patch.object(calibration.os, 'replace', side_effect=OSError('disk full')):
            self.load()
        self.assertEqual([name for name in os.listdir(self.data) if 'npz' in name], [])
        self.window.closeDeployment()
        self.load()
        self.assertEqual((self.window.mode, self.window.calibrationName), ('stereo', 'A.npz'))
        self.assertTrue(os.path.isfile(self.data + 'A.npz'))

    def test_a_missing_or_unreadable_calibration_opens_the_deployment_without_3d(self):
        self.measuredDeployment()
        os.remove(self.data + 'A.npz')
        os.remove(self.calibrations + 'A.npz')
        window = self.window
        self.load()
        self.assertEqual((window.mode, window.calibrationName, window.stereoComp.calData), ('mono', None, {}))
        self.assertIn('A.npz was not found', self.warned()[-1])
        # the name stays for when the file is back
        self.assertEqual(self.rows('SELECT calibration FROM deployment'), [['A.npz']])
        self.assertEqual(self.marks(), ['A.npz'])
        window.closeDeployment()
        Path(self.data + 'A.npz').write_bytes(b'nothing')
        self.load()
        self.assertEqual(window.mode, 'mono')
        self.assertIn('A.npz is not a stereo calibration', self.warned()[-1])
        self.assertNotIn('Traceback', self.warned()[-1])

    def test_a_profile_without_calibration_opens_without_a_message(self):
        self.window.appDB.dbExec("UPDATE PROFILE_SETTINGS SET value='' WHERE setting='CalibrationFileName'")
        self.load()
        self.assertEqual((self.window.mode, self.window.calibrationName), ('mono', None))
        self.assertEqual(self.warned(), [])
        self.assertEqual(self.rows('SELECT calibration FROM deployment'), [[None]])

    def test_a_deployment_that_lost_its_row_keeps_the_calibration_of_its_lengths(self):
        self.measuredDeployment()
        self.write('DELETE FROM deployment')
        self.window.appDB.dbExec("UPDATE PROFILE_SETTINGS SET value='B.npz' WHERE setting='CalibrationFileName'")
        self.load()
        self.assertEqual(self.window.calibrationName, 'A.npz')
        self.assertEqual(self.rows('SELECT calibration FROM deployment'), [['A.npz']])

    def test_a_reload_that_fails_keeps_the_calibration_of_the_deployment(self):
        self.load()
        window = self.window
        self.addProfile('Broken')
        window.appDB.dbExec("DELETE FROM PROFILE_SETTINGS WHERE profile='Broken' AND setting='CollectMetadata'")
        window.reloadDeployment('Broken')
        self.errors.clear()
        self.assertTrue(window.noLoad)
        self.assertEqual(self.read('SELECT profile, calibration FROM deployment'), [['First', 'A.npz']])

    def test_a_profile_that_no_longer_loads_does_not_lose_the_calibration(self):
        self.load()
        window = self.window
        window.changeCalibration(self.calibrations + 'B.npz')
        window.closeDeployment()
        # e.g. the folder was copied to a computer that doesn't have the profile
        window.appDB.dbExec("UPDATE PROFILE_SETTINGS SET profile='Other'")
        with self.assertRaises(AssertionError):
            self.load()
        self.errors.clear()
        self.assertTrue(window.noLoad)
        window.appDB.dbExec("UPDATE PROFILE_SETTINGS SET profile='First'")
        self.load()
        self.assertEqual(window.calibrationName, 'B.npz')
        self.assertEqual(self.rows('SELECT profile, calibration FROM deployment'), [['First', 'B.npz']])

    def test_a_row_without_a_profile_is_left_only_when_it_alone_tells_the_calibration(self):
        # an older SEBASTES asks for the profile at every opening as long as the first row has none
        self.measuredDeployment()
        window = self.window
        for calibration, left in (('A.npz', []), ('B.npz', [['', 'B.npz']])):
            self.write("UPDATE deployment SET calibration='%s'" % calibration)
            window.appDB.dbExec("UPDATE PROFILE_SETTINGS SET profile='Other'")
            with self.assertRaises(AssertionError):
                self.load()
            self.errors.clear()
            self.assertEqual(self.read('SELECT profile, calibration FROM deployment'), left)
            window.appDB.dbExec("UPDATE PROFILE_SETTINGS SET profile='First'")
            shutil.copy(self.calibrations + calibration, self.data + calibration)
            self.load()
            self.assertEqual(self.rows('SELECT profile, calibration FROM deployment'), [['First', calibration]])
            window.closeDeployment()


class MarkTests(CalibrationCase):
    def test_every_way_of_measuring_marks_the_length(self):
        self.load()
        window = self.window
        window.recordBtn.trigger()
        self.measure()  # guided
        self.assertEqual(self.marks(), ['A.npz'])
        for automatic in (False, True):
            window.measureBtn.setEnabled(True)
            window.measureBtn.setChecked(True)
            window.toggleMeasure()
            window.computeMatchBox.setChecked(automatic)
            window.matchThresholdEdit.setText('')
            window.pairedTarget = True
            with patch.object(window.stereoComp, 'computeMatch',
                              lambda first, second, point: (True, point - [[10, 0]], 1.0)):
                for view in (window.gvLeft,) if automatic else (window.gvLeft, window.gvRight):
                    offset = 0 if view is window.gvLeft else 10
                    window.activeLine[view] = None
                    window.rubberBanding = True
                    line = view.addDimensionLine(QPointF(100 - offset, 80), QPointF(150 - offset, 80))
                    with patch.object(view, 'endDimensionLine', return_value=line):
                        window.handleImageRelease(view, QPointF(), main.Qt.LeftButton, main.Qt.NoModifier)
            self.assertEqual(self.marks(), ['A.npz'], automatic)

    def test_a_database_without_the_columns_gets_them_and_only_reproduced_lengths_are_marked(self):
        self.measuredDeployment()
        self.write('ALTER TABLE lines DROP COLUMN calibration', 'ALTER TABLE deployment DROP COLUMN calibration',
                   # a length that this calibration did not give
                   "INSERT INTO lines SELECT * FROM lines", 'UPDATE lines SET x1=x1+0.01 WHERE rowid=2')
        self.load()
        self.assertEqual(self.marks(), ['A.npz', None])
        self.assertEqual(self.rows('SELECT calibration FROM deployment'), [['A.npz']])
        self.assertEqual([name for name in os.listdir(self.data) if 'bak' in name], [])

    def test_a_length_recomputed_elsewhere_loses_its_mark(self):
        self.measuredDeployment()
        shutil.copy(self.calibrations + 'B.npz', self.data + 'B.npz')
        self.write("INSERT INTO lines SELECT * FROM lines", "INSERT INTO lines SELECT * FROM lines",
                   # the first two are what neither A nor B gives, the third is what A does
                   'UPDATE lines SET x2=x2*2 WHERE rowid<3', "UPDATE lines SET calibration='B.npz' WHERE rowid IN (2, 3)",
                   # a file that is gone can't be checked
                   "UPDATE lines SET calibration='gone.npz' WHERE rowid=4")
        self.load()
        self.assertEqual(self.marks(), [None, None, 'A.npz', 'gone.npz'])

    def test_the_csv_has_the_calibration_of_each_length(self):
        self.measuredDeployment()
        header, row = Path(self.data + 'P_D_lines.csv').read_text().splitlines()
        self.assertEqual((header.split(',')[-1], row.split(',')[-1]), ('CALIBRATION', 'A.npz'))

    def test_the_length_cell_says_what_it_was_computed_with(self):
        self.load()
        window = self.window
        window.recordBtn.trigger()
        self.measure()
        table = window.measurementsDock.table
        window.measurementsDock.refresh()
        self.assertEqual(table.item(0, 2).toolTip(), 'Computed with A.npz')
        window.dataDB.dbExec('UPDATE lines SET calibration=NULL')
        window.measurementsDock.refresh()
        self.assertEqual(table.item(0, 2).toolTip(), 'The calibration of this length was not recorded')


class ChangeTests(CalibrationCase):
    def change(self, name, answer=None):
        '''Chooses a file of SEBASTES/calibrations; returns the questions that were asked (name, text, second button).'''
        asked = []
        with patch.object(self.window, 'askRecompute', lambda *args: asked.append(args) or answer):
            self.window.changeCalibration(self.calibrations + name)
        return asked

    def lengths(self):
        return [(float(length), mark) for length, mark in self.rows('SELECT length, calibration FROM lines ORDER BY rowid')]

    def recording(self):
        # wide enough for the notices beside the prompt, also with the large fonts of the offscreen platform
        self.window.resize(4000, 900)
        self.window.show()
        self.load()
        self.window.recordBtn.trigger()
        return self.measure()

    def test_change_and_recompute_gives_what_measuring_again_would(self):
        before = self.recording()
        window = self.window
        with patch.object(window.datadlg, 'refreshView') as view:
            window.showDataCheck.setChecked(True)
            view.reset_mock()
            asked = self.change('B.npz', True)
            view.assert_called_once()
        self.assertEqual(asked, [('B.npz', 'The saved length changes, by 100 %. It was computed with A.npz.',
                                  'Use for New Lengths Only')])
        self.assertEqual((window.mode, window.calibrationName), ('stereo', 'B.npz'))
        self.assertEqual(self.rows('SELECT calibration FROM deployment'), [['B.npz']])
        self.assertIn('1 length recomputed.', window.statusBar.currentMessage())
        self.assertIn('LEFT image', window.statusBar.currentMessage())
        self.assertTrue(window.measureChip.isHidden())
        self.undoKey()
        recomputed = self.lengths()
        self.assertEqual(recomputed, [(recomputed[0][0], 'B.npz')])
        self.assertAlmostEqual(recomputed[0][0], 2 * before, places=1)
        self.assertEqual(self.measureAgain(), recomputed[0][0])
        self.assertEqual(window.measurementsDock.table.item(0, 2).toolTip(), 'Computed with B.npz')

    def measureAgain(self):
        '''Another fish at the same pixels; the species button is still down.'''
        for right, x in ((False, 100), (True, 90), (False, 160), (True, 150)):
            self.click(right=right, shift=True, x=x, y=60)
        return self.lengths()[-1][0]

    def undoKey(self):
        profiles.annotation_fixture.AnnotationUndoTests.undoKey(self)

    def test_change_for_new_lengths_only_keeps_the_saved_ones_and_can_be_followed_by_a_recompute(self):
        before = self.recording()
        window = self.window
        self.change('B.npz', False)
        self.assertEqual(self.lengths(), [(before, 'A.npz')])
        self.measureAgain()
        self.assertEqual([mark for length, mark in self.lengths()], ['A.npz', 'B.npz'])
        window.measurementsDock.refresh()
        self.assertIn('1 of the 2 lengths was computed with it.', window.calibrationChip.toolTip())
        # the file in use again: the old length can still be recomputed with it
        asked = self.change('B.npz', True)
        self.assertEqual(asked[0][1], '1 of the 2 saved lengths changes, by 100 %. It was computed with A.npz.')
        self.assertEqual([mark for length, mark in self.lengths()], ['B.npz', 'B.npz'])
        self.assertNotIn('computed with it', window.calibrationChip.toolTip())

    def test_the_file_that_made_the_lengths_is_recognised(self):
        self.recording()
        window = self.window
        self.change('B.npz', True)
        window.dataDB.dbExec('UPDATE lines SET calibration=NULL')
        self.change('A.npz', False)
        self.assertEqual([mark for length, mark in self.lengths()], [None])
        self.assertIn('The saved length was not computed with it.', window.calibrationChip.toolTip())
        self.assertEqual(self.change('B.npz'), [])
        self.assertEqual([mark for length, mark in self.lengths()], ['B.npz'])
        self.assertNotIn('computed with it', window.calibrationChip.toolTip())

    def test_a_file_with_the_name_of_a_lost_one_does_not_take_its_lengths(self):
        self.measuredDeployment()
        os.remove(self.data + 'A.npz')
        os.remove(self.calibrations + 'A.npz')
        self.load()
        shutil.copy(self.calibrations + 'B.npz', self.calibrations + 'A.npz')
        asked = self.change('A.npz', False)
        self.assertEqual(asked[0][1], 'The saved length changes, by 100 %. It was computed with another file of the same name.')
        self.assertEqual((self.window.calibrationName, self.marks()), ('A.npz', [None]))

    def test_positions_out_of_step_with_the_lengths_are_asked_about(self):
        before = self.recording()
        # an older SEBASTES recomputes the points and not the lengths
        self.window.dataDB.dbExec('UPDATE points SET x=x*2, y=y*2, z=z*2, range=range*2')
        asked = self.change('A.npz', True)
        self.assertEqual(asked, [('A.npz', 'The 3D position of the saved target changes.', 'Use for New Targets Only')])
        self.assertIn('Calibration changed, 1 target recomputed.', self.window.statusBar.currentMessage())
        self.assertEqual(self.lengths(), [(before, 'A.npz')])
        self.assertEqual(self.change('A.npz'), [])

    def test_recompute_leaves_other_deployments_and_lengths_without_clicks_alone(self):
        self.recording()
        window = self.window
        window.dataDB.dbExec("INSERT INTO lines SELECT * FROM lines")
        window.dataDB.dbExec("UPDATE lines SET deployment_id='other' WHERE rowid=2")
        window.dataDB.dbExec("INSERT INTO lines (deployment_id, frame_number, target_number, line_label, length) VALUES ('D', 0, 9, 'length', 5)")
        kept = self.lengths()[1:]
        self.change('B.npz', True)
        self.assertEqual(self.lengths()[1:], kept)
        self.assertEqual(kept[1], (5., None))
        self.assertEqual(self.lengths()[0][1], 'B.npz')

    def test_a_locked_database_is_told(self):
        self.load()
        with closing(sqlite3.connect(self.data + 'P_D.db', isolation_level=None)) as other:
            other.execute('BEGIN EXCLUSIVE')
            self.window.changeCalibration(self.calibrations + 'B.npz')
            other.execute('ROLLBACK')
        self.assertIn('locked', self.errors.pop())
        self.assertEqual(self.window.calibrationName, 'A.npz')

    def test_cancel_and_a_file_that_cannot_be_used_change_nothing(self):
        before = self.recording()
        window = self.window
        comp = window.stereoComp
        Path(self.calibrations + 'C.npz').write_bytes(b'nothing')
        self.change('B.npz', None)
        self.assertEqual(self.change('C.npz'), [])
        self.assertIn('C.npz is not a stereo calibration', self.warned()[-1])
        with patch.object(main.QFileDialog, 'getOpenFileName', return_value=('', '')) as dialog:
            window.actionCalibration.trigger()
        self.assertEqual(dialog.call_args.args[1:], ('Calibration of D', '../calibrations', 'Stereo calibrations (*.npz *.mat *.yml)'))
        self.assertIs(window.stereoComp, comp)
        self.assertEqual((window.calibrationName, self.lengths()), ('A.npz', [(before, 'A.npz')]))
        self.assertEqual(sorted(name for name in os.listdir(self.data) if name.endswith('.npz')), ['A.npz'])

    def test_the_file_in_use_is_only_noticed(self):
        self.recording()
        for recording in (True, False):
            self.window.recordBtn.setChecked(recording)
            for attempt in range(2):
                self.assertEqual(self.change('A.npz'), [])
            message = self.window.statusBar.currentMessage()
            self.assertEqual(message.count('This calibration is already in use.'), 1)
            self.assertEqual('LEFT image' in message, recording)

    def test_a_notice_without_room_beside_the_prompt_is_alone_for_a_while(self):
        self.recording()
        window = self.window
        prompt, notice = main.FISH_PROMPTS[0], 'This calibration is already in use. '
        room = window.statusBar.fontMetrics().horizontalAdvance(notice + prompt)
        with patch.object(main, 'NOTICE_TIME', 1), patch.object(window, 'statusMessageRoom', return_value=room):
            self.change('A.npz')
            self.assertEqual(window.statusBar.currentMessage(), notice + prompt)
            window.statusMessageRoom.return_value = room - 1
            self.change('A.npz')
            self.assertEqual(window.statusBar.currentMessage(), notice)
            QTest.qWait(50)
            self.assertEqual(window.statusBar.currentMessage(), prompt)
            # what was said in the meantime stays
            self.change('A.npz')
            window.statusBar.showMessage('Last frame.')
            QTest.qWait(50)
            self.assertEqual(window.statusBar.currentMessage(), 'Last frame.')

    def test_the_dialog_gives_the_file_and_nothing_saved_means_no_question(self):
        self.load()
        window = self.window
        with patch.object(main.QFileDialog, 'getOpenFileName', return_value=(self.calibrations + 'B.npz', '')), \
                patch.object(window, 'askRecompute', side_effect=AssertionError('asked')):
            window.calibrationChip.click()
        self.assertEqual(window.calibrationName, 'B.npz')
        self.assertTrue(window.calibrationChip.toolTip().startswith('B.npz'))
        window.closeDeployment()
        self.load()
        self.assertEqual(window.calibrationName, 'B.npz')

    def test_other_bytes_under_the_same_name_are_another_copy(self):
        self.recording()
        shutil.copy(self.calibrations + 'B.npz', self.calibrations + 'A.npz')
        self.change('A.npz', True)
        self.assertEqual(self.window.calibrationName, 'A (2).npz')
        self.assertEqual([mark for length, mark in self.lengths()], ['A (2).npz'])

    def test_a_missing_calibration_can_be_replaced(self):
        before = self.measuredDeployment()
        os.remove(self.data + 'A.npz')
        os.remove(self.calibrations + 'A.npz')
        self.load()
        window = self.window
        self.assertEqual(window.calibrationChip.text(), 'Calibration missing')
        self.assertEqual(window.calibrationChip.property('level'), 'missing')
        self.assertIn('A.npz', window.calibrationChip.toolTip())
        asked = self.change('B.npz', True)  # outside Record
        self.assertEqual(len(asked), 1)
        self.assertEqual((window.mode, window.missingCalibration), ('stereo', None))
        self.assertEqual(window.calibrationChip.property('level'), 'ok')
        self.assertAlmostEqual(self.lengths()[0][0], 2 * before, places=1)
        self.assertFalse(window.recordBtn.isChecked())
        self.assertTrue(window.lineMarks)

    def test_an_error_half_way_leaves_everything_as_it_was(self):
        before = self.recording()
        window = self.window
        comp = window.stereoComp
        saved = self.rows('SELECT * FROM points'), self.rows('SELECT * FROM lines'), self.rows('SELECT * FROM deployment')
        # the points are recomputed before the lengths, whose update fails
        window.dataDB.dbExec("CREATE TRIGGER fail BEFORE UPDATE ON lines BEGIN SELECT RAISE(ABORT, 'no room'); END")
        for action in (lambda: self.change('B.npz', True), window.recomputeBtn.trigger):
            action()
            self.assertIn('no room', self.errors.pop())
            self.assertIs(window.stereoComp, comp)
            self.assertEqual((window.mode, window.calibrationName), ('stereo', 'A.npz'))
            self.assertEqual((self.rows('SELECT * FROM points'), self.rows('SELECT * FROM lines'),
                              self.rows('SELECT * FROM deployment')), saved)
            self.assertEqual(set(window.activeLine.values()), {None})

    def test_recompute_3d_marks_all_the_lengths(self):
        before = self.recording()
        window = self.window
        window.dataDB.dbExec('UPDATE lines SET calibration=NULL, length=1')
        window.recomputeBtn.trigger()
        self.assertEqual(self.lengths(), [(before, 'A.npz')])
        self.assertEqual(window.markUndoHistory, [])

    def test_saved_points_alone_are_asked_about(self):
        self.window.resize(4000, 900)
        self.window.show()
        self.load()
        window = self.window
        window.recordBtn.trigger()
        window.selectSpeciesByKey(1)
        for right, x in ((False, 100), (True, 90)):
            self.click(right=right, shift=True, x=x, y=60)
        before = float(self.rows('SELECT range FROM points')[0][0])
        asked = self.change('B.npz', True)
        self.assertEqual(asked, [('B.npz', 'The 3D position of the saved target changes.', 'Use for New Targets Only')])
        self.assertAlmostEqual(float(self.rows('SELECT range FROM points')[0][0]), 2 * before, delta=0.2)
        self.assertIn('1 target recomputed.', window.statusBar.currentMessage())
        self.assertEqual(self.change('B.npz'), [])

    def test_the_question(self):
        self.load()
        def describe(changed, total):
            return self.window.describeChanges('new.npz', changed, total)
        self.assertEqual(describe([('A.npz', 100, 102)] * 7 + [('A.npz', 100, 104)], 10),
                         '8 of the 10 saved lengths change, by 2 to 4 %. They were computed with A.npz.')
        self.assertEqual(describe([('A.npz', 100, 103), ('A.npz', 100, 97)], 2),
                         '2 of the 2 saved lengths change, by 3 %. They were computed with A.npz.')
        self.assertEqual(describe([('A.npz', 100, 100.1), (None, 100, 99.9)], 3),
                         '2 of the 3 saved lengths change, by less than 1 %. They were computed with A.npz (1) and with a '
                         'calibration that was not recorded (1).')
        self.assertEqual(describe([(None, 100, 110)] * 3 + [('B.npz', 100, 110)] * 2 + [('A.npz', 100, 110)] * 5, 10),
                         '10 of the 10 saved lengths change, by 10 %. They were computed with A.npz (5), with B.npz (2) and '
                         'with a calibration that was not recorded (3).')
        self.assertEqual(describe([(None, None, 5.)], 1),
                         'The saved length changes. It was computed with a calibration that was not recorded.')
        self.assertEqual(describe([('new.npz', 100, 100.1), ('A.npz', 100, 103)], 2),
                         '2 of the 2 saved lengths change, by up to 3 %. They were computed with A.npz (1) and with another file '
                         'of the same name (1).')

    def test_the_buttons_of_the_question(self):
        self.load()
        for chosen, expected in (('Use and Recompute', True), ('Use for New Lengths Only', False), ('Cancel', None)):
            shown = []

            def answer(box):
                buttons = {button.text().replace('&', ''): button for button in box.buttons()}
                shown.append((box.text(), box.informativeText(), box.defaultButton().text(), box.escapeButton().text().replace('&', '')))
                buttons[chosen].click()
            with patch.object(main.QMessageBox, 'exec', answer):
                self.assertIs(self.window.askRecompute('B.npz', 'Why.', 'Use for New Lengths Only'), expected, chosen)
            self.assertEqual(shown, [('Use B.npz for this deployment?', 'Why.', 'Use and Recompute', 'Cancel')])


class ReloadTests(CalibrationCase):
    def reload(self, profile='First', calibration=None):
        '''Reloads, with the profile's file changed first; returns the files that were asked about.'''
        if calibration is not None:
            self.window.appDB.dbExec("UPDATE PROFILE_SETTINGS SET value='%s' WHERE profile='%s' AND setting='CalibrationFileName'"
                                     % (calibration, profile))
        asked = []
        with patch.object(self.window, 'askRecompute', lambda name, *args: asked.append(name)):
            self.window.reloadDeployment(profile)
        return asked

    def setUp(self):
        CalibrationCase.setUp(self)
        self.load()
        self.window.recordBtn.trigger()
        self.measure()

    def test_a_profile_that_names_the_same_file_as_before_asks_nothing(self):
        with patch.object(self.window, 'askRecompute', return_value=False):
            self.window.changeCalibration(self.calibrations + 'B.npz')
        self.assertEqual(self.reload(), [])
        self.assertEqual(self.window.calibrationName, 'B.npz')

    def test_a_profile_that_names_another_file_asks_and_cancel_keeps_the_old_one(self):
        self.assertEqual(self.reload(calibration='B.npz'), ['B.npz'])
        self.assertEqual((self.window.calibrationName, self.window.recordBtn.isChecked()), ('A.npz', True))

    def test_another_name_for_the_bytes_in_use_asks_nothing(self):
        shutil.copy(self.calibrations + 'A.npz', self.calibrations + 'same.npz')
        self.assertEqual(self.reload(calibration='same.npz'), [])
        self.assertEqual(self.window.calibrationName, 'A.npz')

    def test_a_file_that_is_not_there_is_told(self):
        self.assertEqual(self.reload(calibration='gone.npz'), [])
        self.assertIn('gone.npz was not found', self.warned()[-1])
        self.assertEqual(self.window.calibrationName, 'A.npz')


    def test_a_missing_file_is_told_once_when_the_deployment_has_no_calibration(self):
        self.window.dataDB.dbExec('UPDATE deployment SET calibration=NULL')
        self.window.dataDB.dbExec('UPDATE lines SET calibration=NULL')
        before = len(self.warned())
        self.assertEqual(self.reload(calibration='gone.npz'), [])
        self.assertEqual(len(self.warned()), before + 1)


class ChipTests(CalibrationCase):
    def test_the_chip_follows_the_deployment(self):
        window = self.window
        self.assertFalse(window.actionCalibration.isEnabled())
        window.resize(4000, 800)
        window.show()
        self.load()
        chip = window.calibrationChip
        self.assertEqual((chip.isHidden(), chip.focusPolicy()), (False, main.Qt.NoFocus))
        self.assertTrue(chip.text().startswith('Calibration: A'))
        self.assertTrue(chip.toolTip().startswith('A.npz'))
        self.assertTrue(window.actionCalibration.isEnabled())
        self.assertIn('Copied in the data folder of the deployment.', chip.toolTip())
        room = window.statusMessageRoom()
        chip.hide()
        self.assertEqual(window.statusMessageRoom(), room + chip.sizeHint().width() + 6)
        window.unloadDeployment()
        self.assertTrue(chip.isHidden())
        self.assertFalse(window.actionCalibration.isEnabled())

    def test_a_long_name_is_elided_and_no_calibration_says_so(self):
        name = 'a_calibration_with_a_very_long_name_of_the_19th_of_august.npz'
        shutil.copy(self.calibrations + 'A.npz', self.calibrations + name)
        self.addProfile('Long', CalibrationFileName=name)
        self.addProfile('None', CalibrationFileName='')
        window = self.window
        window.resize(4000, 800)
        window.show()
        self.load()
        window.reloadDeployment('Long')
        self.assertEqual(window.calibrationName, 'A.npz')
        window.changeCalibration(self.calibrations + name)
        # the same bytes as the copy that is there, under another name
        self.assertEqual(window.calibrationName, name)
        chip = window.calibrationChip
        self.assertIn('\u2026', chip.text())
        self.assertLessEqual(chip.fontMetrics().horizontalAdvance(chip.text()), main.CALIBRATION_WIDTH + 2)
        self.assertTrue(chip.toolTip().startswith(name))
        window.dataDB.dbExec('UPDATE deployment SET calibration=NULL')
        window.reloadDeployment('None')
        self.assertEqual(chip.text(), 'No calibration')
        self.assertFalse(window.stereoAvailable())
        self.assertIn('this deployment has none', self.warned()[-1])
        window.missingCalibration = 'gone.npz'
        self.assertFalse(window.stereoAvailable())
        self.assertIn("gone.npz couldn't be loaded", self.warned()[-1])

    @patch.object(main, 'CALIBRATION_WIDTH', 700)  # the letters of the offscreen platform are wide
    def test_the_chip_leaves_room_for_the_prompts(self):
        name = 'reef & wall of the 19th of august.npz'
        shutil.copy(self.calibrations + 'A.npz', self.calibrations + name)
        window = self.window
        window.resize(4000, 800)
        window.show()
        self.load()
        window.changeCalibration(self.calibrations + name)
        chip = window.calibrationChip
        prompt = max(window.statusBar.fontMetrics().horizontalAdvance(text) for text in main.FISH_PROMPTS)
        self.assertTrue(chip.text().startswith('Calibration: reef && '), chip.text())
        window.recordBtn.trigger()
        window.showMeasureChip('Fish A', 0.4, 300, length=31.2, epi=0.5)
        # as narrow as leaves the prompt its room only when the chip gives up a part of its own
        width = 4000 - (window.statusMessageRoom() - prompt)
        full = chip.sizeHint().width()
        for less, name_ in ((80, 'reef && wall of the 19th of august.npz'), (full - 200, '\u2026')):
            window.resize(width - less, 800)
            self.fixture.app.processEvents()
            self.assertGreaterEqual(window.statusMessageRoom(), prompt)
            self.assertTrue(chip.text().startswith('r') and name_ in chip.text(), chip.text())
        window.resize(width - full + 60, 800)
        self.fixture.app.processEvents()
        self.assertEqual(chip.text(), 'Cal.')
        self.assertTrue(chip.toolTip().startswith(name))
        window.clearMeasureChip()
        window.recordBtn.trigger()
        window.resize(4000, 800)
        self.fixture.app.processEvents()
        self.assertTrue(chip.text().startswith('Calibration: reef && '), chip.text())


class MeasureTests(CalibrationCase):
    def test_measure_gives_the_numbers_of_calculate(self):
        self.load()
        window = self.window
        comp = window.stereoComp
        comp.calData['distCoeffsL'] = np.array([[-0.2, 0.05, 0.001, -0.002, 0.01]])
        comp.calData['R'] = main.cv2.Rodrigues(np.array([0.01, -0.03, 0.005]))[0]
        random = np.random.default_rng(1)
        rows = []
        for number in range(50):
            x1, x2 = random.uniform(120, 280, 2)
            y1, y2 = random.uniform(20, 180, 2)
            d1, d2 = random.uniform(5, 60, 2)
            rows.append([x1, y1, x2, y2, x1 - d1, y1 + random.normal(), x2 - d2, y2 + random.normal()])
        positions, lengths = calibration.measure(comp, rows)
        for row, position, length in zip(rows, positions, lengths):
            for view, values in ((window.gvLeft, row[:4]), (window.gvRight, row[4:])):
                window.activeLine[view] = view.addDimensionLine(QPointF(*values[:2]), QPointF(*values[2:]))
            window.calculate('line')
            self.assertEqual(length, window.targetStereoData[0])
            self.assertEqual(list(position), [float(value) for value in window.targetStereoData[11:17]])
        window.activeLine = {view: None for view in (window.gvLeft, window.gvRight)}
        self.assertEqual([part.shape for part in calibration.measure(comp, [])], [(0, 6), (0,)])

    def test_load_refuses_what_it_cannot_use(self):
        folder = Path(self.calibrations)
        (folder / 'text.npz').write_bytes(b'text')
        with np.load(folder / 'A.npz') as data:
            values = dict(data)
        np.savez(folder / 'wrong.npz', **dict(values, T=values['T'].ravel()))
        for name in ('text.npz', 'wrong.npz', 'A.txt', 'absent.npz'):
            with self.assertRaisesRegex(ValueError, name.replace('.', '\\.')):
                calibration.load(str(folder / name))
        shutil.copy(folder / 'A.npz', folder / 'UPPER.NPZ')
        self.assertEqual(calibration.load(str(folder / 'UPPER.NPZ')).calData['T'][0][0], -100.)


if __name__ == '__main__':
    unittest.main()
