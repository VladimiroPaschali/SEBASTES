'''
dbupgrade brings the data database of a deployment made with an older SEBASTES to version 3. Before it the points and the
length of a target were columns of TARGETS; now they are rows of POINTS and LINES (schema/v3ChangesToDB.db.sql).
'''

import os
import sqlite3
from contextlib import closing

from dbConnection import execute

#  the columns of TARGETS that moved to the new tables
MOVED = ['LX', 'LY', 'RX', 'RY', 'RANGE', 'ERROR', 'LENGTH', 'LHX', 'LHY', 'LTX', 'LTY', 'RHX', 'RHY', 'RTX', 'RTY',
         'HX', 'HY', 'HZ', 'TX', 'TY', 'TZ']

#  the columns added to the old tables before version 3
ADDED = {'ANNOTATOR': ['TARGETS', 'FRAME_METADATA', 'FRAMES', 'BOUNDING_BOXES'], 'TIME_STAMP': ['TARGETS', 'FRAMES'],
         'PROJECT': ['DEPLOYMENT', 'TARGETS', 'FRAME_METADATA', 'FRAMES', 'BOUNDING_BOXES']}

#  the columns added since version 3, in the order they have in the tables: the name of a measurement, and the calibration
#  of a deployment and the one each length was computed with
LATER = [('LINES', 'NAME'), ('LINES', 'CALIBRATION'), ('DEPLOYMENT', 'CALIBRATION')]

SAME_TARGET = 'n.deployment_id=t.deployment_id AND n.frame_number=t.frame_number AND n.target_number=t.target_number'

#  A target marked in one image only has no position in space. A target that has its row already is left alone: an upgrade
#  that failed half way in an older SEBASTES may have been followed by new measurements.
COPY_POINTS = '''
INSERT INTO points (project, deployment_id, frame_number, target_number, point_label, lx, ly, rx, ry, x, y, z, range, error)
SELECT project, deployment_id, frame_number, target_number,
       CASE WHEN stereo THEN 'range_to_target' ELSE 'single_image_mark' END, lx, ly, rx, ry,
       CASE WHEN stereo THEN hx END, CASE WHEN stereo THEN hy END, CASE WHEN stereo THEN hz END,
       CASE WHEN stereo THEN range END, CASE WHEN stereo THEN error END
FROM (SELECT *, lx IS NOT NULL AND rx IS NOT NULL AS stereo FROM targets) t
WHERE (lx IS NOT NULL OR rx IS NOT NULL) AND NOT EXISTS (SELECT 1 FROM points n WHERE ''' + SAME_TARGET + ')'

COPY_LINES = '''
INSERT INTO lines (project, deployment_id, frame_number, target_number, line_label, lx1, ly1, lx2, ly2, rx1, ry1, rx2, ry2,
                   x1, y1, z1, x2, y2, z2, length, error)
SELECT project, deployment_id, frame_number, target_number, 'length', lhx, lhy, ltx, lty, rhx, rhy, rtx, rty,
       hx, hy, hz, tx, ty, tz, length, error
FROM targets t
WHERE length IS NOT NULL AND NOT EXISTS (SELECT 1 FROM lines n WHERE ''' + SAME_TARGET + " AND n.line_label='length')"


def upgrade(db, script, project):
    '''
    upgrade adds what the version 3 script creates and is missing, and moves the measurements that are still in TARGETS.
    It is one transaction, after a copy of an old file: if it fails the database stays as it was and can be tried again.
    The rows of an old database that have no project get the given one.
    '''
    found = columns(db, 'TARGETS')
    moved = [column for column in MOVED if column in found]
    old = bool(moved) or not set(ADDED) <= set(found)
    tables = set(names(db, 'SELECT name FROM sqlite_master'))
    if (not old and {'POINTS', 'LINES', 'TARGET_SUMMARY'} <= tables
            and all(column in columns(db, table) for table, column in LATER if table in tables)):
        return
    if old:
        backup(db.databaseName())
    execute(db, 'BEGIN IMMEDIATE')
    try:
        tables = names(db, 'SELECT name FROM sqlite_master')
        for column, wanted in ADDED.items():
            for table in wanted:
                if table in tables and column not in columns(db, table):
                    execute(db, 'ALTER TABLE %s ADD COLUMN %s TEXT' % (table, column))
        runScript(db, script)
        tables = names(db, 'SELECT name FROM sqlite_master')
        for table, column in LATER:
            if table in tables and column not in columns(db, table):
                execute(db, 'ALTER TABLE %s ADD COLUMN %s TEXT' % (table, column))
        #  before the copy, which takes the project of the target
        if old:
            tables = names(db, 'SELECT name FROM sqlite_master')
            for table in ADDED['PROJECT'] + ['POINTS', 'LINES']:
                if table in tables:
                    execute(db, 'UPDATE %s SET project=? WHERE project IS NULL' % table, [project])
        #  an older SEBASTES drops LX first, once everything has been copied
        if 'LX' in moved:
            execute(db, COPY_POINTS)
            execute(db, COPY_LINES)
        for column in moved:
            execute(db, 'ALTER TABLE targets DROP COLUMN ' + column)
        execute(db, 'COMMIT')
    except Exception:
        execute(db, 'ROLLBACK')
        raise


def columns(db, table):
    return names(db, "SELECT name FROM pragma_table_info('%s')" % table)


def names(db, statement):
    query = execute(db, statement)
    result = []
    while query.next():
        result.append(query.value(0).upper())
    return result


def runScript(db, script):
    with open(script) as f:
        lines = [line for line in f.read().splitlines() if not line.lstrip().startswith('--')]
    for statement in '\n'.join(lines).split(';'):
        if statement.strip():
            execute(db, statement)


def backup(fileName):
    '''
    backup copies the database before the upgrade. A copy that is there already is older and closer to the original: it stays.
    '''
    copy = fileName + '.bak-before-v3'
    if os.path.exists(copy):
        return
    #  under another name until it is complete: half a copy must not pass for the copy of the next attempt
    temporary = copy + '.tmp'
    try:
        if os.path.exists(temporary):
            os.remove(temporary)
        with closing(sqlite3.connect(fileName)) as source, closing(sqlite3.connect(temporary)) as target:
            source.backup(target)
        os.replace(temporary, copy)
    except BaseException:
        if os.path.exists(temporary):
            os.remove(temporary)
        raise
