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
        self.assertEqual((self.window.mode, self.window.calibrationName), ('mono', None))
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

    def test_a_length_recomputed_elsewhere_loses_its_mark_and_other_marks_stay(self):
        self.measuredDeployment()
        self.write("INSERT INTO lines SELECT * FROM lines", 'UPDATE lines SET x2=x2*2 WHERE rowid=1',
                   "UPDATE lines SET calibration='other.npz', x2=x2*2 WHERE rowid=2")
        self.load()
        self.assertEqual(self.marks(), [None, 'other.npz'])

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
