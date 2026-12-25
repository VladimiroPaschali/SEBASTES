"""Edit profiles in the real profile window and reload an open deployment with them."""
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import test_annotation_undo as annotation_fixture
import test_project_setup as setup
import cv2
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QDialog
import MainWindow as main
from dialogs import makeseldlg, profilesetupdlg, selectprojectdlg

SETTINGS = dict(LeftCameraImagePath='left', RightCameraImagePath='right', CalibrationFileName='A.npz',
                FrameNumberIndices='5-7', ImageTimestampType='none', ImageTimestampFormat='', ImageTimestampStart='',
                ImageFileType='jpg', CollectMetadata='No', RotateLeftImage='0', RotateRightImage='0', SubsampleMask='')
PROJECT = dict(project='P', species_collection='C', metadata_group='NoMetadata')


class SelectProject:
    selectedProject, selectedProjectDict = 'P', PROJECT

    def __init__(self, *args):
        pass

    def exec(self):
        return 1


def choose(value):
    return type('Choose', (), {'__init__': lambda self, *args: setattr(self, 'value', value),
                               'exec_': lambda self: 1, 'exec': lambda self: 1})


class ProfileTests(unittest.TestCase):
    click = annotation_fixture.AnnotationUndoTests.click

    @classmethod
    def setUpClass(cls):
        annotation_fixture.AnnotationUndoTests.setUpClass()

    def setUp(self):
        annotation_fixture.AnnotationUndoTests.setUp(self)
        window = self.window
        window.recordBtn.setChecked(False)
        window.dataDB.dbClose()
        window.dataDB = None
        window.deployment = None
        window.noLoad = True
        window.stereoComp = main.pyStereoComp.pyStereoComp()

        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        for folder in ('application', 'calibrations', 'db', 'D/left', 'D/right'):
            (root / folder).mkdir(parents=True)
        (root / 'db/Project.db.sql').write_text((setup.ROOT / 'application/schema/Project.db.sql').read_text())
        camera = np.array([[200., 0., 150.], [0., 200., 100.], [0., 0., 1.]])
        for name, baseline in (('A', -100.), ('B', -200.)):
            np.savez(root / 'calibrations' / (name + '.npz'), cameraMatrixL=camera, cameraMatrixR=camera,
                     distCoeffsL=np.zeros((1, 5)), distCoeffsR=np.zeros((1, 5)), R=np.eye(3),
                     T=np.array([[baseline], [0.], [0.]]))
        for side in ('left', 'right'):
            for number in range(3):
                cv2.imwrite(str(root / 'D' / side / ('img_%03d.jpg' % number)), np.zeros((200, 300, 3), np.uint8))
        self.deploymentPath = str(root / 'D').replace(os.sep, '/')
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(root / 'application')

        db = window.appDB
        db.dbExec("INSERT INTO SPECIES_COLLECTIONS (species_collection, description) VALUES ('C', '')")
        db.dbExec("INSERT INTO SPECIES_SETUP (species_collection, species_group, description, button_color) VALUES ('C', 'Fish', '', '255,0,0')")
        self.addProfile('First')

    def tearDown(self):
        window = self.window
        if window.dataDB is not None:
            window.closeDeployment()
        for video in window.videoSources.values():
            video.release()
        window.dataDB = main.dbConnection.dbConnection(':memory:', '', '', label='spare%x' % id(self), driver='QSQLITE')
        window.dataDB.dbOpen()
        annotation_fixture.AnnotationUndoTests.tearDown(self)

    def addProfile(self, name, **changes):
        self.window.appDB.dbExec("INSERT INTO PROFILES (profile, active, description) VALUES ('%s', 'Yes', '')" % name)
        for setting, value in dict(SETTINGS, **changes).items():
            self.window.appDB.dbExec("INSERT INTO PROFILE_SETTINGS (profile, setting, value) VALUES ('%s', '%s', '%s')" % (name, setting, value))

    def rows(self, sql, database=None):
        return [list(row) for row in (database or self.window.dataDB).dbQuery(sql)]

    def load(self):
        with patch.object(selectprojectdlg, 'SelectProjectDlg', SelectProject), \
                patch.object(makeseldlg, 'MakeSelDlg', choose('First')):
            self.window.loadDeployment(self.deploymentPath)
        self.assertFalse(self.window.noLoad)

    def profiles(self, action):
        '''Settings, with action(dialog) done while the profile window is open.'''
        failures = []

        def run(dialog):
            try:
                action(dialog)
            except Exception as error:  # an exception in a slot would only be printed
                failures.append(error)
                dialog.close()
            return dialog.result()
        with patch.object(profilesetupdlg.ProfileSetupDlg, 'exec', run):
            self.window.actionProfiles.trigger()
        if failures:
            raise failures[0]

    def measure(self):
        self.window.selectSpeciesByKey(1)
        for right, x, y in ((False, 100, 60), (True, 90, 60), (False, 160, 60), (True, 150, 60)):
            self.click(right=right, shift=True, x=x, y=y)
        return float(self.rows('SELECT length FROM lines ORDER BY rowid DESC LIMIT 1')[0][0])

    def storedProfiles(self):
        return self.rows('SELECT profile FROM deployment')

    def test_recording_goes_on_in_the_next_deployment_without_data_of_the_last_frame_shown(self):
        window = self.window
        db = window.appDB
        db.dbExec("INSERT INTO FRAME_METADATA_SETUP VALUES('NoMetadata','Reef','Biota','','CheckBox',1)")
        db.dbExec("UPDATE PROFILE_SETTINGS SET value='Yes' WHERE setting='CollectMetadata'")
        self.load()
        window.recordBtn.trigger()
        window.goToIndex(2)
        window.metadataCheckBoxes[0].setChecked(True)
        comment = window.frameCommentDlg
        comment.setAttribute(Qt.WA_DontShowOnScreen)
        comment.show()
        self.load()
        self.assertTrue(comment.isHidden())
        self.assertEqual(window.frameText(), '0')
        window.goToIndex(1)
        self.assertEqual(self.rows("SELECT frame_number, metadata_value FROM FRAME_METADATA ORDER BY frame_number"),
                         [['0', 'Unchecked'], ['2', 'Checked']])

    def test_a_shorter_deployment_opened_while_recording_reads_only_its_first_frame(self):
        window = self.window
        db = window.appDB
        db.dbExec("INSERT INTO FRAME_METADATA_SETUP VALUES('NoMetadata','Reef','Biota','','CheckBox',1)")
        db.dbExec("UPDATE PROFILE_SETTINGS SET value='Yes' WHERE setting='CollectMetadata'")
        longer = self.deploymentPath
        shorter = longer[:-1] + 'E'
        for side in ('left', 'right'):
            os.makedirs(shorter + '/' + side)
            for number in range(2):
                cv2.imwrite(shorter + '/' + side + '/img_%03d.jpg' % number, np.zeros((200, 300, 3), np.uint8))
        self.deploymentPath = shorter
        self.load()
        window.recordBtn.trigger()
        window.goToIndex(1)
        window.metadataCheckBoxes[0].setChecked(True)
        self.deploymentPath = longer
        self.load()
        window.goToIndex(2)
        self.deploymentPath = shorter
        self.load()
        self.assertFalse(window.metadataCheckBoxes[0].isChecked())
        window.goToIndex(1)
        self.assertEqual(self.rows("SELECT frame_number, metadata_value FROM FRAME_METADATA ORDER BY frame_number"),
                         [['0', 'Unchecked'], ['1', 'Checked']])

    def test_a_bad_line_on_the_first_frame_is_dropped_when_opened_while_recording(self):
        window = self.window
        first = self.deploymentPath
        other = first[:-1] + 'E'
        shutil.copytree(first, other)
        self.deploymentPath = other
        self.load()
        window.dataDB.dbExec("INSERT INTO targets (deployment_ID, frame_number, target_number, species_group) "
                             "VALUES ('E', 0, 1, 'Fish')")
        window.dataDB.dbExec("INSERT INTO lines (deployment_ID, frame_number, target_number, line_label, LX1, LY1, LX2, LY2, "
                             "RX1, RY1, RX2, RY2) VALUES ('E', 0, 1, 'length', 5, 5, 5, 5, 5, 5, 5, 5)")
        self.deploymentPath = first
        self.load()
        window.recordBtn.trigger()
        self.deploymentPath = other
        self.load()
        self.assertEqual(self.rows('SELECT COUNT(*) FROM lines'), [['0']])

    def test_a_grid_that_is_not_persistent_is_off_after_a_reload(self):
        window = self.window
        window.gridSetup.update(GridSize='2x2', PersistentGrid=False, RandomizeCell=False)
        self.load()
        window.recordBtn.trigger()
        window.gridCheck.setChecked(True)
        window.reloadDeployment('First')
        self.assertTrue(window.recordBtn.isChecked())
        self.assertFalse(window.gridCheck.isChecked())

    def test_the_habitat_panel_opens_as_high_as_its_fields_and_keeps_the_height_given(self):
        window = self.window
        for number in range(5):
            window.appDB.dbExec("INSERT INTO FRAME_METADATA_SETUP VALUES('NoMetadata','Field%d','','','LineEdit',%d)" % (number, number))
        window.appDB.dbExec("UPDATE PROFILE_SETTINGS SET value='Yes' WHERE setting='CollectMetadata'")
        window.resize(1366, 700)
        window.show()
        self.load()
        dock = window.metadataDockWidget

        def shown():
            window.recordBtn.trigger()
            QApplication.processEvents()
        shown()
        scroll = dock.widget()
        self.assertGreaterEqual(scroll.viewport().height(), scroll.widget().sizeHint().height())
        window.resizeDocks([dock, window.speciesDockWidget], [120, 500], Qt.Vertical)
        QApplication.processEvents()
        given = dock.height()
        shown()  # off
        shown()
        self.assertEqual(dock.height(), given)
        # a deployment that is opened while recording gets the height of its fields too
        self.load()
        QApplication.processEvents()
        self.assertGreaterEqual(scroll.viewport().height(), scroll.widget().sizeHint().height())

    def test_new_profile_is_empty_and_does_not_overwrite_the_loaded_one(self):
        self.load()
        seen = []

        def create(dialog):
            dialog.newProfileBtn.click()
            warned = self.fixture.warning.call_count
            seen.extend([dialog.leftCamPathEdit.text(), dialog.imageTypeEdit.text()])
            for name in ('', 'First'):
                dialog.profileNameEdit.setText(name)
                dialog.saveBtn.click()
            seen.append(self.fixture.warning.call_count - warned)
            dialog.profileNameEdit.setText("Cala d'Oro")
            dialog.profileDescriptionEdit.setText("Diver's")
            dialog.calFilePathEdit.setText('B.npz')
            dialog.saveBtn.click()
        self.profiles(create)
        self.assertEqual(seen, ['', '', 2])
        self.assertEqual(self.rows('SELECT profile, description FROM PROFILES ORDER BY profile', self.window.appDB),
                         [["Cala d'Oro", "Diver's"], ['First', '']])
        self.assertEqual(self.rows("SELECT value FROM PROFILE_SETTINGS WHERE profile='First' AND setting='CalibrationFileName'", self.window.appDB),
                         [['A.npz']])
        self.profiles(lambda dialog: (dialog.profileDescriptionEdit.setText('changed'), dialog.saveBtn.click()))
        self.assertEqual(self.rows("SELECT description FROM PROFILES WHERE profile='First'", self.window.appDB), [['changed']])

    def test_escape_enter_and_a_failed_save_change_nothing(self):
        self.load()
        self.window.appDB.dbExec("UPDATE PROFILE_SETTINGS SET value='' WHERE setting='FrameNumberIndices'")

        opened = []

        def escape(dialog):
            opened.append(True)
            dialog.setAttribute(Qt.WA_DontShowOnScreen)
            dialog.show()  # only a shown dialog has a button that Enter presses
            enter = QKeyEvent(QEvent.KeyPress, Qt.Key_Return, Qt.NoModifier)
            QApplication.sendEvent(dialog.leftCamPathEdit, enter)
            self.assertEqual(dialog.leftCamPathEdit.text(), 'left')
            dialog.newSpcCollectionBtn.click()
            self.window.appDB.dbExec("DELETE FROM PROFILE_SETTINGS")
            QApplication.sendEvent(dialog, QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
        self.profiles(escape)
        self.assertEqual(opened, [True])
        count = 'SELECT COUNT(*) FROM PROFILE_SETTINGS'
        self.assertEqual(self.rows(count, self.window.appDB), [[str(len(SETTINGS))]])

        def fail(dialog):
            dialog.saveData = lambda: (self.window.appDB.dbExec("DELETE FROM PROFILE_SETTINGS"), self.window.appDB.dbExec('nonsense'))
            with patch.object(dialog, 'showError') as shown:
                dialog.reloadBtn.click()
                shown.assert_called_once()
            self.assertFalse(dialog.reloadFlag)
        self.profiles(fail)
        self.assertEqual(self.rows(count, self.window.appDB), [[str(len(SETTINGS))]])

    def test_save_creates_the_collection_and_the_group_that_were_typed(self):
        db = self.window.appDB
        opened = []

        def create(dialog):
            dialog.newSpcCollectionBtn.click()
            dialog.newMetadataGroupBtn.click()
            warned = self.fixture.warning.call_count
            dialog.metadataGroupEdit.setText('Reef')
            for name in ('', 'C'):  # none, and one that there is already
                dialog.spcCollectionNameEdit.setText(name)
                dialog.saveBtn.click()
                dialog.reloadBtn.click()
            opened.append((self.fixture.warning.call_count - warned, dialog.commited))
            dialog.spcCollectionNameEdit.setText("Diver's fish")
            dialog.spcCollectionDescEdit.setPlainText('typed only')
            dialog.saveBtn.click()
        self.profiles(create)
        self.assertEqual(opened, [(4, False)])
        self.assertEqual(self.rows('SELECT species_collection, description FROM SPECIES_COLLECTIONS ORDER BY 1', db),
                         [['C', ''], ["Diver's fish", 'typed only']])
        self.assertEqual(self.rows("SELECT metadata_group FROM METADATA_GROUPS WHERE metadata_group='Reef'", db), [['Reef']])

    def test_reload_uses_the_edited_calibration(self):
        self.load()
        self.window.recordBtn.trigger()
        before = self.measure()
        with patch.object(self.window, 'askRecompute', return_value=True) as question:
            self.profiles(lambda dialog: (dialog.calFilePathEdit.setText('B.npz'), dialog.reloadBtn.click()))
        self.assertEqual(question.call_args.args[0], 'B.npz')
        recomputed = float(self.rows('SELECT length FROM lines')[0][0])
        self.assertAlmostEqual(recomputed, 2 * before, places=3)
        self.assertAlmostEqual(self.measure(), 2 * before, places=3)

    def test_reload_with_another_profile_keeps_frame_record_and_comment(self):
        self.addProfile('Second', CalibrationFileName='B.npz')
        self.load()
        window = self.window
        window.goToIndex(2)
        window.recordBtn.trigger()
        window.frameCommentDlg.commentBox.setPlainText('typed before the reload')

        def pick(dialog):
            with patch.object(makeseldlg, 'MakeSelDlg', choose('Second')):
                dialog.selectProfileBtn.click()
            dialog.reloadBtn.click()
        self.profiles(pick)
        self.assertEqual((window.activeProfile, window.frameText(), window.recordBtn.isChecked()), ('Second', '2', True))
        self.assertEqual(self.storedProfiles(), [['Second']])
        self.assertEqual(self.rows('SELECT frame_number, comment FROM frames'), [['2', 'typed before the reload']])
        window.closeDeployment()
        with patch.object(selectprojectdlg, 'SelectProjectDlg', SelectProject), \
                patch.object(makeseldlg, 'MakeSelDlg', side_effect=AssertionError('asked for a profile')):
            window.loadDeployment(self.deploymentPath)
        self.assertEqual(window.activeProfile, 'Second')

    def test_reload_that_cannot_be_done_keeps_the_stored_profile(self):
        self.load()
        window = self.window
        self.profiles(lambda dialog: (dialog.leftCamPathEdit.setText('nowhere'), dialog.reloadBtn.click()))
        self.assertFalse(window.noLoad)
        self.assertEqual(window.settings['LeftCameraImagePath'], 'left')
        # a profile that can't be loaded at all: opening drops the stored row, which has to come back
        self.addProfile('Broken')
        window.appDB.dbExec("DELETE FROM PROFILE_SETTINGS WHERE profile='Broken' AND setting='CollectMetadata'")
        window.reloadDeployment('Broken')
        self.assertTrue(window.noLoad)
        self.assertIn('CollectMetadata', self.errors.pop())
        database = main.dbConnection.dbConnection(self.deploymentPath + '/data/P_D.db', '', '', label='check', driver='QSQLITE')
        database.dbOpen()
        self.assertEqual(self.rows('SELECT profile FROM deployment', database), [['First']])
        database.dbClose()


if __name__ == '__main__':
    unittest.main()
