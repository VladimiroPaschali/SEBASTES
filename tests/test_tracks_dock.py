"""The Fish tracks panel: the list of the fish, the boxes on the left image and the Draw mode."""
import unittest
from unittest.mock import patch

import test_annotation_undo as annotation_fixture
import numpy as np
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import targetlinks
import tracksdock


class TracksFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        annotation_fixture.AnnotationUndoTests.setUpClass()

    tearDown = annotation_fixture.AnnotationUndoTests.tearDown

    def setUp(self):
        annotation_fixture.AnnotationUndoTests.setUp(self)
        window = self.window
        window.recordBtn.setChecked(False)
        window.leftImageFrames = list(range(10))
        window.imageSlider.setMaximum(9)
        window.sampleRateEdit.setText('3')
        patch.object(window, 'readImage', return_value='test-image').start()
        window.speciesList = ['Fish', 'Other fish']
        window.spcColors = [[255, 0, 0], [0, 255, 0]]
        window.spcButtons[1].setText('Other fish')
        window.spcButtons[1].setStyleSheet('background-color: rgb(0, 255, 0);')
        window.spcButtons[0].setChecked(False)
        window.showSpeciesButtons(2)
        window.showViews()
        window.resize(1400, 900)
        window.show()
        window.activateWindow()
        self.dock = window.tracksDock
        self.open(window.deployment)
        self.dock.show()
        QApplication.processEvents()

    def open(self, deployment):
        self.dock.setDeployment(self.window.dataDB.db, self.window.activeProject, deployment, (300, 200), 10.0)

    def rows(self, column=0):
        proxy = self.dock.proxy
        return [proxy.index(row, column).data() for row in range(proxy.rowCount())]

    def cell(self, row, column):
        return self.dock.proxy.index(row, column)

    def stored(self, sql):
        return [tuple(row) if len(row) > 1 else row[0] for row in self.window.dataDB.dbQuery(sql)]

    def boxes(self, number=1):
        return {int(row[0]): tuple(float(value) for value in row[1:]) for row in self.window.dataDB.dbQuery(
            f'SELECT frame_number,x1,y1,x2,y2 FROM track_keyframes WHERE track_id={number}')}

    def add(self, frame, box, species=''):
        track = self.dock.store.add(frame, box, species)
        self.dock.refresh()
        return track


class PanelTests(TracksFixture):
    def test_list_sorts_edits_and_follows_its_menu(self):
        window, dock = self.window, self.dock
        late = self.add(4, (100, 50, 160, 90), 'Fish')
        first = self.add(1, (20, 20, 80, 60))
        dock.store.close(first, 5)
        dock.refresh()
        self.assertEqual(self.rows(), [first.name, late.name])
        self.assertEqual(self.rows(tracksdock.SPECIES), ['not identified', 'Fish'])
        self.assertEqual(self.rows(tracksdock.LEAVES), [5, 'open'])
        self.assertEqual(dock.countLabel.text(), '2 fish, 1 still open')

        window.dataDB.dbExec("INSERT INTO lines (project,deployment_id,frame_number,target_number,line_label,name) "
                             f"VALUES ('p','Diver''s deployment',1,0,'length','{first.name}')")
        dock.proxy.setData(self.cell(0, tracksdock.NAME), 'Old one')
        dock.proxy.setData(self.cell(0, tracksdock.COMMENT), "Diver's note")
        self.assertEqual(self.stored('SELECT fish_name,comment FROM tracks WHERE track_id=2'), [('Old one', "Diver's note")])
        self.assertEqual(self.stored('SELECT name FROM lines'), ['Old one'])
        dock.proxy.setData(self.cell(1, tracksdock.NAME), 'Old one')
        self.assertIn('already', window.statusBar.currentMessage())
        self.assertEqual(self.rows(), ['Old one', late.name])

        menu = {action.text(): action for action in dock.rowMenu(late.id).actions()}
        menu['Species uncertain'].trigger()
        self.assertEqual(self.rows(tracksdock.SPECIES)[1], 'Fish ?')
        window.imageSlider.setValue(6)
        menu = {action.text(): action for action in dock.rowMenu(late.id).actions()}
        menu['Leaves here'].trigger()
        self.assertEqual(self.stored('SELECT closed FROM tracks WHERE track_id=1'), ['1'])
        {action.text(): action for action in dock.rowMenu(late.id).actions()}['Reopen'].trigger()
        self.assertEqual(self.stored('SELECT closed FROM tracks WHERE track_id=1'), ['0'])
        {action.text(): action for action in dock.rowMenu(late.id).actions()}['Delete fish'].trigger()
        self.assertEqual(self.rows(), ['Old one'])
        self.assertIsNone(dock.selected)

    def test_clicks_on_rows_move_through_the_video(self):
        window, dock = self.window, self.dock
        track = self.add(6, (20, 20, 80, 60))
        QApplication.processEvents()

        def click(column, part=0.5):
            rect = dock.table.visualRect(self.cell(0, column))
            QTest.mouseClick(dock.table.viewport(), Qt.LeftButton, pos=QPoint(
                rect.left() + 6 + int((rect.width() - 12) * part), rect.center().y()))

        click(tracksdock.ENTERS)
        self.assertEqual((dock.selected, window.frameText()), (track.id, '6'))
        click(tracksdock.TRACK, 1.0)
        self.assertEqual(window.frameText(), '9')
        click(tracksdock.ENTERS)
        self.assertEqual(window.frameText(), '9')
        dock.onlyAction.setChecked(True)
        window.changeFrame(2)
        self.assertEqual(self.rows(), [])
        window.changeFrame(7)
        self.assertEqual(self.rows(), [track.name])

    def test_the_panel_is_read_only_while_recording(self):
        window, dock = self.window, self.dock
        self.add(0, (20, 20, 80, 60))
        window.recordBtn.trigger()
        self.assertFalse(dock.proxy.flags(self.cell(0, tracksdock.NAME)) & Qt.ItemIsEditable)
        menu = {action.text(): action for action in dock.rowMenu(1).actions()}
        self.assertFalse(menu['Delete fish'].isEnabled())
        self.assertFalse(dock.importAction.isEnabled())
        window.recordBtn.trigger()
        self.assertTrue(dock.importAction.isEnabled())

    def test_the_tracks_table_is_made_only_by_a_change_and_each_deployment_has_its_own(self):
        window, dock = self.window, self.dock
        dock.close()
        window.recordBtn.trigger()
        window.dtString = ''
        window.changeFrame(1)
        window.recordBtn.trigger()
        self.assertFalse(targetlinks.has_tracks(window.dataDB.db))
        dock.show()
        self.add(0, (20, 20, 80, 60))
        dock.setDeployment(None)
        self.assertEqual(self.rows(), [])
        self.open('Another deployment')
        self.assertEqual(self.rows(), [])
        self.assertFalse(dock.isHidden())
        dock.close()
        dock.setDeployment(None)
        self.open(window.deployment)
        self.assertTrue(dock.isHidden())
        self.assertEqual(self.rows(), ['Fish 1'])
        self.assertEqual(dock.toggleViewAction().text(), 'Fish Tracks')


if __name__ == '__main__':
    unittest.main()
