"""Open a deployment folder: legacy database file, first choice of profile, leftovers of the previous deployment."""
import os
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

from PySide6.QtCore import QDir, QRect

import test_annotation_undo as annotation_fixture
import test_project_setup as setup
from dialogs.dataviewdlg import DataViewDlg


class DeploymentOpenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        annotation_fixture.AnnotationUndoTests.setUpClass()

    def setUp(self):
        annotation_fixture.AnnotationUndoTests.setUp(self)
        self.folder = tempfile.mkdtemp().replace(os.sep, '/')
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(setup.ROOT / 'application')
        window = self.window
        window.dataDB.dbClose()
        window.dataDB = None
        window.dataPath = self.folder + '/data/'
        window.deploymentPath = self.folder
        window.baseDir = str(setup.ROOT / 'application')
        window.projectDict = {'species_collection': 'Fish', 'metadata_group': 'Fish'}
        self.file = window.dataPath + window.activeProject + '_' + window.deployment + '.db'

    def tearDown(self):
        self.window.releaseLock()
        if self.window.dataDB is None:
            self.window.dataDB = annotation_fixture.dbConnection(':memory:', '', '', label='teardown', driver='QSQLITE')
        annotation_fixture.AnnotationUndoTests.tearDown(self)

    def makeDatabase(self):
        os.mkdir(self.window.dataPath)
        with closing(sqlite3.connect(self.file)) as conn, conn:
            conn.executescript((setup.ROOT / 'application/schema/Project.db.sql').read_text())

    def open(self, loadProfile=True, setupDeployment=True):
        with patch.object(self.window, 'loadProfile', return_value=loadProfile), \
                patch.object(self.window, 'setupDeployment', return_value=setupDeployment):
            opened = self.window.openDeployment('Stereo', True)
        return opened

    def rows(self, sql):
        with closing(sqlite3.connect(self.file)) as conn:
            return conn.execute(sql).fetchall()

    def test_data_window_closes_with_its_deployment(self):
        window = self.window
        self.makeDatabase()
        self.assertTrue(self.open())
        # setupDeployment, stubbed here, makes the Data window
        window.datadlg = dialog = DataViewDlg(window)
        with patch.object(window, 'writeFrameData'), patch.object(window, 'writeDatatoCSV'):
            window.closeDeployment()
        self.assertIsNone(window.datadlg)
        self.assertEqual(dialog.targetModel.rowCount(), 0)

    def test_legacy_database_in_use_is_neither_renamed_nor_replaced(self):
        os.mkdir(self.window.dataPath)
        legacy = self.window.dataPath + self.window.deployment + '.db'
        with open(legacy, 'wb') as f:
            f.write(b'measurements')
        with open(legacy, 'rb'):
            self.assertFalse(self.open())
        self.assertEqual(os.listdir(self.window.dataPath), [os.path.basename(legacy)])
        self.assertIn(legacy, self.fixture.warning.call_args.args[2])

    def test_a_profile_that_can_not_be_loaded_leaves_an_old_database_as_it_is(self):
        os.mkdir(self.window.dataPath)
        legacy = self.window.dataPath + self.window.deployment + '.db'
        with closing(sqlite3.connect(legacy)) as conn, conn:
            conn.execute('CREATE TABLE targets (deployment_id, frame_number, target_number, lx, ly)')
        with open(legacy, 'rb') as f:
            stored = f.read()
        self.assertFalse(self.open(loadProfile=False))
        # with its name, not upgraded, without a copy or a lock beside it
        self.assertEqual(os.listdir(self.window.dataPath), [os.path.basename(legacy)])
        with open(legacy, 'rb') as f:
            self.assertEqual(f.read(), stored)

    def test_profile_is_remembered_only_when_the_deployment_could_be_set_up(self):
        self.makeDatabase()
        self.assertFalse(self.open(setupDeployment=False))
        self.assertEqual(self.rows('SELECT profile FROM deployment'), [])
        self.window.dataDB.dbClose()
        self.assertTrue(self.open())
        self.assertEqual(self.rows('SELECT profile FROM deployment'), [('Stereo',)])

    def test_adjustments_and_mask_of_the_previous_deployment_are_dropped(self):
        window = self.window
        views = (window.gvLeft, window.gvRight)
        neutral = window.gvLeft.image.getParameters()
        for view in views:
            view.image.setParameters(dict(neutral, BrightnessContrastEnabled=True, Brightness=80))
            view.setSubsampleRect(QRect(0, 0, 10, 10))
        window.sourcePath = QDir(self.folder)
        window.settings = dict(LeftCameraImagePath='left', RightCameraImagePath='right', ImageFileType='mp4')
        window.doMask = False
        window.loadEnhancements()
        window.setupDeployment()  # stops at the missing videos, after the images are set up
        self.errors.clear()
        for view in views:
            self.assertEqual(view.image.getParameters(), neutral)
            self.assertIsNone(view.image.subsampleIdx)


if __name__ == '__main__':
    unittest.main()
