"""Exercise legacy links, cross-frame identity, and linking through Measurements."""
import random
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import test_annotation_undo as fixture
import targetlinks
from dbConnection import execute
from fishtracks import TrackStore
from PySide6.QtCore import QPointF, Qt
from dialogs.dataviewdlg import DataViewDlg
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox
from measurementsdock import FRAME, NAME, SPECIES


class TargetLinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.AnnotationUndoTests.setUpClass()

    def setUp(self):
        fixture.AnnotationUndoTests.setUp(self)
        self.db = self.window.dataDB.db
        self.dep = self.window.deployment
        self.dock = self.window.measurementsDock

    tearDown = fixture.AnnotationUndoTests.tearDown
    click = fixture.AnnotationUndoTests.click

    def add_fish(self, frame, target, name, parent=None):
        execute(self.db, 'INSERT INTO targets(deployment_id,frame_number,target_number,target_link) VALUES(?,?,?,?)',
                (self.dep, frame, target, parent))
        execute(self.db, 'INSERT INTO lines(deployment_id,frame_number,target_number,name,line_label) VALUES(?,?,?,?,?)',
                (self.dep, frame, target, name, 'length'))

    def rows(self, sql):
        query = execute(self.db, sql)
        result = []
        while query.next():
            result.append(tuple(None if query.isNull(i) else query.value(i) for i in range(query.record().count())))
        return result

    def test_edit_refused_by_a_reader_leaves_nothing_open(self):
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / 'fish.db')
            with closing(sqlite3.connect(path)) as setup:
                setup.execute('CREATE TABLE edits(value)')
                setup.commit()
            connection = fixture.dbConnection(path, '', '', label='reader', driver='QSQLITE')
            connection.dbOpen()
            db = connection.db
            execute(db, 'PRAGMA busy_timeout=0')
            with closing(sqlite3.connect(path, isolation_level=None)) as reader:
                reader.execute('BEGIN')
                reader.execute('SELECT * FROM edits').fetchall()
                with self.assertRaises(RuntimeError):
                    with targetlinks.transaction(db):
                        execute(db, 'INSERT INTO edits VALUES(1)')
                reader.execute('COMMIT')
            execute(db, 'INSERT INTO edits VALUES(2)')
            connection.dbClose()
            with closing(sqlite3.connect(path)) as check:
                self.assertEqual(check.execute('SELECT value FROM edits').fetchall(), [(2,)])

    def test_existing_sargus_sequence_migrates_once(self):
        execute(self.db, 'ALTER TABLE targets DROP COLUMN target_link_frame')
        execute(self.db, 'ALTER TABLE targets DROP COLUMN fish_name')
        for frame in (63, 64, 65):
            self.add_fish(frame, 1, f'sargus {frame-62}', None if frame == 63 else 1)
        self.add_fish(64, 2, 'another fish')
        for _ in range(2):
            targetlinks.migrate(self.db, self.dep, range(100))
        self.assertEqual(self.rows('SELECT frame_number,target_link_frame,fish_name FROM targets ORDER BY frame_number,target_number'),
                         [(63, None, 'sargus 1'), (64, 63, 'sargus 1'), (64, None, None), (65, 64, 'sargus 1')])
        self.assertEqual(self.rows('SELECT name FROM lines ORDER BY rowid'), [('sargus 1',)]*3 + [('another fish',)])

    def test_old_links_are_converted_once_and_never_two_of_a_frame(self):
        execute(self.db, 'ALTER TABLE targets DROP COLUMN target_link_frame')
        self.add_fish(0, 1, 'a')
        self.add_fish(1, 1, 'b', 1)
        self.add_fish(1, 2, 'c', 1)
        targetlinks.migrate(self.db, self.dep, [0, 1, 2])
        self.add_fish(2, 1, 'd', 2)
        targetlinks.migrate(self.db, self.dep, [0, 1, 2])
        self.assertEqual(self.rows('SELECT COUNT(*) FROM targets WHERE target_link_frame IS NOT NULL'), [(0,)])

    def test_members_are_the_whole_chain_and_names_ignore_case(self):
        chance = random.Random(1)
        chains = [[] for _ in range(6)]
        for frame in range(30):
            for target, chain in enumerate(chance.sample(chains, chance.randint(0, 4)), 1):
                parent = chain[-1] if chain else (None, None)
                execute(self.db, 'INSERT INTO targets(deployment_id,frame_number,target_number,target_link_frame,target_link) '
                        'VALUES(?,?,?,?,?)', (self.dep, frame, target, *parent))
                chain.append((frame, target))
        for chain in chains:
            for observation in chain:
                self.assertEqual(targetlinks.members(self.db, self.dep, observation), chain)
        self.add_fish(40, 1, 'fish 1')
        self.assertEqual(targetlinks.next_name(self.db, self.dep, (40, 1)), 'Fish 2')

    def test_a_line_without_length_goes_alone(self):
        self.click()
        for label, x2 in (('length', 80), ('height', 60)):
            execute(self.db, 'INSERT INTO lines(project,deployment_id,frame_number,target_number,line_label,LX1,LY1,LX2,LY2,RX1,RY1,RX2,RY2) '
                    'VALUES(?,?,0,1,?,60,60,?,60,55,60,?,60)', (self.window.activeProject, self.dep, label, x2, x2))
        self.window.reloadData(annotationsOnly=True)
        self.assertEqual(self.rows('SELECT line_label FROM lines'), [('length',)])
        self.assertEqual(self.rows('SELECT target_number FROM targets'), [(1,)])
        # a line without ends is not one whose ends are the same point
        execute(self.db, "INSERT INTO lines(project,deployment_id,frame_number,target_number,line_label) VALUES(?,?,0,1,'width')",
                (self.window.activeProject, self.dep))
        with patch.object(self.window, 'showError'):
            self.window.reloadData(annotationsOnly=True)
        self.assertEqual(self.rows('SELECT line_label FROM lines'), [('length',), ('width',)])

    def test_a_click_without_a_drag_saves_no_line(self):
        window = self.window
        self.click(shift=True)
        self.click(right=True, x=55)
        window.fishStep = 0
        window.measureBtn.setEnabled(True)
        window.measureBtn.setChecked(True)
        for view in (window.gvLeft, window.gvRight):
            window.imageClick(view, QPointF(60, 60), Qt.LeftButton, Qt.NoModifier, [])
            window.imageUnClick(view, QPointF(60, 60), Qt.LeftButton, Qt.NoModifier)
        self.assertEqual(self.rows('SELECT COUNT(*) FROM lines'), [(0,)])

    def test_undo_takes_back_a_linked_mark_and_joins_its_neighbours(self):
        window = self.window
        self.click()
        self.add_fish(2, 1, 'Fish 1')
        targetlinks.link(self.db, self.dep, (0, 1), (2, 1))
        links = 'SELECT frame_number,target_link_frame,target_link FROM targets ORDER BY frame_number'
        before = self.rows(links)
        window.linkBtn.setEnabled(True)
        window.linkBtn.trigger()
        window.leftImageFrames = [0, 1, 2]
        with patch.object(window, 'writeFrameData'), patch.object(window, 'readImage'):
            window.goToIndex(1)
        self.click()
        self.assertEqual([row[:2] for row in self.rows(links)], [(0, None), (1, 0), (2, 1)])
        self.undoKey()
        self.assertEqual(self.rows(links), before)
        self.assertEqual(window.linkData, [0, 1])

    def test_undoing_a_linked_mark_gives_the_first_fish_its_ids_back(self):
        window = self.window
        self.click()
        window.linkBtn.setEnabled(True)
        window.linkBtn.trigger()
        window.leftImageFrames = [0, 1]
        with patch.object(window, 'writeFrameData'), patch.object(window, 'readImage'):
            window.goToIndex(1)
        # a line saved without a name by an older version
        execute(self.db, "INSERT INTO lines(deployment_id,frame_number,target_number,line_label) VALUES(?,0,1,'width')",
                (self.dep,))
        self.click()
        self.assertEqual(self.rows('SELECT fish_name FROM targets'), [('Fish 1',), ('Fish 1',)])
        self.assertEqual(self.rows('SELECT name FROM lines'), [('Fish 1',)])
        self.undoKey()
        self.assertEqual(self.rows('SELECT fish_name FROM targets'), [(None,)])
        self.assertEqual(self.rows('SELECT name FROM lines'), [(None,)])
        self.assertFalse(targetlinks.has_identity(self.db, self.dep, (0, 1)))

    undoKey = fixture.AnnotationUndoTests.undoKey

    def test_the_clicks_of_a_linked_fish_are_undone_one_by_one(self):
        window = self.window
        self.add_fish(0, 1, 'Fish 1')
        window.linkBtn.setEnabled(True)
        window.linkBtn.trigger()
        window.linkData = [0, 1]
        window.leftImageFrames = [0, 1]
        with patch.object(window, 'writeFrameData'), patch.object(window, 'readImage'):
            window.goToIndex(1)
        self.click(shift=True)
        self.click(right=True, x=55)
        self.click(x=130)
        self.assertEqual(self.rows('SELECT COUNT(*) FROM targets WHERE target_link_frame=0'), [(1,)])
        for step in (2, 1, 0):
            self.undoKey()
            self.assertEqual(window.fishStep, step)
        self.assertEqual(self.rows('SELECT frame_number FROM targets'), [(0,)])
        self.assertEqual((window.pairPoints, window.pointMarks, window.linkData), ([], {}, [0, 1]))

    def test_a_fish_is_not_marked_twice_in_a_frame_and_measuring_ends_link(self):
        window = self.window
        self.click(shift=True)
        self.click(right=True, x=55)
        with patch.object(window, 'writeFrameData'), patch.object(window, 'readImage'):
            QTest.keyClick(window, Qt.Key_Escape)
        self.add_fish(1, 1, 'Fish 1')
        targetlinks.link(self.db, self.dep, (0, 1), (1, 1))
        window.linkBtn.setEnabled(True)
        window.linkBtn.trigger()
        window.leftImageFrames = [0, 1]
        # the lines of add_fish have no ends to draw
        with patch.object(window, 'writeFrameData'), patch.object(window, 'readImage'), patch.object(window, 'reloadData'):
            window.goToIndex(1)
        for shift in (False, True):
            self.click(shift=shift, x=150)
        self.assertEqual(self.rows('SELECT COUNT(*) FROM targets'), [(2,)])
        self.assertEqual(window.pairPoints, [])
        with patch.object(window, 'writeFrameData'), patch.object(window, 'readImage'):
            window.goToIndex(0)
        window.showMeasurement(0, 1)
        self.assertTrue(window.linkBtn.isChecked())
        window.measureBtn.setEnabled(True)
        window.measureBtn.trigger()
        self.assertFalse(window.linkBtn.isChecked())

    def test_removing_a_link_gives_the_later_part_a_new_id(self):
        for frame in (0, 1, 2):
            self.add_fish(frame, 1, 'x')
            execute(self.db, "UPDATE targets SET species_group='Fish'")
        targetlinks.link(self.db, self.dep, (0, 1), (1, 1))
        targetlinks.link(self.db, self.dep, (1, 1), (2, 1))
        self.window.leftImageFrames = [0, 1, 2]
        # the lines of add_fish have no ends to draw
        with patch.object(self.window, 'writeFrameData'), patch.object(self.window, 'readImage'), \
                patch.object(self.window, 'reloadData'):
            self.window.goToIndex(1)
        self.window.currentTarget = 1
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes):
            self.window.deleteLink()
        self.assertEqual(self.rows('SELECT name FROM lines ORDER BY frame_number'), [('x',), ('Fish 1',), ('Fish 1',)])

    def test_a_name_typed_in_the_panel_goes_to_every_line_of_the_fish(self):
        self.add_fish(0, 1, 'x')
        execute(self.db, "INSERT INTO lines(deployment_id,frame_number,target_number,name,line_label) VALUES(?,0,1,'x','height')",
                (self.dep,))
        self.dock.refresh()
        self.dock.table.item(1, NAME).setText('Tom')
        self.assertEqual(self.rows('SELECT name FROM lines'), [('Tom',), ('Tom',)])
        self.assertEqual([index.row() for index in self.dock.table.selectionModel().selectedRows()], [1])

    def test_data_view_picks_frame_zero_and_shows_a_new_species_at_once(self):
        window = self.window
        self.click()
        dialog = DataViewDlg(window)
        picked, edits = [], []
        dialog.selectionEvent.connect(lambda frame, target: picked.append((frame, target)))
        dialog.speciesEdited.connect(lambda: edits.append(True))
        dialog.targetTable.selectRow(0)
        self.assertEqual(picked, [(0, 1)])
        with patch('dialogs.dataviewdlg.speciesgroupdlg.SpeciesGroupDlg') as chooser:
            chooser.return_value.listWidget.currentItem.return_value.text.return_value = 'Salpa'
            dialog.editSpecies()
        self.assertEqual(edits, [True])
        self.assertEqual(self.rows('SELECT species_group FROM targets'), [('Salpa',)])
        dialog.targetModel.clear()
        dialog.deleteLater()

    def data_view(self):
        '''The Data view, open and connected as setupDeployment does it.'''
        window = self.window
        window.datadlg = dialog = DataViewDlg(window)
        dialog.selectionEvent.connect(window.changeSelectionFromTable)
        dialog.speciesEdited.connect(window.speciesEdited)
        window.showDataCheck.setChecked(True)

        def close():
            window.showDataCheck.setChecked(False)
            dialog.targetModel.clear()
            window.datadlg = None
            dialog.deleteLater()
        self.addCleanup(close)
        return dialog

    def test_a_row_of_the_data_view_selects_the_fish_and_never_links_it(self):
        window = self.window
        self.click(x=40)
        self.click(x=90)
        dialog = self.data_view()
        self.assertEqual(window.currentTarget, 2)
        dialog.targetTable.selectRow(0)
        self.assertEqual((window.currentTarget, window.pairedTarget), (1, False))
        execute(self.db, 'UPDATE targets SET target_link_frame=0, target_link=2 WHERE target_number=1')
        dialog.targetTable.selectRow(1)
        dialog.targetTable.selectRow(0)
        self.assertEqual(window.targetLinkLabel.text(), '0 / 2')
        execute(self.db, 'UPDATE targets SET target_link_frame=NULL, target_link=NULL')
        # with Link on a row is only a highlight
        window.linkBtn.setEnabled(True)
        window.linkBtn.trigger()
        window.linkData = [1, 1]
        dialog.targetTable.selectRow(1)
        self.assertEqual(window.linkData, [1, 1])
        self.assertEqual(self.rows('SELECT COUNT(*) FROM targets WHERE target_link_frame IS NOT NULL'), [(0,)])

    def test_the_fish_chosen_in_a_table_is_measured_while_another_is_half_marked(self):
        window = self.window
        window.measureBtn.setEnabled(True)
        dialog = self.data_view()

        def measured():
            dialog.targetTable.clearSelection()
            dialog.targetTable.selectRow(0)
            window.measureBtn.trigger()
            self.assertTrue(window.measureBtn.isChecked())
            window.measureBtn.trigger()
            return window.currentTarget

        self.click(shift=True, x=60)
        self.click(right=True, x=55)
        self.assertEqual(measured(), 1)
        self.click(shift=True, x=200)  # the other head point is waited for
        self.assertEqual(measured(), 1)
        self.click(shift=True, x=200)
        self.click(right=True, x=195)  # the tail is waited for
        self.assertEqual(measured(), 1)

    def test_the_fish_just_measured_takes_over_from_the_one_chosen_meanwhile(self):
        window = self.window
        window.measureBtn.setEnabled(True)
        highlighted = lambda: {target for mark, (target, view) in window.pointMarks.items() if mark.isSelected()}
        self.click(x=30)  # fish 1, in one image only
        self.click(shift=True, x=60)
        self.click(right=True, x=55)
        self.click(x=130)
        window.selectValueFromTable(0, 1, None)  # while the tail is waited for in the right image
        self.click(right=True, x=125)
        self.assertEqual((window.currentTarget, highlighted()), (2, {2}))
        with patch.object(QMessageBox, 'warning') as warning:
            window.measureBtn.trigger()
        warning.assert_not_called()
        self.assertTrue(window.measureBtn.isChecked())
        window.measureBtn.trigger()
        # Measure Target after the head of a new fish: fish 2 does not stay highlighted with it
        self.click(shift=True, x=200)
        self.click(right=True, x=195)
        window.measureBtn.trigger()
        self.assertEqual((window.currentTarget, highlighted()), (3, {3}))

    def test_a_species_changed_in_the_data_view_keeps_what_is_half_done(self):
        window = self.window
        self.click(x=40)
        grid = window.gvLeft.addDimensionLine(QPointF(0, 100), QPointF(300, 100), taillength=0)
        dialog = self.data_view()
        window.metadataLineEdits[0].setText('Being typed')

        def change(species):
            dialog.targetTable.selectRow(0)
            with patch('dialogs.dataviewdlg.speciesgroupdlg.SpeciesGroupDlg') as chooser:
                chooser.return_value.listWidget.currentItem.return_value.text.return_value = species
                dialog.editSpecies()

        # the fixture has no image files: a redraw must not read them anyway
        patch.object(window, 'readImage').start()
        self.addCleanup(patch.stopall)
        change('Salpa')
        self.assertIsNotNone(grid.scene())
        self.assertEqual(window.metadataLineEdits[0].text(), 'Being typed')
        # drawn once, from the data, and still the selected fish
        mark, = window.pointMarks
        self.assertTrue(mark.isSelected())
        self.click(shift=True, x=150)
        change('Boops')
        self.assertEqual((window.fishStep, len(window.pairPoints), len(window.pointMarks)), (1, 1, 2))
        self.assertIsNotNone(grid.scene())

    def test_an_id_typed_for_a_measurement_is_of_all_lines_of_the_fish(self):
        del self.window.nameMeasurement
        self.add_fish(0, 1, 'Fish 1')
        execute(self.db, "INSERT INTO lines(deployment_id,frame_number,target_number,line_label) VALUES(?,0,1,'width')",
                (self.dep,))
        with patch.object(fixture.main.QInputDialog, 'getText', return_value=('Other', True)):
            self.window.nameMeasurement(1, 'width')
        self.assertEqual(self.rows('SELECT name FROM lines'), [('Other',), ('Other',)])

    def test_the_data_view_drops_a_mark_deleted_on_the_image(self):
        window = self.window
        self.click()
        dialog = self.data_view()
        window.showMeasurement(0, 1)
        with patch.object(QMessageBox, 'warning', return_value=QMessageBox.Yes), patch.object(window, 'readImage'):
            window.deleteSelMark()
        self.assertEqual(self.rows('SELECT COUNT(*) FROM targets'), [(0,)])
        self.assertEqual(dialog.targetModel.rowCount(), 0)

    def test_the_species_filter_of_the_data_view_stays_when_the_data_change(self):
        for target in (1, 2, 3):
            self.add_fish(0, target, f'Fish {target}')
        execute(self.db, "UPDATE targets SET species_group=iif(target_number=2, 'Boops', 'Fish')")
        dialog = DataViewDlg(self.window)
        with patch('dialogs.speciesgroupdlg.SpeciesGroupDlg.exec_', side_effect=AssertionError('nothing is selected')):
            dialog.editSpecies()
        with patch('dialogs.speciesgroupdlg.SpeciesGroupDlg.exec_', lambda choice: choice.listWidget.setCurrentRow(1) or 1):
            dialog.filterBtn.click()
        dialog.refreshView()
        self.assertEqual(dialog.targetModel.rowCount(), 2)
        with patch('dialogs.speciesgroupdlg.SpeciesGroupDlg.exec_', lambda choice: 0):
            dialog.filterBtn.click()
            dialog.filterBtn.click()
        self.assertFalse(dialog.filterBtn.isChecked())
        self.assertEqual(dialog.targetModel.rowCount(), 3)
        dialog.targetModel.clear()
        dialog.deleteLater()

    def test_the_chip_follows_the_name_a_link_gives(self):
        window = self.window
        self.click()
        window.targetStereoData = [12.0, 0, 0.1] + [1.0] * 14
        window.showLineChip('Fish 2', 1)
        window.linkBtn.setEnabled(True)
        window.linkBtn.trigger()
        window.leftImageFrames = [0, 1]
        with patch.object(window, 'writeFrameData'), patch.object(window, 'readImage'):
            window.goToIndex(1)
        execute(self.db, "UPDATE targets SET fish_name='Ann' WHERE target_number=1")
        self.click()
        self.assertTrue(window.measureChip.text().startswith('Ann '), window.measureChip.text())

    def test_merge_in_reverse_and_insert_in_gap_then_disconnect(self):
        for frame, target in [(63, 1), (109, 5), (80, 3), (80, 4)]:
            self.add_fish(frame, target, f'fish {frame}-{target}')
        link = lambda a, b: targetlinks.link(self.db, self.dep, a, b)
        link((109, 5), (63, 1))
        link((63, 1), (80, 3))
        with self.assertRaises(ValueError):
            link((109, 5), (80, 4))
        self.assertEqual(self.rows('SELECT target_link_frame,target_link FROM targets ORDER BY rowid'),
                         [(None,None), (80,3), (63,1), (None,None)])
        self.assertEqual(self.rows('SELECT name FROM lines ORDER BY rowid'), [('fish 109-5',)]*3 + [('fish 80-4',)])
        targetlinks.set_parent(self.db, self.dep, (109, 5), (None,None))
        targetlinks.rename(self.db, self.dep, (63, 1), "Diver's fish")
        self.assertEqual(self.rows('SELECT name FROM lines ORDER BY rowid'),
                         [("Diver's fish",), ('fish 109-5',), ("Diver's fish",), ('fish 80-4',)])

    def test_table_links_and_renames_across_sampled_frames(self):
        window = self.window
        self.add_fish(0, 1, 'First')
        self.add_fish(20, 3, 'Second')
        window.leftImageFrames = [0, 20]
        self.dock.refresh()
        table = self.dock.table
        table.setCurrentCell(0, NAME)
        self.dock.linkButton.click()
        self.assertEqual(window.linkData, [0, 1])
        with patch.object(window, 'writeFrameData'), patch.object(window, 'readImage'), patch.object(window, 'reloadData'):
            self.dock.rowClicked(1, FRAME)
        self.assertFalse(window.linkBtn.isChecked())
        self.assertEqual(self.rows('SELECT target_link_frame, target_link FROM targets WHERE frame_number=20'), [(0, 1)])
        table.item(1, NAME).setText('Renamed')
        self.assertEqual(self.rows('SELECT name FROM lines'), [('Renamed',), ('Renamed',)])
        self.assertEqual(table.item(0, NAME).text(), 'Renamed')
        with patch.object(fixture.main.QInputDialog, 'getText', side_effect=AssertionError('Asked for a linked name')):
            name = fixture.main.SEBASTES.nameMeasurement(window, 3, 'length')
            self.assertEqual(name, 'Renamed')

    def test_species_warning_is_updated_when_link_copies_an_id(self):
        self.add_fish(0, 1, 'Salpa 1')
        self.add_fish(1, 1, 'sargus 1')
        execute(self.db, "UPDATE targets SET species_group='salpa' WHERE frame_number=0")
        execute(self.db, "UPDATE targets SET species_group='Sargus' WHERE frame_number=1")
        self.dock.refresh()
        table = self.dock.table
        self.assertTrue(table.item(0, SPECIES).icon().isNull())
        self.assertTrue(table.item(1, SPECIES).icon().isNull())

        targetlinks.link(self.db, self.dep, (0, 1), (1, 1))
        self.dock.refresh()
        self.assertTrue(table.item(0, SPECIES).icon().isNull())
        mismatch = table.item(1, SPECIES)
        self.assertFalse(mismatch.icon().isNull())
        self.assertIn('Sargus', mismatch.toolTip())
        self.assertIn('Salpa 1', mismatch.toolTip())

        table.item(1, NAME).setText('Dive 1')
        self.assertTrue(table.item(1, SPECIES).icon().isNull())

    def test_track_follows_an_unlinked_fish_renamed_in_the_table(self):
        self.add_fish(0, 1, 'Sargus 1')
        store = TrackStore(self.db, 'project', self.dep, (1920, 1080))
        store.add(0, (0, 0, 10, 10), name='Sargus 1')
        self.dock.refresh()
        self.dock.table.item(0, NAME).setText("Diver's fish")
        store.load()
        self.assertEqual(store.tracks[1].name, "Diver's fish")

    def test_new_point_links_after_jump_and_escape_cancels(self):
        window = self.window
        self.click()
        window.linkBtn.setEnabled(True)
        window.linkBtn.trigger()
        self.assertEqual(window.linkData, [0, 1])
        window.leftImageFrames = [0, 50]
        with patch.object(window, 'writeFrameData'), patch.object(window, 'readImage'):
            window.goToIndex(1)
        self.assertEqual(window.linkData, [0, 1])
        window.spcButtons[0].setChecked(True)
        self.click()
        self.assertEqual(self.rows('SELECT frame_number,target_link_frame,target_link FROM targets ORDER BY frame_number'),
                         [(0, None, None), (50, 0, 1)])
        self.assertEqual(self.rows('SELECT fish_name FROM targets'), [('Fish 1',), ('Fish 1',)])
        window.linkBtn.trigger()
        QTest.keyClick(window, Qt.Key_Escape)
        self.assertFalse(window.linkBtn.isChecked())
        self.assertEqual(window.linkData, [])

    def test_new_stereo_measurement_inherits_name_when_marked(self):
        window = self.window
        self.add_fish(0, 3, 'sargus 1')
        self.dock.refresh()
        self.dock.table.setCurrentCell(0, NAME)
        self.dock.linkButton.click()
        window.leftImageFrames = [0, 99]
        with patch.object(window, 'writeFrameData'), patch.object(window, 'readImage'), patch.object(window, 'reloadData'):
            window.goToIndex(1)
        del window.nameMeasurement  # Use the real naming dialog path from the application.
        window.spcButtons[0].setChecked(True)
        window.computeMatchBox.setChecked(True)
        with patch.object(fixture.main.QInputDialog, 'getText', side_effect=AssertionError('Unexpected name prompt')):
            self.click(shift=True)
            self.click(x=130)
        self.assertEqual(self.rows('SELECT frame_number,name FROM lines ORDER BY frame_number'), [(0,'sargus 1'), (99,'sargus 1')])
        self.assertEqual(self.rows('SELECT target_link_frame,target_link FROM targets WHERE frame_number=99'), [(0,3)])

    def test_link_uses_latest_fish_of_active_species_unless_a_source_is_selected(self):
        window = self.window
        first, second = window.spcButtons[:2]
        second.setText('Other fish')
        second.setStyleSheet('background-color: rgb(0, 255, 0);')
        window.speciesList.append(second.text())
        window.spcColors.append([0, 255, 0])
        window.linkBtn.setEnabled(True)
        self.click(x=40)
        self.click(x=70)
        first.setChecked(False)
        second.setChecked(True)
        self.click(x=100)
        second.setChecked(False)
        first.setChecked(True)
        execute(self.db, "UPDATE targets SET time_stamp = '2026-11-01 10:00:00'")

        window.showMeasurement(0, 1)
        window.linkBtn.trigger()
        self.assertEqual(window.linkData, [0, 1])
        window.linkBtn.trigger()

        with patch.object(window, 'writeFrameData'), patch.object(window, 'readImage'):
            window.goToIndex(1)
            window.goToIndex(0)
            window.linkBtn.trigger()
            self.assertEqual(window.linkData, [0, 2])
            window.goToIndex(1)
        self.click()
        self.assertEqual(self.rows('SELECT target_link_frame, target_link FROM targets WHERE frame_number=1'), [(0, 2)])

    def test_deleted_observation_id_is_reused_after_all_its_observations_are_gone(self):
        for number in range(1, 12):
            self.add_fish(0, number, f'sargus {number}')
        execute(self.db, "INSERT INTO targets(deployment_id, frame_number, target_number) VALUES(?, 1, 1)", (self.dep,))
        execute(self.db, "UPDATE targets SET species_group='sargus'")
        targetlinks.link(self.db, self.dep, (0, 10), (1, 1))

        def proposed_id():
            return targetlinks.next_name(self.db, self.dep, (0, 1))

        self.assertEqual(proposed_id(), 'sargus 12')
        rowid, = self.rows("SELECT rowid FROM lines WHERE name='sargus 10'")[0]
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Yes):
            self.window.deleteMeasurements([rowid])
        self.assertEqual(proposed_id(), 'sargus 12')

        targetlinks.delete_target(self.window.dataDB, self.dep, (1, 1))
        self.assertEqual(proposed_id(), 'sargus 10')
        self.assertEqual(self.rows("SELECT name FROM lines WHERE target_number=11"), [('sargus 11',)])

    def test_link_can_start_after_returning_to_the_only_fish_in_a_frame(self):
        window = self.window
        window.leftImageFrames = [1, 2]
        window.linkBtn.setEnabled(True)
        del window.nameMeasurement
        window.computeMatchBox.setChecked(True)
        with patch.object(fixture.main.QInputDialog, 'getText', return_value=('sargus 1', True)) as naming:
            self.click(shift=True)
            self.click(x=130)
            with patch.object(window, 'writeFrameData'), patch.object(window, 'readImage'):
                window.goToIndex(1)
                window.goToIndex(0)
                window.showViews()
                window.show()
                window.activateWindow()
                window.gvLeft.setFocus()
                self.fixture.app.processEvents()
                QTest.keyClick(window.gvLeft, Qt.Key_X, Qt.ShiftModifier)
                self.assertEqual(window.linkData, [1, 1])
                window.goToIndex(1)
            window.computeMatchBox.setChecked(False)
            self.click(shift=True)
            self.assertEqual(window.fishStep, 1)
            self.assertEqual(len(window.pairPoints), 1)
            self.click(right=True, x=55)
            self.click(x=130)
            self.click(right=True, x=125)
        naming.assert_called_once()
        self.assertEqual(self.rows('SELECT frame_number, name FROM lines ORDER BY frame_number'),
                         [(1, 'sargus 1'), (2, 'sargus 1')])
        self.assertEqual(self.rows('SELECT target_link_frame, target_link FROM targets WHERE frame_number=2'),
                         [(1, 1)])
