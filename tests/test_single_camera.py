"""A profile with an empty right camera folder is a deployment with one camera."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import test_annotation_undo as fixture
import cv2
import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
import MainWindow as main
from dbConnection import dbConnection


class SingleCameraTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.AnnotationUndoTests.setUpClass()

    setUp = fixture.AnnotationUndoTests.setUp
    tearDown = fixture.AnnotationUndoTests.tearDown

    def test_one_camera_counts_and_the_next_deployment_has_both_again(self):
        window = self.window
        window.recordBtn.setChecked(False)
        window.show()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            data = Path(folder, window.deployment, 'data')
            data.mkdir(parents=True)
            for side in ('left', 'right'):
                Path(folder, window.deployment, side).mkdir()
                video = cv2.VideoWriter(str(Path(folder, window.deployment, side, 'a.mp4')),
                                        cv2.VideoWriter_fourcc(*'mp4v'), 10, (320, 240))
                for _ in range(3):
                    video.write(np.zeros((240, 320, 3), np.uint8))
                video.release()
            window.sourcePath = SimpleNamespace(path=lambda: folder)
            window.deploymentPath = folder + '/' + window.deployment
            window.dataPath = str(data) + '/'
            database = str(data / (window.activeProject + '_' + window.deployment + '.db'))
            schema = (fixture.setup.ROOT / 'application/schema/Project.db.sql').read_text()
            window.doMask = False

            def openDeployment(rightFolder):
                if window.dataDB:
                    window.dataDB.dbClose()
                window.dataDB = dbConnection(database, '', '', label=database + rightFolder, driver='QSQLITE')
                window.dataDB.dbOpen()
                if not rightFolder:
                    for statement in schema.split(';'):
                        if statement.strip():
                            window.dataDB.dbExec(statement)
                #  a profile for one camera is often a copy of one for two, with its calibration still in it
                window.settings = {'LeftCameraImagePath': 'left', 'RightCameraImagePath': rightFolder, 'ImageFileType': 'mp4',
                                   'CalibrationFileName': '' if rightFolder else 'two cameras.npz', 'CollectMetadata': 'No'}
                self.assertTrue(window.setupDeployment(), self.errors)
                self.fixture.app.processEvents()

            def click(modifier, x=160):
                view = window.gvLeft
                #  the window asks the real keyboard for Shift
                with patch.object(main.QGuiApplication, 'queryKeyboardModifiers', return_value=modifier):
                    QTest.mouseClick(view.viewport(), Qt.LeftButton, modifier, view.mapFromScene(QPointF(x, 120)))

            window.stereoOnlyCheckBox.setChecked(True)
            openDeployment('')
            self.assertTrue(window.frameRight.isHidden())
            self.assertFalse(window.stereoRadio.isEnabled() or window.monoRadio.isEnabled())
            self.assertTrue(window.calibrationChip.isHidden())
            self.assertFalse(window.actionCalibration.isEnabled())
            window.changeFrame(1)
            window.recordBtn.trigger()
            self.assertFalse(window.measureBtn.isEnabled())
            window.spcButtons[0].setChecked(True)
            #  left ticked by a deployment with two cameras
            self.assertFalse(window.stereoOnlyCheckBox.isChecked())
            click(Qt.NoModifier)
            #  there is nothing to measure in: a stereo click is refused, also with Auto Match ticked
            window.computeMatchBox.setChecked(True)
            click(Qt.ShiftModifier, 60)
            self.assertIn('two cameras', self.fixture.warning.call_args.args[2])
            self.assertEqual([row for row in window.dataDB.dbQuery('SELECT RX, frame_number FROM points')
                              if row[0] not in (None, '')], [])
            self.assertEqual([list(row) for row in window.dataDB.dbQuery('SELECT RX FROM points WHERE RX IS NOT NULL')], [])
            self.assertEqual(len(list(window.dataDB.dbQuery('SELECT target_number FROM points'))), 1)
            window.closeDeployment()
            self.assertTrue((data / (database[:-3] + '_targets.csv')).exists())

            window.recordBtn.setChecked(False)
            openDeployment('right')
            self.assertFalse(window.frameRight.isHidden())
            self.assertTrue(window.stereoRadio.isChecked() and window.stereoRadio.isEnabled()
                            and window.monoRadio.isEnabled())
            self.assertEqual(window.calibrationChip.text(), 'No calibration')
            self.assertTrue(window.actionCalibration.isEnabled() and not window.calibrationChip.isHidden())
            window.closeDeployment()
            self.assertEqual(self.errors, [])
            #  for tearDown
            window.dataDB = dbConnection(':memory:', '', '', label=database, driver='QSQLITE')
            window.dataDB.dbOpen()


if __name__ == '__main__':
    unittest.main()
