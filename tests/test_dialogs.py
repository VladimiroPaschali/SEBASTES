"""The dialogs beside the main window, on an isolated SQLite database."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import test_project_setup as setup
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox, QWidget
from dialogs import selexportcompdlg


class DialogCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        setup.ProjectSetupTests.setUpClass()

    def setUp(self):
        self.fixture = setup.ProjectSetupTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.parent = self.fixture.parent
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def run_sql(self, sql):
        self.parent.appDB.dbExec(sql)

    def rows(self, sql, database=None):
        return [list(row) for row in (database or self.parent.appDB).dbQuery(sql)]


class ExportImportTests(DialogCase):
    def setUp(self):
        super().setUp()
        settings = QSettings(str(self.folder / 'settings.ini'), QSettings.IniFormat)
        with patch.object(selexportcompdlg, 'QSettings', return_value=settings):
            self.dialog = selexportcompdlg.SelExportCompDlg(self.parent)
        self.run_sql("INSERT INTO PROFILES (profile, active, description) VALUES ('Cala/1', 'Yes', 'd''Oro\nà l''aube')")
        self.run_sql("INSERT INTO PROFILE_SETTINGS (profile, setting, value) VALUES ('Cala/1', 'SubsampleMask', 'l''x')")

    def stored(self):
        return (self.rows("SELECT description FROM PROFILES WHERE profile='Cala/1'"),
                self.rows("SELECT value FROM PROFILE_SETTINGS WHERE profile='Cala/1'"))

    def importFile(self, path):
        with patch.object(QFileDialog, 'getOpenFileName', return_value=(str(path), '')), \
                patch.object(QMessageBox, 'warning', return_value=QMessageBox.Yes):
            self.dialog.importStuff()

    def test_an_export_is_imported_again_and_a_broken_file_changes_nothing(self):
        before = self.stored()
        with patch.object(QFileDialog, 'getExistingDirectory', return_value=''), \
                patch('builtins.open', side_effect=AssertionError('written after Cancel')):
            self.dialog.readWriteAction('profile', 'Cala/1')
        with patch.object(QFileDialog, 'getExistingDirectory', return_value=str(self.folder)):
            self.dialog.readWriteAction('profile', 'Cala/1')
        exported, = self.folder.glob('*.csv')
        renamed = exported.rename(self.folder / 'renamed.csv')
        self.run_sql("UPDATE PROFILES SET description='changed'")
        self.importFile(renamed)
        self.assertEqual(self.stored(), before)

        text = renamed.read_bytes().decode('utf-8-sig')
        (self.folder / 'old.csv').write_bytes(text.encode('cp1252'))
        self.run_sql("UPDATE PROFILES SET description='changed'")
        self.importFile(self.folder / 'old.csv')
        self.assertEqual(self.stored(), before)

        # the insert of the settings fails after the old profile was deleted
        self.run_sql("CREATE TRIGGER fail BEFORE INSERT ON PROFILE_SETTINGS BEGIN SELECT RAISE(ABORT, 'no'); END")
        self.importFile(renamed)
        self.assertEqual(self.stored(), before)


if __name__ == '__main__':
    unittest.main()
