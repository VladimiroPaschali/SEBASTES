"""The dialogs beside the main window, on an isolated SQLite database."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import test_project_setup as setup
from dbConnection import dbConnection
from PySide6.QtCore import SIGNAL, QSettings, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QColorDialog, QDialog, QFileDialog, QMessageBox, QPushButton
from dialogs import (annotatorDlg, directeditDBdlg, editspeciesdlg, guisettingdlg, insertmtddlg, insertspcdlg,
                     makeseldlg, newprojectdlg, profilesetupdlg, selectprojectdlg, selexportcompdlg,
                     setactivecompdlg)


GUI = dict(MeasureLineWidth=1, MeasureLineTailLength=20, TargetLineColor=(0, 0, 0), SceneColor=(0, 0, 0), BoxLineThickness=1,
           LabelTextSize=10, PlaybackSpeedAdjust=1.0, LabelSpeciesParam=0, DefaultMetadataSelection='clear', ShowClassOnLabel='true')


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


def press(widget, key=Qt.Key_Return):
    QTest.keyClick(widget.focusWidget() or widget, key)


class EnterTests(DialogCase):
    def test_enter_presses_only_the_accept_button(self):
        self.parent.guiSettings = dict(GUI)
        self.parent.dataDB = None
        self.parent.speciesList, self.parent.deployment = [], 'D'
        self.parent.timestamp_format, self.parent.annotator = '', 'A'
        accepting = {annotatorDlg.AnnotatorDlg: 'okBtn', guisettingdlg.GuiSettingDlg: 'saveBtn',
                     insertmtddlg.InsertMtdDlg: 'saveBtn', insertspcdlg.InsertSpcDlg: 'saveBtn',
                     newprojectdlg.NewProjectDlg: 'okBtn', directeditDBdlg.DirectEditDBDlg: None,
                     editspeciesdlg.EditSpeciesDlg: None}
        for cls, expected in accepting.items():
            if cls is editspeciesdlg.EditSpeciesDlg:
                self.parent.dataDB = self.parent.appDB
                self.run_sql('CREATE TABLE targets (deployment_id TEXT, frame_number INT, target_number INT, species_group TEXT)')
            dialog = cls(self.parent)
            pressed = []
            for button in dialog.findChildren(QPushButton):
                button.clicked.disconnect() if button.receivers(SIGNAL('clicked()')) else None
                button.clicked.connect(lambda checked=False, name=button.objectName(): pressed.append(name))
            dialog.show()
            press(dialog)
            self.assertEqual(pressed, [expected] if expected else [], cls.__name__)
            dialog.hide()


class EditSpeciesTests(DialogCase):
    def test_change_all_keeps_to_the_range_and_change_stops_after_the_last_fish(self):
        self.run_sql('CREATE TABLE targets (deployment_id TEXT, frame_number INT, target_number INT, species_group TEXT, time_stamp TEXT, annotator TEXT)')
        for frame in (0, 100, 200):
            self.run_sql("INSERT INTO targets (deployment_id, frame_number, target_number, species_group) VALUES ('D', %d, 1, 'a''b')" % frame)
        self.parent.dataDB = self.parent.appDB
        self.parent.speciesList, self.parent.deployment = ['Other'], 'D'
        self.parent.timestamp_format, self.parent.annotator = '%Y', 'A'
        dialog = editspeciesdlg.EditSpeciesDlg(self.parent)
        seen = []
        dialog.goToTargetEvent.connect(lambda frame, target, zoom: seen.append(frame))

        def species():
            return [row[0] for row in self.rows('SELECT species_group FROM targets ORDER BY frame_number')]

        # nothing chosen yet
        for button in (dialog.nextBtn, dialog.changeBtn):
            button.click()
        dialog.spinBox.setValue(dialog.spinBox.value() + 1)
        self.assertEqual((seen, self.fixture.warning.call_count), ([], 0))

        dialog.fromSpeciesBox.setCurrentIndex(0)
        self.assertEqual((seen, dialog.targetCountLabel.text()), ([0], '2'))
        dialog.endFrameEdit.setText('0')
        dialog.endFrameEdit.editingFinished.emit()
        self.assertEqual(dialog.targetCountLabel.text(), '1')
        dialog.toSpeciesBox.setCurrentIndex(0)
        self.fixture.warning.return_value = QMessageBox.Yes
        dialog.changeAllBtn.click()
        self.assertEqual(species(), ['Other', "a'b", "a'b"])

        dialog.startFrameEdit.setText('')
        dialog.changeAllBtn.click()
        dialog.startFrameEdit.setText('100')
        dialog.endFrameEdit.setText('100')
        dialog.endFrameEdit.editingFinished.emit()
        dialog.nextBtn.click()
        dialog.nextBtn.click()
        dialog.changeBtn.click()
        self.assertEqual(species(), ['Other', "a'b", "a'b"])


class SettingsTests(DialogCase):
    def test_settings_take_apostrophes_and_refuse_duplicates_and_bad_sort_orders(self):
        for name in ('activeProfile', 'metadataGroup', 'speciesCollection'):
            setattr(self.parent, name, None)
        dialog = profilesetupdlg.ProfileSetupDlg(self.parent)
        for button in (dialog.speciesEditBtn, dialog.speciesDeleteBtn, dialog.metadataEditBtn, dialog.metadataDeleteBtn):
            button.setEnabled(True)
            button.parentWidget().setEnabled(True)
            button.click()
        self.assertEqual(self.fixture.warning.call_count, 0)

        entries = []

        def enter(species):
            name, order = entries.pop(0)
            species.speciesEdit.setText(name)
            species.sortEdit.setText(order)
            with patch.object(QColorDialog, 'getColor', return_value=QColor()):
                species.setColorBtn.click()
            species.saveBtn.click()
            return species.result()

        dialog.newSpcCollectionBtn.click()
        dialog.speciesFrame.setEnabled(True)
        dialog.spcCollectionNameEdit.setText("Diver's")
        with patch.object(insertspcdlg.InsertSpcDlg, 'exec_', enter):
            for entry in (("l'Oro", '2'), ("l'Oro", ''), ('Other', 'first')):
                entries.append(entry)
                dialog.speciesInsertBtn.click()
            self.assertEqual(self.rows('SELECT species_group, button_color, sort_order FROM SPECIES_SETUP'),
                             [["l'Oro", '255,0,0', '2']])
            self.assertEqual(self.fixture.warning.call_count, 2)
            dialog.speciesView.selectRow(0)
            entries.append(("l'Oro", ''))
            dialog.speciesEditBtn.click()
            self.assertEqual(self.rows('SELECT sort_order FROM SPECIES_SETUP'), [[None]])
            dialog.newSpcCollectionBtn.click()
            dialog.spcCollectionNameEdit.setText("Diver's")
            dialog.speciesInsertBtn.click()
        self.assertEqual(len(self.rows('SELECT * FROM SPECIES_COLLECTIONS')), 1)

        self.parent.db = self.parent.appDB.db
        actives = setactivecompdlg.SetActiveCompDlg('species', self.parent)
        actives.addBtn.click()
        actives.remBtn.click()
        self.run_sql("UPDATE SPECIES_COLLECTIONS SET active='Yes'")
        actives.refreshViews()
        actives.activeView.selectRow(0)
        actives.remBtn.click()
        self.assertEqual(self.rows('SELECT active FROM SPECIES_COLLECTIONS'), [['No']])

    def test_cancelled_or_blank_annotator_keeps_the_name_in_use(self):
        for leave in ('cancelBtn', None, 'okBtn'):
            dialog = annotatorDlg.AnnotatorDlg(self.parent)
            dialog.annotator = 'AB'
            dialog.annotatorEdit.setText('   ')
            dialog.show()
            if leave:
                getattr(dialog, leave).click()
            else:
                press(dialog, Qt.Key_Escape)
            self.assertEqual((dialog.annotator, dialog.isVisible()), ('AB', leave == 'okBtn'))
            dialog.hide()


class EditDatabaseTests(DialogCase):
    def test_the_chosen_table_stays_chosen_and_each_database_lists_its_tables(self):
        self.parent.dataDB = dbConnection(':memory:', '', '', label=uuid4().hex, driver='QSQLITE')
        self.parent.dataDB.dbOpen()
        self.addCleanup(self.parent.dataDB.dbClose)
        for statement in (setup.ROOT / 'application/schema/Project.db.sql').read_text().split(';'):
            if statement.strip():
                self.parent.dataDB.dbExec(statement)
        self.parent.dataDB.dbExec("INSERT INTO targets (frame_number) VALUES (NULL)")
        dialog = directeditDBdlg.DirectEditDBDlg(self.parent)
        for radio in (dialog.appRadio, dialog.locRadio, dialog.appRadio):
            radio.click()
            dialog.updateBtn.click()
            for index in range(dialog.updateTableBox.count()):
                for box in (dialog.updateTableBox, dialog.deleteTableBox):
                    box.setCurrentIndex(index)
                    box.activated.emit(index)
                    self.assertEqual(box.currentIndex(), index)
                for field in range(dialog.updateConditionFieldBox.count()):
                    dialog.updateConditionFieldBox.setCurrentIndex(field)
                    dialog.updateConditionFieldBox.activated.emit(field)
                table = dialog.updateTableBox.currentText()
                database = self.parent.dataDB if radio is dialog.locRadio else self.parent.appDB
                columns = [row[1] for row in database.dbQuery("PRAGMA table_info('%s')" % table)]
                listed = [dialog.updateFieldBox.itemText(i) for i in range(dialog.updateFieldBox.count())]
                self.assertEqual(listed, columns, table)
            self.assertEqual(dialog.updateTableBox.count(), 5 if radio is dialog.locRadio else 8)


class GuiSettingTests(DialogCase):
    def test_nothing_is_stored_until_every_value_is_right(self):
        self.parent.guiSettings = dict(GUI)
        dialog = guisettingdlg.GuiSettingDlg(self.parent)
        dialog.measureLineWidthBox.setCurrentText('3')
        dialog.showSpcNameCheck.setChecked(True)
        for scale, length in (('0', ''), ('x', ''), ('nan', ''), ('101', ''), ('2', 'abc')):
            dialog.speedAdjLabel.setText(scale)
            dialog.spcNameLengthEdit.setText(length)
            dialog.saveBtn.click()
            self.assertEqual((dialog.result(), self.parent.guiSettings), (0, GUI), scale)
        dialog.speedAdjLabel.setText('0,5')
        dialog.spcNameLengthEdit.setText('4')
        dialog.saveBtn.click()
        self.assertEqual(dialog.result(), QDialog.Accepted)
        stored = [self.parent.guiSettings[key] for key in ('PlaybackSpeedAdjust', 'LabelSpeciesParam', 'MeasureLineWidth')]
        self.assertEqual(stored, [0.5, 4, 3])


class ProjectTests(DialogCase):
    def addProject(self, name, collection='C'):
        self.run_sql("INSERT INTO PROJECTS (project, description, database_path, species_collection, metadata_group, active) "
                     "VALUES ('%s', '', 'NA', '%s', 'NoMetadata', 'Yes')" % (name, collection))

    def test_enter_confirms_the_selected_row_and_a_new_inactive_project_has_its_own_data(self):
        self.addProject('P')
        dialog = selectprojectdlg.SelectProjectDlg(self.parent)
        dialog.show()
        press(dialog)
        self.assertTrue(dialog.isVisible())
        dialog.projectView.selectRow(0)
        press(dialog)
        self.assertEqual((dialog.result(), dialog.selectedProject), (QDialog.Accepted, 'P'))

        dialog = selectprojectdlg.SelectProjectDlg(self.parent)
        dialog.projectView.selectRow(0)
        self.run_sql("INSERT INTO SPECIES_COLLECTIONS (species_collection, description) VALUES ('Other', '')")

        def create(new):
            new.speciesBox.setCurrentText('Other')
            new.metadataBox.setCurrentText('NoMetadata')
            new.noRadio.setChecked(True)
            warned = self.fixture.warning.call_count
            for name in ('a:b', 'a/b', '  '):
                new.projNameEdit.setText(name)
                new.okBtn.click()
            self.assertEqual(self.fixture.warning.call_count, warned + 3)
            new.projNameEdit.setText('Inactive')
            new.okBtn.click()
            return new.result()

        with patch.object(newprojectdlg.NewProjectDlg, 'exec_', create):
            dialog.createNewProjBtn.click()
        self.assertEqual(self.rows('SELECT project FROM PROJECTS'), [['P'], ['Inactive']])
        self.assertEqual(dialog.selectedProjectDict['species_collection'], 'Other')
        self.assertEqual(dialog.selectedProjectDict['project'], 'Inactive')

        choice = makeseldlg.MakeSelDlg(self.parent, 'species')
        choice.show()
        press(choice)
        self.assertTrue(choice.isVisible())
        choice.dataView.selectRow(0)
        press(choice)
        self.assertEqual((choice.result(), choice.value), (QDialog.Accepted, 'Other'))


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
