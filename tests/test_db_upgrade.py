"""Upgrade data databases that still have the points and lengths in TARGETS (before version 3)."""
import os
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch
from uuid import uuid4

import test_project_setup as setup
import dbupgrade
from dbConnection import dbConnection

SCRIPT = str(setup.ROOT / 'application/schema/v3ChangesToDB.db.sql')
PROJECT, DEPLOYMENT = "Diver's project", "Diver's deployment"

LEGACY_TARGETS = '''CREATE TABLE TARGETS (PROJECT TEXT, DEPLOYMENT_ID TEXT, FRAME_NUMBER INTEGER, TARGET_NUMBER INTEGER,
    SPECIES_GROUP TEXT, LX REAL, LY REAL, RX REAL, RY REAL, RANGE REAL, ERROR REAL, LENGTH REAL, LHX REAL, LHY REAL, LTX REAL,
    LTY REAL, RHX REAL, RHY REAL, RTX REAL, RTY REAL, HX REAL, HY REAL, HZ REAL, TX REAL, TY REAL, TZ REAL,
    TARGET_LINK INTEGER, COMMENT TEXT, ANNOTATOR TEXT, TIME_STAMP TEXT)'''
LINE = dict(lhx=1, lhy=2, ltx=3, lty=4, rhx=5, rhy=6, rtx=7, rty=8, hx=9.5, hy=10, hz=11, tx=12, ty=13, tz=14)


class DbUpgradeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        setup.ProjectSetupTests.setUpClass()

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.file = os.path.join(self.folder, 'project_deployment.db')
        with closing(sqlite3.connect(self.file)) as conn, conn:
            conn.execute(LEGACY_TARGETS)
        self.add(1, 1, lx=10, ly=20)
        self.add(1, 2, rx=30, ry=40)
        self.add(2, 1, lx=10, ly=20, rx=30, ry=40, hx=1, hy=2, hz=3, range=4.5, error=0.5)
        self.add(2, 2, lx=10, ly=20, rx=30, ry=40, length=25.5, range=99, error=0.7, **LINE)
        self.add(3, 1, lx=10, ly=20, rx=30, ry=40)  # stereo, but never measured in space
        self.add(3, 1, deployment='renamed folder', lx=1, ly=2)
        self.connections = []

    def tearDown(self):
        for connection in self.connections:
            connection.dbClose()

    def add(self, frame, target, deployment=DEPLOYMENT, **values):
        row = dict(project=PROJECT, deployment_id=deployment, frame_number=frame, target_number=target, species_group='Fish', **values)
        with closing(sqlite3.connect(self.file)) as conn, conn:
            conn.execute('INSERT INTO targets (%s) VALUES (%s)' % (','.join(row), ','.join('?' * len(row))), list(row.values()))

    def upgrade(self):
        connection = dbConnection(self.file, '', '', label=uuid4().hex, driver='QSQLITE')
        connection.dbOpen()
        self.connections.append(connection)
        dbupgrade.upgrade(connection.db, SCRIPT, PROJECT)

    def rows(self, sql, file=None):
        with closing(sqlite3.connect(file or self.file)) as conn:
            return conn.execute(sql).fetchall()

    def dump(self):
        with closing(sqlite3.connect(self.file)) as conn:
            return list(conn.iterdump())

    def checkUpgraded(self):
        self.assertEqual(self.rows('SELECT deployment_id, frame_number, target_number, point_label, lx, ly, rx, ry, x, y, z, range, error'
                                   ' FROM points ORDER BY deployment_id, frame_number, target_number'), [
            (DEPLOYMENT, 1, 1, 'single_image_mark', 10, 20, None, None, None, None, None, None, None),
            (DEPLOYMENT, 1, 2, 'single_image_mark', None, None, 30, 40, None, None, None, None, None),
            (DEPLOYMENT, 2, 1, 'range_to_target', 10, 20, 30, 40, 1, 2, 3, 4.5, 0.5),
            (DEPLOYMENT, 2, 2, 'range_to_target', 10, 20, 30, 40, 9.5, 10, 11, 99, 0.7),
            (DEPLOYMENT, 3, 1, 'range_to_target', 10, 20, 30, 40, None, None, None, None, None),
            ('renamed folder', 3, 1, 'single_image_mark', 1, 2, None, None, None, None, None, None, None)])
        self.assertEqual(self.rows('SELECT * FROM lines'),
                         [(PROJECT, DEPLOYMENT, 2, 2, 'length', 1, 2, 3, 4, 5, 6, 7, 8, 9.5, 10, 11, 12, 13, 14, 25.5, 0.7, None, None)])
        self.assertEqual([row[1] for row in self.rows('PRAGMA table_info(targets)')],
                         ['PROJECT', 'DEPLOYMENT_ID', 'FRAME_NUMBER', 'TARGET_NUMBER', 'SPECIES_GROUP', 'TARGET_LINK', 'COMMENT',
                          'ANNOTATOR', 'TIME_STAMP'])
        self.assertEqual(self.rows('SELECT COUNT(*) FROM targets'), [(6,)])
        self.assertEqual(self.rows('SELECT frame_number, target_number, range, measurement_type, length FROM target_summary'),
                         [(2, 2, 99, 'length', 25.5)])

    def test_measurements_move_to_the_new_tables_once(self):
        before = self.dump()
        self.upgrade()
        self.checkUpgraded()
        upgraded = self.dump()
        self.upgrade()
        self.assertEqual(self.dump(), upgraded)
        with closing(sqlite3.connect(self.file + '.bak-before-v3')) as conn:
            self.assertEqual(list(conn.iterdump()), before)

    def test_failure_leaves_the_database_as_it_was_and_can_be_repeated(self):
        before = self.dump()
        for broken in ('COPY_LINES', 'MOVED'):
            value = 'INSERT INTO lines (nothing) VALUES (1)' if broken == 'COPY_LINES' else dbupgrade.MOVED[:3] + ['no such column']
            with patch.object(dbupgrade, broken, value), \
                    patch.object(dbupgrade, 'names', lambda *args, names=dbupgrade.names: names(*args) + ['no such column']), \
                    self.assertRaises(RuntimeError):
                self.upgrade()
            self.assertEqual(self.dump(), before)
        self.upgrade()
        self.checkUpgraded()

    def test_upgrade_that_an_older_sebastes_left_half_way_is_completed(self):
        # its tables were created outside the transaction that failed, and a new measurement was made since
        with closing(sqlite3.connect(self.file)) as conn, conn:
            conn.executescript((setup.ROOT / 'application/schema/v3ChangesToDB.db.sql').read_text())
            conn.execute("INSERT INTO points (project, deployment_id, frame_number, target_number, point_label, lx, ly)"
                         " VALUES (?, ?, 1, 1, 'single_image_mark', 10, 20)", (PROJECT, DEPLOYMENT))
        self.upgrade()
        self.checkUpgraded()

    def test_nothing_is_changed_without_a_copy_and_rows_get_their_project(self):
        with closing(sqlite3.connect(self.file)) as conn, conn:
            conn.execute('ALTER TABLE targets DROP COLUMN annotator')
            conn.execute('UPDATE targets SET project=NULL')
        before = self.dump()
        with patch.object(dbupgrade.os, 'replace', side_effect=OSError('disk full')), self.assertRaises(OSError):
            self.upgrade()
        self.assertEqual(self.dump(), before)
        self.assertEqual(os.listdir(self.folder), ['project_deployment.db'])
        self.upgrade()
        for table in ('targets', 'points', 'lines'):
            self.assertEqual(self.rows('SELECT DISTINCT project FROM ' + table), [(PROJECT,)])
        with closing(sqlite3.connect(self.file + '.bak-before-v3')) as conn:
            self.assertEqual(list(conn.iterdump()), before)

    def test_columns_left_over_after_the_copy_are_only_dropped(self):
        self.upgrade()
        with closing(sqlite3.connect(self.file)) as conn, conn:
            conn.execute('ALTER TABLE targets ADD COLUMN tz REAL')
        self.upgrade()
        self.checkUpgraded()

    def test_new_database_gets_the_summary_view_and_no_backup(self):
        os.remove(self.file)
        with closing(sqlite3.connect(self.file)) as conn, conn:
            conn.executescript((setup.ROOT / 'application/schema/Project.db.sql').read_text())
        self.upgrade()
        self.assertEqual(self.rows('SELECT * FROM target_summary'), [])
        self.assertEqual(os.listdir(self.folder), ['project_deployment.db'])


if __name__ == '__main__':
    unittest.main()
