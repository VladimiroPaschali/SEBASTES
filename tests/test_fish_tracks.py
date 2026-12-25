"""The model of the fish tracks: boxes over time, undo against the database, names, CSV and import."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'application'))

from PySide6.QtSql import QSqlDatabase
from PySide6.QtWidgets import QApplication

from dbConnection import execute
from fishtracks import BETWEEN, HELD, KEY, TrackStore
import targetlinks

DEPLOYMENT = 'dive'
SIZE = (1920, 1080)


class FishTrackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        #  the SQL drivers need an application; a QApplication so that the window tests can run after these
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.db = QSqlDatabase.addDatabase('QSQLITE', 'fishtracks')
        self.db.setDatabaseName(':memory:')
        self.assertTrue(self.db.open())
        for statement in (ROOT / 'application/schema/Project.db.sql').read_text().split(';'):
            if statement.strip():
                execute(self.db, statement)
        self.store = self.newStore()

    def tearDown(self):
        self.db.close()
        self.db = self.store = None
        QSqlDatabase.removeDatabase('fishtracks')

    def newStore(self, fps=10.0):
        store = TrackStore(self.db, 'project', DEPLOYMENT, SIZE, fps)
        store.load()
        return store

    def rows(self, sql):
        query = execute(self.db, sql)
        result = []
        while query.next():
            result.append(tuple(query.value(i) for i in range(query.record().count())))
        return result

    def measure(self, frame, target, name, middle=(0, 0)):
        x, y = middle
        execute(self.db, 'INSERT INTO targets(deployment_id,frame_number,target_number,fish_name) VALUES(?,?,?,?)',
                (DEPLOYMENT, frame, target, name))
        execute(self.db, '''INSERT INTO lines(deployment_id,frame_number,target_number,line_label,name,lx1,ly1,lx2,ly2)
            VALUES(?,?,?,?,?,?,?,?,?)''', (DEPLOYMENT, frame, target, 'length', name, x - 5, y, x + 5, y))

    def names(self):
        return self.rows('SELECT name FROM lines ORDER BY rowid'), self.rows('SELECT fish_name FROM targets ORDER BY rowid')

    def assertStored(self):
        """What the database holds is what the store holds."""
        self.assertEqual(self.newStore().tracks, self.store.tracks)

    def test_no_table_until_the_first_change(self):
        self.assertEqual(self.store.tracks, {})
        self.assertEqual(self.store.csvTables(), [])
        self.assertIsNone(self.store.undo())
        self.assertIsNone(self.store.redo())
        self.assertFalse(targetlinks.has_tracks(self.db))
        self.assertEqual(targetlinks.free_name(self.db, DEPLOYMENT, 'Sargus'), 'Sargus 1')
        self.store.add(0, (0, 0, 10, 10))
        self.assertTrue(targetlinks.has_tracks(self.db))

    def test_boxes_interpolation_and_ends(self):
        fish = self.store.add(10, (30.04, 40, 10, 20), 'Sargus')
        self.assertEqual(fish.keyframes[10], (10.0, 20.0, 30.0, 40.0))
        self.store.setBox(fish, 20, (30, 40, 50, 60))
        self.assertEqual(fish.boxAt(9), (None, None))
        self.assertEqual(fish.boxAt(10), ((10, 20, 30, 40), KEY))
        self.assertEqual(fish.boxAt(15), ((20, 30, 40, 50), BETWEEN))
        self.assertEqual(fish.boxAt(99), ((30, 40, 50, 60), HELD))
        self.assertEqual(fish.nearestBox(0), (10, 20, 30, 40))
        self.store.setBox(fish, 5, (-10, 1075, 1, 2000))
        self.assertEqual((fish.first, fish.last, fish.keyframes[5]), (5, 20, (0.0, 1075.0, 4.0, 1080.0)))
        self.store.moveTo(fish, 30, 1919, 0)
        self.assertEqual(fish.keyframes[30], (1900.0, 0.0, 1920.0, 20.0))
        self.assertStored()

    def test_visible_and_smallest_box(self):
        big = self.store.add(0, (0, 0, 100, 100))
        small = self.store.add(0, (10, 10, 20, 20))
        self.assertEqual([track for track, box, kind in self.store.visible(3)], [big, small])
        self.assertIs(self.store.at(3, 15, 15), small)
        self.assertIs(self.store.at(3, 50, 50), big)
        self.assertIsNone(self.store.at(3, 500, 50))

    def test_close_reopen_and_refusals(self):
        fish = self.store.add(10, (0, 0, 10, 10), 'Sargus')
        self.store.setBox(fish, 30, (20, 0, 30, 10))
        with self.assertRaisesRegex(ValueError, 'Sargus 1 comes in at frame 10'):
            self.store.close(fish, 9)
        self.store.close(fish, 20)
        self.assertEqual((fish.closed, list(fish.keyframes), fish.keyframes[20]), (True, [10, 20], (10, 0, 20, 10)))
        self.assertEqual(fish.boxAt(21), (None, None))
        for refused in (lambda: self.store.setBox(fish, 21, (0, 0, 9, 9)), lambda: self.store.moveTo(fish, 21, 5, 5),
                        lambda: self.store.close(fish, 21)):
            with self.assertRaisesRegex(ValueError, 'Sargus 1 left at frame 20'):
                refused()
        steps = len(self.store.undoSteps)
        self.store.close(fish, 20)
        self.assertEqual(len(self.store.undoSteps), steps)
        self.store.reopen(fish)
        self.assertEqual(fish.boxAt(21)[1], HELD)
        self.assertStored()

    def test_delete_keyframe_and_fish(self):
        fish = self.store.add(10, (0, 0, 10, 10))
        self.store.setBox(fish, 20, (0, 0, 10, 10))
        with self.assertRaisesRegex(ValueError, 'no keyframe'):
            self.store.deleteKeyframe(fish, 15)
        self.store.deleteKeyframe(fish, 10)
        self.assertEqual(list(fish.keyframes), [20])
        self.assertStored()
        self.store.deleteKeyframe(fish, 20)
        self.assertEqual(self.store.tracks, {})
        self.assertEqual(self.rows('SELECT * FROM track_keyframes'), [])
        self.assertEqual(self.store.undo(), 'Fish deleted: Fish 1')
        self.assertEqual(list(self.store.tracks[1].keyframes), [20])
        self.assertStored()

    def test_undo_and_redo_of_every_edit(self):
        store = self.store
        fish = lambda: store.tracks[1]
        edits = [lambda: store.add(10, (0, 0, 10, 10)), lambda: store.setBox(fish(), 30, (40, 40, 60, 60)),
                 lambda: store.moveTo(fish(), 20, 100, 100), lambda: store.setSpecies(fish(), 'Sargus'),
                 lambda: store.setComment(fish(), 'big'), lambda: store.setUncertain(fish(), True),
                 lambda: store.rename(fish(), 'Bruno'), lambda: store.deleteKeyframe(fish(), 20),
                 lambda: store.close(fish(), 25), lambda: store.reopen(fish()), lambda: store.delete(fish())]
        states = [self.newStore().tracks]
        for edit in edits:
            edit()
            self.assertStored()
            states.append(self.newStore().tracks)
        for state in reversed(states[:-1]):
            self.assertIsNotNone(store.undo())
            self.assertEqual(self.newStore().tracks, state)
            self.assertStored()
        self.assertIsNone(store.undo())
        for state in states[1:]:
            self.assertIsNotNone(store.redo())
            self.assertEqual(self.newStore().tracks, state)
            self.assertStored()
        self.assertIsNone(store.redo())
        store.undo()
        store.setComment(fish(), 'new')
        self.assertIsNone(store.redo())

    def test_nothing_changed_makes_no_step_and_old_steps_go(self):
        fish = self.store.add(0, (0, 0, 10, 10), 'Sargus')
        self.store.setBox(fish, 0, (0, 0, 10, 10))
        self.store.setSpecies(fish, 'Sargus')
        self.store.setComment(fish, '')
        self.store.setUncertain(fish, False)
        self.store.reopen(fish)
        self.store.rename(fish, 'Sargus 1')
        self.assertEqual(len(self.store.undoSteps), 1)
        for number in range(320):
            self.store.setComment(fish, str(number))
        self.assertEqual(len(self.store.undoSteps), 300)

    def test_rename_takes_the_measurements_along(self):
        self.measure(0, 1, 'Sargus 1')
        self.measure(5, 1, 'Bruno')
        fish = self.store.add(0, (0, 0, 10, 10), name='Sargus 1')
        other = self.store.add(0, (0, 0, 10, 10))
        with self.assertRaisesRegex(ValueError, 'already called'):
            self.store.rename(other, 'Sargus 1')
        with self.assertRaisesRegex(ValueError, 'needs a name'):
            self.store.rename(other, '  ')
        before = self.names()
        self.store.rename(fish, 'Bruno')
        self.assertEqual(self.names(), ([('Bruno',), ('Bruno',)], [('Bruno',), ('Bruno',)]))
        self.store.undo()
        self.assertEqual(self.names(), before)
        self.store.redo()
        self.assertEqual(self.names()[0], [('Bruno',), ('Bruno',)])
        self.assertStored()

    def test_undo_takes_a_fish_measured_later_along(self):
        fish = self.store.add(0, (0, 0, 10, 10))
        self.store.setSpecies(fish, 'Sargus')
        self.measure(0, 1, 'Sargus 1')
        self.store.undo()
        self.assertEqual((fish.name, self.names()), ('Fish 1', ([('Fish 1',)], [('Fish 1',)])))
        self.store.redo()
        self.assertEqual((fish.name, self.names()[0]), ('Sargus 1', [('Sargus 1',)]))
        self.assertStored()

    def test_undo_leaves_a_name_given_from_outside(self):
        self.measure(0, 1, 'A')
        fish = self.store.add(0, (0, 0, 10, 10), name='A')
        self.store.rename(fish, 'B')
        targetlinks.rename(self.db, DEPLOYMENT, (0, 1), 'C')
        self.store.load()
        self.assertEqual(self.store.undo(), 'Fish renamed: A to B')
        self.assertEqual((self.store.tracks[1].name, self.names()[0]), ('C', [('C',)]))
        self.store.redo()
        self.assertEqual((self.store.tracks[1].name, self.names()[0]), ('C', [('C',)]))
        self.assertStored()

    def remake(self):
        """What undoing and redoing marks does: the same rows with other rowids."""
        for table in ('lines', 'targets'):
            execute(self.db, f'CREATE TABLE copy AS SELECT * FROM {table} ORDER BY rowid DESC')
            execute(self.db, f'DELETE FROM {table}')
            execute(self.db, f'INSERT INTO {table} SELECT * FROM copy')
            execute(self.db, 'DROP TABLE copy')

    def test_undo_after_the_rows_were_made_again(self):
        self.measure(0, 1, 'Sargus 1')
        self.measure(5, 1, 'Bruno')
        fish = self.store.add(0, (0, 0, 10, 10), name='Sargus 1')
        self.store.rename(fish, 'Bruno')
        self.remake()
        self.store.undo()
        self.assertEqual(sorted(self.rows('SELECT frame_number,name FROM lines')), [(0, 'Sargus 1'), (5, 'Bruno')])

    def test_undo_does_not_merge_with_a_fish_measured_meanwhile(self):
        fish = self.store.add(0, (0, 0, 10, 10))
        self.store.setSpecies(fish, 'Sargus')
        self.measure(9, 1, 'Fish 1')
        self.store.undo()
        self.assertEqual((fish.name, fish.species, self.names()[0]), ('Sargus 1', '', [('Fish 1',)]))

        self.measure(0, 1, 'Sargus 1')
        self.store.rename(fish, 'Bruno')
        self.store.undo()
        self.measure(8, 1, 'Bruno')  # another fish, so redo must leave the name
        self.store.redo()
        self.assertEqual(fish.name, 'Sargus 1')
        self.assertStored()

    def test_a_name_change_left_out_keeps_what_the_step_remembers(self):
        self.measure(0, 1, 'A')
        self.measure(5, 1, 'B')
        fish = self.store.add(0, (0, 0, 10, 10), name='A')
        self.store.rename(fish, 'B')
        frames = lambda: self.rows('SELECT frame_number,name FROM lines WHERE frame_number<8 ORDER BY frame_number')

        def meanwhile(name, step):
            self.measure(9, 1, name)
            step()
            for table in ('lines', 'targets'):
                execute(self.db, f'DELETE FROM {table} WHERE frame_number=9')

        meanwhile('A', self.store.undo)
        self.store.redo()
        for _ in range(2):
            self.store.undo()
            self.assertEqual((fish.name, frames()), ('A', [(0, 'A'), (5, 'B')]))
            self.store.redo()
        self.store.undo()
        meanwhile('B', self.store.redo)
        self.store.undo()
        self.store.redo()
        self.assertEqual((fish.name, frames()), ('B', [(0, 'B'), (5, 'B')]))

    def test_a_fish_that_comes_back_does_not_take_a_name_in_use(self):
        self.store.add(0, (0, 0, 10, 10), 'Sargus')
        self.store.undo()
        self.measure(9, 1, 'Sargus 1')
        self.store.redo()
        self.assertEqual(self.store.tracks[1].name, 'Sargus 2')

        #  its own measurements do not count, even when the fish was measured again
        self.measure(0, 1, 'Sargus 2')
        self.store.delete(self.store.tracks[1])
        self.measure(1, 1, 'Sargus 2')
        self.store.undo()
        self.assertEqual(self.store.tracks[1].name, 'Sargus 2')

        #  renamed from outside while deleted, and the old name given to another fish
        self.store.redo()
        execute(self.db, "UPDATE lines SET name='Carlo' WHERE name='Sargus 2'")
        execute(self.db, "UPDATE targets SET fish_name='Carlo' WHERE fish_name='Sargus 2'")
        self.measure(7, 1, 'Sargus 2')
        before = self.names()
        self.store.undo()
        self.assertEqual((self.store.tracks[1].name, self.names()), ('Sargus 3', before))
        self.assertStored()

    def test_fish_that_come_back_together_get_different_names(self):
        fish = [{'id': number, 'species': 's', 'species_uncertain': False, 'closed': False, 'notes': '',
                 'pipeline_overlay_seen': False, 'created_by': '', 'created': '',
                 'keyframes': [{'frame': 1, 'box': [1, 2, 30, 40]}]} for number in (1, 2)]
        self.store.importFile(self.importData(fish=fish), 100, [])
        self.store.undo()
        self.measure(9, 1, 's 1')
        self.store.redo()
        self.assertEqual([track.name for track in self.store.tracks.values()], ['s 3', 's 2'])
        self.assertStored()

    def test_a_fish_comes_back_with_the_name_it_had_when_it_left(self):
        self.measure(0, 1, 'A')
        self.store.add(0, (0, 0, 10, 10), name='A')
        targetlinks.rename(self.db, DEPLOYMENT, (0, 1), 'C')
        self.store.load()
        self.store.undo()
        self.store.redo()
        self.assertEqual(self.store.tracks[1].name, 'C')

    def test_add_refuses_a_name_in_use(self):
        self.store.add(0, (0, 0, 10, 10), name='A')
        with self.assertRaisesRegex(ValueError, 'already called A'):
            self.store.add(0, (0, 0, 10, 10), name='A')
        self.assertEqual(len(self.store.tracks), 1)

    def test_rename_with_two_lines_on_one_target(self):
        self.measure(0, 1, 'Sargus 1')
        execute(self.db, "INSERT INTO lines(deployment_id,frame_number,target_number,name) VALUES('dive',0,1,'Bruno')")
        fish = self.store.add(0, (0, 0, 10, 10), name='Sargus 1')
        before = self.names()
        self.store.rename(fish, 'Bruno')
        self.store.undo()
        self.assertEqual(self.names(), before)
        self.store.redo()
        self.store.undo()
        self.assertEqual(self.names(), before)

    def test_smallest_box_keeps_its_size_when_rounded(self):
        for x in (10.04, 10.05, 10.15, 333.35, 1919.96):
            x1, y1, x2, y2 = self.store.repairBox((x, x % 1080, x, x % 1080))
            self.assertEqual((round(x2 - x1, 6), round(y2 - y1, 6)), (4, 4))

    def test_names_are_shared_with_the_measurements(self):
        self.measure(0, 1, 'Sargus 1', middle=(50, 50))
        self.measure(0, 2, 'Sargus 3', middle=(90, 90))
        self.assertEqual(self.store.add(0, (0, 0, 100, 100), 'Sargus').name, 'Sargus 1')  # the nearest to the centre
        self.assertEqual(self.store.add(0, (0, 0, 100, 100), 'Sargus').name, 'Sargus 3')  # the other is taken
        self.assertEqual(self.store.add(0, (0, 0, 100, 100), 'Sargus').name, 'Sargus 2')
        self.assertEqual(self.store.add(1, (0, 0, 100, 100), 'Sargus').name, 'Sargus 4')
        self.measure(9, 1, None)
        self.assertEqual(targetlinks.next_name(self.db, DEPLOYMENT, (9, 1)), 'Fish 1')
        self.store.add(9, (500, 500, 600, 600))
        self.assertEqual(targetlinks.next_name(self.db, DEPLOYMENT, (9, 1)), 'Fish 2')

    def test_species_renames_only_automatic_unmeasured_names(self):
        fish = self.store.add(0, (0, 0, 10, 10))
        self.store.setSpecies(fish, 'Sargus')
        self.assertEqual(fish.name, 'Sargus 1')
        self.store.setSpecies(fish, '')
        self.assertEqual(fish.name, 'Fish 1')
        self.measure(3, 1, 'Fish 1')
        self.store.setSpecies(fish, 'Salpa')
        self.assertEqual((fish.species, fish.name), ('Salpa', 'Fish 1'))
        self.store.rename(fish, 'Bruno')
        self.store.setSpecies(fish, 'Sargus')
        self.assertEqual(fish.name, 'Bruno')

    def test_renaming_the_measurements_renames_the_track(self):
        self.measure(0, 1, 'Sargus 1')
        fish = self.store.add(0, (0, 0, 10, 10), name='Sargus 1')
        self.store.setBox(fish, 5, (0, 0, 20, 20))
        targetlinks.rename(self.db, DEPLOYMENT, (0, 1), 'Bruno')
        self.store.load()
        self.assertEqual(self.store.tracks[1].name, 'Bruno')
        self.store.undo()  # an older step keeps the name given from outside
        self.assertEqual((self.store.tracks[1].name, list(self.store.tracks[1].keyframes)), ('Bruno', [0]))
        self.assertStored()

    def test_linking_two_tracked_fish_keeps_their_names_apart(self):
        self.measure(0, 1, 'Sargus 1')
        self.measure(5, 1, 'Sargus 2')
        self.store.add(0, (0, 0, 10, 10), name='Sargus 1')
        self.store.add(5, (0, 0, 10, 10), name='Sargus 2')
        targetlinks.link(self.db, DEPLOYMENT, (0, 1), (5, 1))
        self.store.load()
        self.assertEqual([track.name for track in self.store.tracks.values()], ['Sargus 1', 'Sargus 2'])

    def test_a_failing_write_changes_nothing(self):
        #  a view in the way of the second table: the first change fails after making the first table
        execute(self.db, 'CREATE VIEW track_keyframes AS SELECT 1 AS x')
        with self.assertRaises(RuntimeError):
            self.store.add(0, (0, 0, 10, 10))
        self.assertEqual((self.store.tracks, self.store.undoSteps), ({}, []))
        self.assertFalse(targetlinks.has_tracks(self.db))
        execute(self.db, 'DROP VIEW track_keyframes')

        self.measure(0, 1, 'Sargus 1')
        fish = self.store.add(0, (0, 0, 10, 10), name='Sargus 1')
        self.store.rename(fish, 'Bruno')
        execute(self.db, "CREATE TRIGGER fail BEFORE UPDATE ON lines BEGIN SELECT RAISE(ABORT, 'no'); END")
        names, stored = self.names(), self.newStore().tracks
        for edit in (lambda: self.store.rename(fish, 'Carlo'), self.store.undo):
            with self.assertRaises(RuntimeError):
                edit()
            self.assertEqual((self.names(), self.newStore().tracks), (names, stored))
            self.assertEqual((fish.name, len(self.store.undoSteps), self.store.redoSteps), ('Bruno', 2, []))

    def test_csv(self):
        fish = self.store.add(10, (0, 0, 1920, 10), 'Diplodus sargus', annotator='me')
        self.store.setBox(fish, 30, (1, 2, 30, 40))
        self.store.setComment(fish, '=1+1')
        (_, header, rows), (_, keyHeader, keyRows) = self.store.csvTables()
        self.assertEqual(header[-2:], ['notes', 'obs_id'])
        #  fish-track-gt writes the species with underscores
        self.assertEqual(rows, [['dive', 1, 'Diplodus_sargus', 0, 10, 30, 1.0, 3.0, 2.1, 2, 0, 0, 'me', "'=1+1",
                                 'Diplodus sargus 1']])
        self.assertEqual(keyHeader[0], 'video')
        self.assertEqual([str(value) for value in keyRows[0]],
                         ['dive', '1', 'Diplodus_sargus', '10', '1.0', '0.0', '0.0', '1920.0', '10.0'])
        still = self.newStore(fps=None)
        self.assertEqual(still.csvTables()[0][2][0][6:9], ['', '', ''])
        #  the files of the fish that were deleted must not stay as they were
        self.store.delete(fish)
        for store in (self.store, self.newStore()):
            self.assertEqual([(name, rows) for name, header, rows in store.csvTables()], [('fish', []), ('keyframes', [])])

    def importData(self, **changes):
        fish = [{'id': number, 'species': species, 'species_uncertain': number == 2, 'closed': number == 1,
                 'notes': '', 'pipeline_overlay_seen': number == 3, 'created_by': 'someone',
                 'created': '2000-01-02T03:04:05', 'keyframes': [{'frame': frame, 'box': [1, 2, 30, 40]} for frame in frames]}
                for number, species, frames in [(3, 'unidentified_fish', [999]), (1, 'Diplodus_sargus', [5, 50, 100]),
                                                (2, 'Odd_one', [7])]]
        data = {'frame_size': list(SIZE), 'n_frames': 100, 'fish': fish, **changes}
        with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as f:
            json.dump(data, f)
        self.addCleanup(Path(f.name).unlink)
        return f.name

    def test_import(self):
        self.assertEqual(self.store.importFile(self.importData(), 100, ['Diplodus sargus']), 2)
        first, second = self.store.tracks.values()
        self.assertEqual((first.id, first.name, first.species, list(first.keyframes), first.closed, first.annotator,
                          first.timeStamp),
                         (1, 'Diplodus sargus 1', 'Diplodus sargus', [5, 50], True, 'someone', '2000-01-02T03:04:05'))
        self.assertEqual((second.id, second.name, second.species, second.uncertain), (2, 'Odd_one 1', 'Odd_one', True))
        self.assertStored()
        #  the fish that are here already are skipped, and nothing is asked or added when there is no other
        self.assertEqual(self.store.importFile(self.importData(), 100, ['Diplodus sargus'], confirm=self.fail), 0)
        self.store.setBox(first, 5, (1, 1, 40, 40))
        asked = []
        self.assertIsNone(self.store.importFile(self.importData(), 100, ['Diplodus sargus'],
                                                confirm=lambda *told: asked.append(told)))
        self.assertEqual(asked, [('', 2, 1)])
        self.assertEqual(len(self.store.tracks), 2)
        self.assertEqual(self.store.importFile(self.importData(), 100, ['Diplodus sargus']), 1)
        self.assertEqual([(t.id, t.name) for t in self.store.tracks.values()][2:], [(3, 'Diplodus sargus 2')])
        self.assertEqual(self.store.undo(), 'Imported 1 fish')
        self.assertEqual(len(self.store.tracks), 2)
        self.assertStored()

    def test_import_refusals(self):
        for changes, reason in [({'frame_size': [640, 480]}, '640x480'), ({'n_frames': 99}, '99 frames'),
                                ({'fish': [{'id': 1}]}, 'not a file'), ({'fish': 3}, 'not a file')]:
            with self.assertRaisesRegex(ValueError, reason):
                self.store.importFile(self.importData(**changes), 100, [])
        with self.assertRaisesRegex(ValueError, 'not a file'):
            self.store.importFile(__file__, 100, [])
        good = {'id': 1, 'species': 's', 'species_uncertain': False, 'closed': False, 'notes': '',
                'pipeline_overlay_seen': False, 'created_by': '', 'created': '',
                'keyframes': [{'frame': 1, 'box': [1, 2, 30, 40]}]}
        bad = [[good, good], [{**good, 'species': None}]]
        bad += [[{**good, 'id': number}] for number in (0, 1000001, 1.5)]
        bad += [[{**good, 'keyframes': [{'frame': frame, 'box': [1, 2, 30, value]}]}]
                for frame, value in ((1, float('nan')), (1, float('inf')), (1, 10 ** 400), (float('inf'), 40))]
        for fish in bad:
            with self.subTest(fish=str(fish)[:200]), self.assertRaisesRegex(ValueError, 'not a file'):
                self.store.importFile(self.importData(fish=fish), 100, [])
        self.assertFalse(targetlinks.has_tracks(self.db))


if __name__ == '__main__':
    unittest.main()
