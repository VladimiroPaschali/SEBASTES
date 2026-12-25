"""The Fish tracks panel: the list of the fish, the boxes on the left image and the Draw mode."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import test_annotation_undo as annotation_fixture
import numpy as np
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QHideEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractItemView, QApplication, QFileDialog, QMessageBox, QToolButton
import targetlinks
import tracksdock
import MainWindow as main
from dbConnection import dbConnection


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

        #  the button next to the list has the menu of the selected fish, then Import
        button = dock.menuButton.menu()
        dock.select(None)
        button.aboutToShow.emit()
        self.assertNotIn('Species uncertain', [action.text() for action in button.actions()])
        dock.select(late.id)
        button.aboutToShow.emit()
        self.assertIn('Import from fish-track-gt…', [action.text() for action in button.actions()])
        menu = {action.text(): action for action in button.actions()}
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
        #  the arrows then change frame, one frame with Ctrl
        QTest.keyClick(dock.table, Qt.Key_Right, Qt.ControlModifier)
        self.assertEqual(window.frameText(), '7')
        QTest.keyClick(dock.table, Qt.Key_Left)
        self.assertEqual(window.frameText(), '6')
        click(tracksdock.TRACK, 1.0)
        self.assertEqual(window.frameText(), '9')
        click(tracksdock.ENTERS)
        self.assertEqual(window.frameText(), '9')
        #  on a long video a pixel is many frames: a click near a diamond goes to its keyframe
        window.leftImageFrames = list(range(10000))
        window.imageSlider.setMaximum(9999)
        rect = dock.table.visualRect(self.cell(0, tracksdock.TRACK)).adjusted(6, 0, -6, 0)
        QTest.mouseClick(dock.table.viewport(), Qt.LeftButton, pos=QPoint(
            rect.left() + round(rect.width() * 6 / 9999) + 4, rect.center().y()))
        self.assertEqual(window.frameText(), '6')
        window.leftImageFrames = list(range(10))
        window.imageSlider.setMaximum(9)

    def test_the_filter_hides_rows_and_keeps_the_selected_fish(self):
        window, dock = self.window, self.dock
        first = self.add(1, (20, 20, 80, 60), 'Fish')
        other = self.add(2, (100, 50, 160, 90), 'Other fish')
        dock.store.close(other, 5)
        dock.refresh()
        QTest.keyClick(window, Qt.Key_T)
        dock.select(first.id)
        dock.filterEdit.setFocus()
        #  the letters of the fish keys are typed, not obeyed
        QTest.keyClicks(dock.filterEdit, 'OTHER')
        self.assertEqual(self.rows(), [other.name])
        self.assertEqual(dock.selected, first.id)
        dock.filterEdit.setText('open')
        self.assertEqual(self.rows(), [first.name])
        QTest.keyClick(dock.filterEdit, Qt.Key_Return)
        self.assertIs(QApplication.focusWidget(), window.gvLeft)
        #  a name typed in the list that no longer passes the filter hides its row, and the list stays usable
        dock.filterEdit.setText('Fish 1')
        dock.table.setFocus()
        dock.table.setCurrentIndex(self.cell(0, tracksdock.NAME))
        QTest.keyClick(dock.table, Qt.Key_F2)
        editor = QApplication.focusWidget()
        editor.setText('Old one')
        QTest.keyClick(editor, Qt.Key_Return)
        QApplication.processEvents()
        self.assertEqual(self.rows(), [other.name])
        self.assertEqual(self.stored('SELECT fish_name FROM tracks ORDER BY track_id'), ['Old one', other.name])
        #  so does a species button, which leaves a cell editor open: what is typed there is kept
        dock.filterEdit.setText('other')
        dock.table.setFocus()
        dock.table.setCurrentIndex(self.cell(0, tracksdock.COMMENT))
        QTest.keyClick(dock.table, Qt.Key_F2)
        QApplication.focusWidget().setText('typed')
        QTest.qWait(300)  # a quicker click opens the species list
        QTest.mouseClick(window.spcButtons[0], Qt.LeftButton)
        self.assertEqual(self.stored('SELECT comment,species_group FROM tracks WHERE track_id=2'), [('typed', 'Fish')])
        self.assertEqual(self.rows(), [])
        self.assertNotEqual(dock.table.state(), QAbstractItemView.State.EditingState)
        #  and a button of the panel
        dock.filterEdit.setText('open')
        dock.table.setFocus()
        dock.table.setCurrentIndex(self.cell(0, tracksdock.COMMENT))
        QTest.keyClick(dock.table, Qt.Key_F2)
        QApplication.focusWidget().setText('gone')
        leave = next(button for button in dock.findChildren(QToolButton) if button.defaultAction() is dock.leaveAction)
        window.imageSlider.setValue(3)
        QTest.mouseClick(leave, Qt.LeftButton)
        self.assertEqual(self.stored('SELECT comment,closed FROM tracks WHERE track_id=1'), [('gone', '1')])
        self.open('Another deployment')
        self.assertEqual(dock.filterEdit.text(), '')

    def test_import_asks_before_adding(self):
        fish = {'id': 1, 'species': 'Fish', 'species_uncertain': False, 'closed': False, 'notes': '',
                'pipeline_overlay_seen': False, 'created_by': '', 'created': '',
                'keyframes': [{'frame': 1, 'box': [10, 20, 30, 40]}]}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'site.json')
            path.write_text(json.dumps({'video': 'site.mp4', 'frame_size': [300, 200], 'n_frames': 10,
                                        'fish': [fish]}))
            asked = []

            def answer(text):
                def exec_(box):
                    asked.append((box.text(), box.defaultButton().text()))
                    next(button for button in box.buttons() if button.text() == text).click()
                return patch.object(QMessageBox, 'exec', exec_)

            with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(path), '')):
                with answer('Cancel'):
                    self.dock.importAction.trigger()
                self.assertFalse(targetlinks.has_tracks(self.window.dataDB.db))
                with answer('Import'):
                    self.dock.importAction.trigger()
        self.assertEqual(self.rows(), ['Fish 1'])
        self.assertIn('site.mp4', asked[0][0])
        self.assertIn('Cancel', asked[0][1])
        self.assertEqual(self.errors, [])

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


class MeasurementTests(TracksFixture):
    def line(self, frame, target, x, name='', label='length'):
        self.window.dataDB.dbExec('INSERT INTO lines (project,deployment_id,frame_number,target_number,line_label,name,'
            "lx1,ly1,lx2,ly2,rx1,ry1,rx2,ry2) VALUES ('p','Diver''s deployment',"
            f"{frame},{target},'{label}','{name}',{x - 10},40,{x + 10},40,{x - 10},40,{x + 10},40)")

    def test_a_measurement_in_the_box_of_a_track_is_offered_its_name(self):
        window = self.window
        self.dock.close()
        self.add(0, (20, 20, 80, 60))
        self.line(0, 0, 50)
        self.assertEqual(window.defaultMeasurementName(0, 'length'), 'Fish 1')
        self.line(0, 1, 60, 'Fish 1')
        self.assertNotEqual(window.defaultMeasurementName(0, 'length'), 'Fish 1')
        self.line(1, 0, 200)
        window.imageSlider.setValue(1)
        self.assertNotEqual(window.defaultMeasurementName(0, 'length'), 'Fish 1')

    def test_a_track_without_species_takes_that_of_its_measurement(self):
        window, dock = self.window, self.dock
        window.dataDB.dbExec('INSERT INTO targets (project,deployment_id,frame_number,target_number,species_group) '
                             "VALUES ('p','Diver''s deployment',0,0,'Fish'),('p','Diver''s deployment',0,1,'SceneRange')")
        #  a box drawn on a measured fish
        self.line(0, 0, 50, 'Seen')
        self.add(0, (20, 20, 80, 60))
        #  a measurement that is named after a track, while recording
        self.add(0, (150, 20, 220, 60))
        self.add(0, (230, 20, 290, 60))
        window.recordBtn.trigger()
        for target, x, name in ((0, 180, 'Fish 1'), (1, 260, 'Fish 2')):
            window.dataDB.dbExec(f'DELETE FROM lines WHERE target_number={target}')
            self.line(0, target, x)
            with patch.object(main.QInputDialog, 'getText', return_value=(name, True)):
                main.SEBASTES.nameMeasurement(window, target, 'length')
        self.assertEqual(self.stored('SELECT fish_name,species_group FROM tracks ORDER BY track_id'),
                         [('Seen', 'Fish'), ('Fish 1', 'Fish'), ('Fish 2', '')])
        self.assertEqual(self.rows(tracksdock.SPECIES), ['Fish', 'Fish', 'not identified'])
        #  a fish that has an identity already: its other measurements share the name
        self.add(0, (20, 100, 80, 140))
        window.dataDB.dbExec('INSERT INTO targets (project,deployment_id,frame_number,target_number,species_group,'
                             "fish_name) VALUES ('p','Diver''s deployment',0,2,'Fish','Fish 3')")
        self.line(0, 2, 50)
        main.SEBASTES.nameMeasurement(window, 2, 'length')
        self.assertEqual(self.stored('SELECT species_group FROM tracks WHERE track_id=4'), ['Fish'])
        #  one undo step each, which leaves the names
        window.recordBtn.trigger()
        QTest.keyClick(window, Qt.Key_T)
        QTest.keyClick(window.gvLeft, Qt.Key_Z, Qt.ControlModifier)
        self.assertEqual(self.stored('SELECT fish_name,species_group FROM tracks WHERE track_id=4'), [('Fish 3', '')])
        QTest.keyClick(window.gvLeft, Qt.Key_Y, Qt.ControlModifier)
        self.assertEqual(self.stored('SELECT species_group FROM tracks WHERE track_id=4'), ['Fish'])
        self.assertEqual(self.errors, [])

    def test_the_id_typed_for_another_measurement_of_a_fish_reaches_its_track(self):
        self.add(0, (20, 20, 80, 60))
        self.line(0, 0, 50, 'Fish 1')
        self.line(0, 0, 50, label='width')
        with patch.object(main.QInputDialog, 'getText', return_value=('Old one', True)):
            main.SEBASTES.nameMeasurement(self.window, 0, 'width')
        self.assertEqual(self.stored('SELECT name FROM lines'), ['Old one', 'Old one'])
        self.assertEqual(self.stored('SELECT fish_name FROM tracks'), ['Old one'])
        self.assertEqual(self.rows(), ['Old one'])

    def test_the_id_typed_for_a_measurement_made_again_reaches_the_track(self):
        window = self.window
        self.add(0, (20, 20, 80, 60))
        self.add(0, (120, 20, 180, 60))
        self.line(0, 0, 50, 'Fish 1')

        def measure_again(typed, offered):
            window.deleteLine(0, 'length')
            self.line(0, 0, 50)
            with patch.object(main.QInputDialog, 'getText', return_value=(typed, True)) as question:
                main.SEBASTES.nameMeasurement(window, 0, 'length')
            self.assertEqual(question.call_args.args[-1], offered)
            self.assertEqual(self.stored('SELECT name FROM lines WHERE frame_number=0'), [typed])

        measure_again('Old one', 'Fish 1')
        self.assertEqual(self.stored('SELECT fish_name FROM tracks ORDER BY track_id'), ['Old one', 'Fish 2'])
        self.assertEqual(self.rows(), ['Old one', 'Fish 2'])
        #  the ID stays on the track while another measurement has it
        self.line(1, 0, 50, 'Old one')
        measure_again('New one', 'Old one')
        self.assertEqual(self.stored('SELECT fish_name FROM tracks ORDER BY track_id'), ['Old one', 'Fish 2'])

    def test_a_rename_in_the_measurements_panel_reaches_the_track(self):
        window, dock = self.window, self.dock
        self.add(0, (20, 20, 80, 60))
        self.line(0, 0, 50, 'Fish 1')
        window.measurementsDock.refresh()
        window.measurementsDock.table.item(0, 0).setText('Old one')
        self.assertEqual(self.stored('SELECT fish_name FROM tracks'), ['Old one'])
        self.assertEqual(self.rows(), ['Old one'])
        #  and a rename in the list reaches the chip of the measurement
        window.dataDB.dbExec('INSERT INTO targets (project,deployment_id,frame_number,target_number) '
                             "VALUES ('p','Diver''s deployment',0,0)")
        window.showMeasureChip('Old one', 0.5, 100.0, 20.0, 0.5)
        window.chipLine = ((0, 0), (0.5, 100.0, 20.0, 0.5))
        dock.proxy.setData(self.cell(0, tracksdock.NAME), 'New one')
        self.assertIn('New one', window.measureChip.text())


class ClosingTests(TracksFixture):
    def test_closing_writes_the_track_files_and_without_tracks_nothing_of_them(self):
        window, dock = self.window, self.dock
        window.frameCommentDlg.commentBox = SimpleNamespace(toPlainText=lambda: '')
        window.dtString = ''
        dock.close()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            data = Path(folder, window.deployment, 'data')
            data.mkdir(parents=True)
            window.sourcePath = SimpleNamespace(path=lambda: folder)
            window.dataPath = str(data) + '/'
            name = window.activeProject + '_' + window.deployment
            schema = (annotation_fixture.setup.ROOT / 'application/schema/Project.db.sql').read_text()

            def open_():
                window.dataDB = dbConnection(str(data / (name + '.db')), '', '', label=name + str(id(self)) + str(len(opened)),
                                             driver='QSQLITE')
                opened.append(True)
                window.dataDB.dbOpen()
                for statement in schema.split(';'):
                    if statement.strip() and len(opened) == 1:
                        window.dataDB.dbExec(statement)
                dock.setDeployment(window.dataDB.db, window.activeProject, window.deployment, (300, 200), 10.0)

            def files():
                return sorted(path.name[len(name) + 1:] for path in data.glob('*.csv'))

            opened = []
            window.dataDB.dbClose()
            open_()
            window.recordBtn.trigger()
            window.changeFrame(1)
            window.closeDeployment()
            with sqlite3.connect(data / (name + '.db')) as connection:
                self.assertFalse(connection.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'track%'").fetchall())
                self.assertTrue(connection.execute('SELECT 1 FROM frames').fetchall())
            connection.close()
            before = files()
            self.assertEqual(len(before), 6)

            window.recordBtn.setChecked(False)
            open_()
            self.add(0, (20, 20, 80, 60))
            #  a comment that is still being typed
            dock.show()
            dock.table.setCurrentIndex(self.cell(0, tracksdock.COMMENT))
            dock.table.edit(dock.table.currentIndex())
            dock.table.indexWidget(dock.table.currentIndex()).setText('hides under the rock')
            window.closeDeployment()
            self.assertEqual(files(), sorted(before + ['fish.csv', 'keyframes.csv']))
            self.assertRegex((data / (name + '_fish.csv')).read_text(), 'hides under the rock,Fish 1')
            self.assertEqual(len((data / (name + '_keyframes.csv')).read_text().splitlines()), 2)
            self.assertEqual(self.errors, [])
            #  for tearDown
            window.dataDB = dbConnection(':memory:', '', '', label=name, driver='QSQLITE')
            window.dataDB.dbOpen()


class DrawTests(TracksFixture):
    def setUp(self):
        super().setUp()
        QTest.keyClick(self.window, Qt.Key_T)
        self.view = self.window.gvLeft
        self.assertTrue(self.dock.drawing)
        self.view.setFocus()
        QApplication.processEvents()

    def pos(self, x, y):
        return self.view.mapFromScene(QPointF(x, y))

    def click(self, x, y, modifier=Qt.NoModifier):
        QTest.mouseClick(self.view.viewport(), Qt.LeftButton, modifier, self.pos(x, y))

    def send(self, kind, x, y, button):
        viewport, pos = self.view.viewport(), QPointF(self.pos(x, y))
        QApplication.sendEvent(viewport, QMouseEvent(kind, pos, viewport.mapToGlobal(pos), button, Qt.LeftButton,
                                                     Qt.NoModifier))

    def move(self, x, y):
        #  QTest.mouseMove would move the real pointer
        self.send(QEvent.MouseMove, x, y, Qt.NoButton)

    def drag(self, start, end, modifier=Qt.NoModifier):
        QTest.mousePress(self.view.viewport(), Qt.LeftButton, modifier, self.pos(*start))
        self.move(*end)
        QTest.mouseRelease(self.view.viewport(), Qt.LeftButton, modifier, self.pos(*end))

    def key(self, key, modifier=Qt.NoModifier):
        QTest.keyClick(self.view, key, modifier)

    def assertBox(self, frame, box, number=1):
        for value, expected in zip(self.boxes(number)[frame], box):
            self.assertAlmostEqual(value, expected, delta=2)

    def test_draw_move_resize_click_and_undo(self):
        window, dock = self.window, self.dock
        self.drag((40, 40), (100, 80))
        self.assertBox(0, (40, 40, 100, 80))
        self.assertEqual(self.stored('SELECT fish_name,species_group,annotator FROM tracks'),
                         [('Fish 1', '', 'Test annotator')])
        self.assertEqual(dock.selected, 1)
        self.drag((70, 60), (90, 70))
        self.assertBox(0, (60, 50, 120, 90))
        self.drag((120, 90), (150, 110))
        self.assertBox(0, (60, 50, 150, 110))
        window.imageSlider.setValue(3)
        self.click(200, 100)
        self.assertBox(3, (155, 70, 245, 130))
        #  a move that runs into the edge keeps the size of the box
        self.drag((200, 100), (299, 100))
        self.assertBox(3, (210, 70, 300, 130))
        self.key(Qt.Key_Z, Qt.ControlModifier)
        self.assertBox(3, (155, 70, 245, 130))
        self.assertIn('Undone', window.statusBar.currentMessage())
        self.key(Qt.Key_Y, Qt.ControlModifier)
        self.assertBox(3, (210, 70, 300, 130))
        self.key(Qt.Key_X)
        self.assertEqual(list(self.boxes()), [0])
        #  too small for a fish
        self.drag((10, 150), (13, 190), Qt.ShiftModifier)
        self.assertEqual(self.stored('SELECT track_id FROM tracks'), ['1'])
        window.imageSlider.setValue(0)
        self.key(Qt.Key_Delete)
        self.assertEqual(self.stored('SELECT track_id FROM tracks'), [])

    def test_a_drag_is_dropped_by_escape_and_by_a_change_of_frame(self):
        window = self.window
        for drop in (lambda: self.key(Qt.Key_Escape), lambda: window.changeFrame(1)):
            QTest.mousePress(self.view.viewport(), Qt.LeftButton, pos=self.pos(40, 40))
            self.move(100, 80)
            drop()
            QTest.mouseRelease(self.view.viewport(), Qt.LeftButton, pos=self.pos(100, 80))
        self.assertFalse(targetlinks.has_tracks(window.dataDB.db))

    def test_a_key_that_changes_the_fish_drops_a_drag_first(self):
        self.drag((40, 40), (100, 80))
        self.drag((150, 100), (250, 160))
        for key in (Qt.Key_N, Qt.Key_E):
            self.dock.select(1)
            QTest.mousePress(self.view.viewport(), Qt.LeftButton, pos=self.pos(70, 60))
            self.move(120, 60)
            self.key(key)
            QTest.mouseRelease(self.view.viewport(), Qt.LeftButton, pos=self.pos(120, 60))
        self.assertBox(0, (40, 40, 100, 80))
        self.assertBox(0, (150, 100, 250, 160), 2)
        self.assertEqual(self.errors, [])

    def test_selecting_following_and_two_quick_clicks(self):
        window, dock = self.window, self.dock
        self.drag((40, 40), (100, 80))
        self.drag((150, 100), (250, 160))
        self.assertEqual(dock.selected, 2)
        self.click(70, 60)
        self.assertEqual(dock.selected, 1)
        self.assertEqual(list(self.boxes()), [0])
        #  Shift: the selected fish is here, also over another box; Shift+drag is always a new fish
        self.click(200, 130, Qt.ShiftModifier)
        self.assertBox(0, (170, 110, 230, 150))
        self.drag((200, 130), (290, 190), Qt.ShiftModifier)
        self.assertEqual(dock.selected, 3)
        self.key(Qt.Key_N)
        self.assertEqual(dock.selected, 1)
        self.key(Qt.Key_Escape)
        self.assertIsNone(dock.selected)
        self.click(20, 180)
        self.assertEqual(len(self.stored('SELECT * FROM track_keyframes')), 3)
        self.assertIn('drag a box', window.statusBar.currentMessage())
        self.click(160, 110)
        self.assertEqual(dock.selected, 2)
        #  next step after a click; the second quick click arrives as a double click
        self.key(Qt.Key_F)
        self.click(100, 150)
        self.assertEqual(window.frameText(), '3')
        self.send(QEvent.MouseButtonDblClick, 120, 150, Qt.LeftButton)
        QTest.mouseRelease(self.view.viewport(), Qt.LeftButton, pos=self.pos(120, 150))
        self.assertEqual(sorted(self.boxes(2)), [0, 3])
        self.assertBox(3, (70, 120, 170, 180), 2)
        self.assertEqual(window.frameText(), '6')

    def test_a_small_fish_at_a_small_zoom_can_be_moved(self):
        self.drag((100, 100), (130, 120))
        self.view.scale(0.4, 0.4)
        QApplication.processEvents()
        self.drag((115, 110), (165, 110))
        self.assertEqual(self.stored('SELECT track_id FROM tracks'), ['1'])
        box = self.boxes()[0]
        self.assertAlmostEqual(box[0], 150, delta=6)
        self.assertAlmostEqual(box[2] - box[0], 30, delta=6)

    def test_leaving_coming_back_and_the_hints(self):
        window, dock = self.window, self.dock
        window.imageSlider.setValue(2)
        self.drag((40, 40), (100, 80))
        window.changeFrame(5)
        self.key(Qt.Key_E)
        self.assertEqual(self.stored('SELECT closed FROM tracks'), ['1'])
        self.assertIsNone(dock.selected)
        self.assertIn('Fish 1 leaves at frame 5', window.statusBar.currentMessage())
        window.changeFrame(0)
        #  the fish that has just left is not selected again, or the next click would move it
        self.key(Qt.Key_B)
        self.assertEqual((dock.selected, window.frameText()), (None, '2'))
        dock.select(1)
        window.changeFrame(0)
        self.assertIn('enters at frame 2', window.statusBar.currentMessage())
        #  a timed message of the program goes away, and the hint comes back
        window.statusBar.showMessage('Last frame.', 1)
        QTest.qWait(50)
        self.assertIn('enters at frame 2', window.statusBar.currentMessage())
        window.changeFrame(9)
        self.assertIn('left at frame 5', window.statusBar.currentMessage())
        self.click(200, 100)
        #  the refusal is not overwritten by the hint at once
        self.assertIn('left at frame 5', window.statusBar.currentMessage())
        self.assertEqual(sorted(self.boxes()), [2, 5])
        window.changeFrame(5)
        self.key(Qt.Key_E)
        self.assertEqual(self.stored('SELECT closed FROM tracks'), ['0'])

    def test_no_box_is_touched_without_the_image_and_its_size(self):
        window, dock = self.window, self.dock
        self.add(0, (20, 20, 80, 60))
        self.dock.store.setBox(self.dock.store.tracks[1], 8, (100, 100, 160, 140))
        #  as when the first frame cannot be read: no image and no size
        self.view.clearViewer()
        dock.setDeployment(window.dataDB.db, window.activeProject, window.deployment, (0, 0), 10.0)
        QTest.keyClick(window, Qt.Key_T)
        dock.select(1)
        window.changeFrame(5)
        for key in (Qt.Key_E, Qt.Key_X, Qt.Key_Delete):
            self.key(key)
        self.assertIn('left camera', window.statusBar.currentMessage())
        self.assertEqual(sorted(self.boxes()), [0, 8])
        #  the size comes with the first image
        self.view.setImageFromCvImage(np.zeros((200, 300, 3), dtype=np.uint8))
        window.changeFrame(4)
        self.drag((100, 150), (180, 190), Qt.ShiftModifier)
        self.assertBox(4, (100, 150, 180, 190), 2)
        #  a later frame without image: no box is drawn, but the fish can leave
        self.view.clearViewer()
        dock.select(1)
        self.drag((150, 20), (250, 80), Qt.ShiftModifier)
        self.assertEqual(self.stored('SELECT COUNT(*) FROM tracks'), ['2'])
        self.key(Qt.Key_E)
        self.assertEqual(sorted(self.boxes()), [0, 4])
        self.assertEqual(self.errors, [])

    def test_species_buttons_and_number_keys(self):
        window, dock = self.window, self.dock
        fish, other = window.spcButtons[:2]
        self.key(Qt.Key_2)
        self.drag((40, 40), (100, 80))
        self.assertEqual(self.stored('SELECT fish_name,species_group FROM tracks'), [('Other fish 1', 'Other fish')])
        #  the key of the species the fish already has does not take it away
        for _ in range(2):
            self.key(Qt.Key_1)
            self.assertEqual(self.stored('SELECT fish_name,species_group FROM tracks'), [('Fish 1', 'Fish')])
        QTest.qWait(300)  # a quicker click opens the species list
        QTest.mouseClick(other, Qt.LeftButton)
        self.assertEqual(self.stored('SELECT species_group FROM tracks'), ['Other fish'])
        self.view.setFocus()  # as moving the pointer back over the image does
        self.key(Qt.Key_Escape)
        self.key(Qt.Key_1)
        dock.select(1)
        self.assertTrue(other.isChecked())
        self.assertFalse(fish.isChecked())
        #  a second click takes the species of the selected fish away, and says so
        QTest.qWait(300)
        QTest.mouseClick(other, Qt.LeftButton)
        self.assertEqual(window.statusBar.currentMessage(), 'Fish 1: species removed.')
        #  the species of the next fish is the one chosen with no fish selected, not that of the last selected one
        self.view.setFocus()
        self.key(Qt.Key_Escape)
        self.assertTrue(fish.isChecked())
        self.drag((150, 100), (250, 160))
        self.assertEqual(self.stored('SELECT species_group FROM tracks ORDER BY track_id'), ['', 'Fish'])

    def test_space_and_drag_pans_while_drawing_and_a_tap_still_plays(self):
        window, view = self.window, self.view
        view.zoomToPoint(QPointF(150, 100), 12)
        center = QPointF(view.centerPoint)
        with patch.object(window.playBtn, 'click') as play:
            QTest.keyPress(view, Qt.Key_Space)
            QTest.mousePress(view.viewport(), Qt.LeftButton, pos=self.pos(150, 100))
            self.send(QEvent.MouseMove, 153, 102, Qt.NoButton)
            QTest.mouseRelease(view.viewport(), Qt.LeftButton, pos=self.pos(153, 102))
            QTest.keyRelease(view, Qt.Key_Space)
            self.assertNotEqual(view.centerPoint, center)
            self.assertEqual(play.call_count, 0)
            self.assertFalse(targetlinks.has_tracks(window.dataDB.db))
            QTest.keyClick(view, Qt.Key_Space)
            self.assertEqual(play.call_count, 1)

    def test_draw_and_record_exclude_each_other(self):
        window, dock = self.window, self.dock
        self.assertEqual(window.modeLabel.text(), 'Drawing tracks')
        self.assertTrue(window.speciesDockWidget.isVisible())
        self.key(Qt.Key_1)
        window.recordBtn.trigger()
        window.dtString = ''
        self.assertFalse(dock.drawing)
        self.assertTrue(window.speciesDockWidget.isVisible())
        self.assertFalse(window.spcButtons[0].isChecked())
        self.assertIn('Recording', window.modeLabel.text())
        window.frameCommentDlg.commentBox.setPlainText('Kelp')
        QTest.keyClick(window, Qt.Key_T)
        self.assertTrue(dock.drawing)
        self.assertEqual(self.stored('SELECT comment FROM frames'), ['Kelp'])
        self.assertFalse(window.recordBtn.isChecked())
        self.assertTrue(window.speciesDockWidget.isVisible())
        self.assertEqual(window.modeLabel.text(), 'Drawing tracks')

    def test_closing_the_panel_ends_draw_but_minimizing_does_not(self):
        window, dock = self.window, self.dock
        #  what minimizing sends: a hide event that comes from the system
        event = QHideEvent()
        with patch.object(QHideEvent, 'spontaneous', return_value=True):
            dock.hideEvent(event)
        self.assertTrue(dock.drawing)
        dock.setFloating(True)
        QApplication.processEvents()
        self.assertTrue(dock.drawing)
        dock.close()
        QApplication.processEvents()
        self.assertFalse(dock.drawing)
        self.assertFalse(window.speciesDockWidget.isVisible())
        QTest.keyClick(window, Qt.Key_T)
        self.assertFalse(dock.drawing)

    def test_delete_in_the_measurements_panel_leaves_the_tracks(self):
        window = self.window
        self.drag((40, 40), (100, 80))
        window.measurementsDock.table.setFocus()
        QApplication.processEvents()
        QTest.keyClick(window.measurementsDock.table, Qt.Key_Delete)
        self.assertEqual(list(self.boxes()), [0])


if __name__ == '__main__':
    unittest.main()
