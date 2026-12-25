"""Check the CSV files, which analysis scripts read, down to the byte."""
import os
from pathlib import Path
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_annotation_undo as fixture
import MainWindow as main
import csvexport
import sqlite3


class CsvExportTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.file = os.path.join(folder.name, 'out.csv')
        self.connection = sqlite3.connect(':memory:')
        self.addCleanup(self.connection.close)
        self.connection.execute('CREATE TABLE lines (frame, link, length, NAME, note)')

    def written(self, *rows, **options):
        self.connection.executemany('INSERT INTO lines VALUES (?,?,?,?,?)', rows)
        csvexport.writeQuery(self.connection, 'SELECT * FROM lines', self.file, **options)
        return Path(self.file).read_bytes().decode('utf-8')

    def test_same_format_as_the_earlier_versions(self):
        text = self.written((10, 3, 9.7, 'Sargus 1', None), (20, None, 0.1 + 0.2, 'Coris, "big"', 'è\nqui'),
                            (30, 4, 12, None, ''), headers={'NAME': 'obs_id'})
        self.assertEqual(text, 'frame,link,length,obs_id,note\r\n'
                               '10,3.0,9.7,Sargus 1,\r\n'
                               '20,,0.30000000000000004,"Coris, ""big""","è\nqui"\r\n'
                               '30,4.0,12.0,,\r\n')

    def test_an_empty_table_has_only_the_header(self):
        self.assertEqual(self.written(), 'frame,link,length,NAME,note\r\n')

    def test_text_mixed_with_numbers_stays_as_it_is(self):
        self.assertEqual(self.written((1, 'a', 1e-07, '', None), (2, 5, None, '7', None)),
                         'frame,link,length,NAME,note\r\n1,a,1e-07,,\r\n2,5,,7,\r\n')


class DeploymentCsvTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.AnnotationUndoTests.setUpClass()

    setUp = fixture.AnnotationUndoTests.setUp
    tearDown = fixture.AnnotationUndoTests.tearDown

    def test_a_file_open_in_another_program_does_not_stop_the_others(self):
        window = self.window
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            data = Path(folder, window.deployment, 'data')
            data.mkdir(parents=True)
            window.sourcePath = SimpleNamespace(path=lambda: folder)
            window.dataPath = str(data) + '/'
            name = window.activeProject + '_' + window.deployment
            with sqlite3.connect(data / (name + '.db')) as connection:
                connection.executescript((fixture.setup.ROOT / 'application/schema/Project.db.sql').read_text())
                connection.execute("INSERT INTO lines (project, deployment_id, frame_number, target_number, name) VALUES (?,?,1,1,'Fish 1')",
                                   (window.activeProject, window.deployment))
            connection.close()
            locked = data / (name + '_targets.csv')
            locked.write_text('old')
            locked.chmod(stat.S_IREAD)
            with patch.object(main.QMessageBox, 'warning') as warning:
                window.writeDatatoCSV()
            locked.chmod(stat.S_IWRITE)
            self.assertEqual(warning.call_count, 1)
            self.assertIn(locked.name, warning.call_args.args[2])
            self.assertEqual(locked.read_text(), 'old')
            self.assertIn('obs_id', (data / (name + '_lines.csv')).read_text().splitlines()[0])
            self.assertIn('Fish 1', (data / (name + '_lines.csv')).read_text())
            for table in ('frames', 'points', 'bounding_boxes', 'frame_metadata'):
                self.assertTrue((data / (name + '_' + table + '.csv')).exists(), table)

    def test_the_database_is_closed_when_the_export_fails(self):
        window = self.window
        window.sourcePath = SimpleNamespace(path=lambda: 'missing')
        window.dataPath = ''
        connection = sqlite3.connect(':memory:')
        with patch.object(main.sqlite3, 'connect', return_value=connection), \
                patch.object(main.csvexport, 'writeQuery', side_effect=OSError('disk full')):
            window.writeDatatoCSV()
        with self.assertRaises(sqlite3.ProgrammingError):
            connection.execute('SELECT 1')
        self.assertIn('disk full', self.errors.pop())


if __name__ == '__main__':
    unittest.main()
