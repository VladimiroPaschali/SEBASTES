"""Open a real deployment folder again: its project is taken from the database that is in it."""
import os
from pathlib import Path
import shutil
import sqlite3
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_annotation_undo as annotation_fixture
import test_profiles as profiles
import MainWindow as main
from dialogs import makeseldlg, selectprojectdlg


class ReopenTests(unittest.TestCase):
    setUpClass = classmethod(profiles.ProfileTests.setUpClass.__func__)
    tearDown = profiles.ProfileTests.tearDown
    addProfile = profiles.ProfileTests.addProfile
    rows = profiles.ProfileTests.rows

    def setUp(self):
        profiles.ProfileTests.setUp(self)
        self.addProject('P')

    def addProject(self, name, active='Yes'):
        self.window.appDB.dbExec("INSERT INTO PROJECTS (project, species_collection, metadata_group, active) "
                                 "VALUES ('%s', 'C', 'NoMetadata', '%s')" % (main.sqlQuote(name), active))

    def asked(self, action, project='P', accept=True):
        '''
        Does action with both dialogs answered; returns how many times the project and the profile were asked for.
        '''
        def projectDialog(window):
            return SimpleNamespace(exec=lambda: int(accept), selectedProject=project,
                                   selectedProjectDict=selectprojectdlg.projectDict(window.appDB.db, project))
        with patch.object(selectprojectdlg, 'SelectProjectDlg', side_effect=projectDialog) as projects, \
                patch.object(makeseldlg, 'MakeSelDlg', return_value=SimpleNamespace(exec=lambda: 1, value='First')) as profile:
            action()
        return projects.call_count, profile.call_count

    def load(self, project='P', **options):
        return self.asked(lambda: self.window.loadDeployment(self.deploymentPath, **options), project)

    def opened(self, project):
        self.assertFalse(self.window.noLoad)
        self.assertEqual((self.window.activeProject, self.window.projectDict['project']), (project, project))
        self.assertTrue(os.path.exists(self.database(project)))

    def database(self, project):
        return self.deploymentPath + '/data/%s_%s.db' % (project, Path(self.deploymentPath).name)

    def write(self, project, statement):
        connection = sqlite3.connect(self.database(project))
        connection.execute(statement)
        connection.commit()
        connection.close()

    def before(self, project):
        '''The database of the project was written before that of the other.'''
        os.utime(self.database(project), (time.time() - 10,) * 2)

    def makeTwo(self):
        '''The deployment with a database of P and one of Q, both of an older SEBASTES and with nothing recorded.'''
        self.addProject('Q')
        self.load('P')
        self.load('Q', askProject=True)
        self.window.closeDeployment()
        self.forgetChoices()

    def forgetChoices(self):
        '''An older SEBASTES writes only the first opening in each project.'''
        for project in ('P', 'Q'):
            self.write(project, "UPDATE deployment SET last_opened='Thu Oct 15 10:20:30 2026'")

    def test_only_the_first_opening_asks(self):
        window = self.window
        with patch.object(main.QFileDialog, 'getExistingDirectory', return_value=self.deploymentPath):
            self.assertEqual(self.asked(window.actionLoad.trigger), (1, 1))
            self.opened('P')
            window.closeDeployment()
            self.assertEqual(self.asked(window.actionLoad.trigger), (0, 0))
        self.opened('P')
        self.assertEqual(window.projectDict, {'project': 'P', 'database_path': '', 'species_collection': 'C',
                                              'metadata_group': 'NoMetadata'})
        window.closeDeployment()
        self.assertEqual(self.asked(lambda: window.welcomePage.recentRequested.emit(self.deploymentPath)), (0, 0))
        self.opened('P')

    def test_an_annotated_deployment_without_a_stored_profile_asks_for_the_profile_only(self):
        self.load()
        self.window.closeDeployment()
        self.write('P', 'DELETE FROM deployment')
        self.write('P', 'INSERT INTO frames (frame_number) VALUES (0)')
        self.assertEqual(self.load(), (0, 1))
        self.opened('P')

    def test_a_first_opening_that_failed_does_not_settle_the_project(self):
        self.addProject('Q')
        window = self.window
        # a profile that can't be loaded leaves nothing, one that can't be set up a database with nothing in it
        window.appDB.dbExec("DELETE FROM PROFILE_SETTINGS WHERE setting='CollectMetadata'")
        self.assertEqual(self.load(), (1, 1))
        self.assertTrue(window.noLoad)
        self.assertFalse(os.path.exists(self.deploymentPath + '/data'))
        window.appDB.dbExec("INSERT INTO PROFILE_SETTINGS (profile, setting, value) VALUES ('First', 'CollectMetadata', 'No')")
        window.appDB.dbExec("UPDATE PROFILE_SETTINGS SET value='x' WHERE setting='FrameNumberIndices'")
        self.assertEqual(self.load(), (1, 1))
        self.errors.clear()
        self.assertTrue(window.noLoad and os.path.exists(self.database('P')))
        window.appDB.dbExec("UPDATE PROFILE_SETTINGS SET value='5-7' WHERE setting='FrameNumberIndices'")
        self.assertEqual(self.load('Q'), (1, 1))
        self.opened('Q')

    def test_the_trawlable_check_boxes_of_an_older_sebastes_become_radio_buttons(self):
        appDB = self.window.appDB
        self.load()
        self.window.closeDeployment()
        for frame, value in enumerate(('Checked', 'Unchecked')):
            self.write('P', "INSERT INTO frame_metadata VALUES ('P', '%s', %d, 'Habitat', 'Trawlable', 'Check Box', '%s', 'Somebody')"
                       % (Path(self.deploymentPath).name, frame, value))
        appDB.dbExec("UPDATE PROFILE_SETTINGS SET value='Yes' WHERE setting='CollectMetadata'")
        boxes = [['0', 'Trawlable', 'Check Box', 'Checked'], ['1', 'Trawlable', 'Check Box', 'Unchecked']]
        buttons = [['0', 'Yes', 'Trawlable', 'Checked'], ['1', 'No', 'Trawlable', 'Checked']]
        # they stay while the project collects something else, or has no radio buttons for them
        for group, setup, expected in (('Other', 'Other', boxes), ('Habitat', 'Other', boxes), ('Habitat', 'Habitat', buttons)):
            with self.subTest(group=group, setup=setup):
                appDB.dbExec("UPDATE PROJECTS SET metadata_group='%s'" % group)
                appDB.dbExec('DELETE FROM FRAME_METADATA_SETUP')
                for tag in ('Yes', 'No'):
                    appDB.dbExec("INSERT INTO FRAME_METADATA_SETUP VALUES ('%s', '%s', 'Trawlable', '', 'ExclusiveRadioBox3', 0)" % (setup, tag))
                self.load()
                self.opened('P')
                self.assertEqual(self.rows('SELECT frame_number, metadata_tag, metadata_type, metadata_value FROM frame_metadata ORDER BY frame_number'), expected)

    def test_the_database_of_an_unknown_project_is_ignored(self):
        self.load()
        self.window.closeDeployment()
        shutil.copy(self.database('P'), self.database('Unknown'))
        self.write('Unknown', "INSERT INTO frames (frame_number) VALUES (0)")
        self.assertEqual(self.load(), (0, 0))
        self.opened('P')

    def test_a_database_with_nothing_recorded_does_not_count_beside_one_with_annotations(self):
        self.makeTwo()
        for table in ('frames', 'targets', 'frame_metadata', 'bounding_boxes'):
            with self.subTest(table=table):
                self.write('Q', 'INSERT INTO %s (frame_number) VALUES (0)' % table)
                self.assertEqual(self.load(), (0, 0))
                self.opened('Q')
                self.window.closeDeployment()
                self.write('Q', 'DELETE FROM %s' % table)

    def test_a_database_with_marks_wins_over_one_where_record_was_only_pressed(self):
        self.makeTwo()
        self.load('P', askProject=True)
        self.window.recordBtn.trigger()
        self.window.recordBtn.trigger()
        self.window.closeDeployment()
        self.forgetChoices()
        self.write('Q', 'INSERT INTO targets (frame_number) VALUES (0)')
        self.assertEqual(self.load(), (0, 0))
        self.opened('Q')

    def test_the_project_that_was_chosen_last_wins_over_the_marks_of_another(self):
        self.makeTwo()
        self.write('P', 'INSERT INTO targets (frame_number) VALUES (0)')
        self.assertEqual(self.load(), (0, 0))
        self.opened('P')
        # P was a mistake; then so was Q
        for project in ('Q', 'P'):
            self.assertEqual(self.load(project, askProject=True), (1, 0))
            self.window.closeDeployment()
            for opening in range(2):
                self.assertEqual(self.load(), (0, 0))
                self.opened(project)
                self.window.closeDeployment()

    def test_a_project_that_an_older_sebastes_went_on_in_leaves_a_doubt(self):
        self.makeTwo()
        self.load('P', askProject=True)
        self.window.closeDeployment()
        self.before('P')
        self.assertEqual(self.load('P'), (1, 0), 'nothing recorded in either')
        self.window.closeDeployment()
        # a wrong choice there
        self.write('P', 'INSERT INTO targets (frame_number) VALUES (0)')
        self.before('P')
        self.assertEqual(self.load(), (0, 0))
        self.opened('P')
        self.window.closeDeployment()
        for table in ('frames', 'targets'):
            with self.subTest(table=table):
                self.before('P')
                self.write('Q', 'INSERT INTO %s (frame_number) VALUES (0)' % table)
                for questions in ((1, 0), (0, 0)):
                    self.assertEqual(self.load('P'), questions)
                    self.opened('P')
                    self.window.closeDeployment()

    def test_a_profile_that_does_not_load_is_asked_for_in_the_same_project(self):
        window = self.window
        self.makeTwo()
        # P is the project that was chosen last, or is chosen now
        for first, last in ('QP', 'PQ'):
            with self.subTest(last=last):
                for project in (first, last):
                    self.load(project, askProject=True)
                    window.closeDeployment()
                self.write('P', "UPDATE deployment SET profile='Elsewhere'")
                stored = Path(self.database('P')).read_bytes()
                self.assertEqual(self.load('P', askProject=last == 'Q'), (int(last == 'Q'), 0))
                self.errors.clear()
                self.assertTrue(window.noLoad)
                self.assertEqual(Path(self.database('P')).read_bytes(), stored, 'another computer may have the profile')
                for questions in ((0, 1), (0, 0)):
                    self.assertEqual(self.load(), questions)
                    self.opened('P')
                    window.closeDeployment()

    def test_after_a_profile_that_does_not_load_another_project_can_be_chosen(self):
        window = self.window
        self.makeTwo()
        self.write('P', "UPDATE deployment SET profile='Elsewhere'")
        self.assertEqual(self.load('P'), (1, 0))
        # neither does the next one
        window.appDB.dbExec("UPDATE PROFILE_SETTINGS SET value='x' WHERE setting='FrameNumberIndices'")
        for attempt in range(2):
            self.assertEqual(self.load(), (0, 1))
            self.assertTrue(window.noLoad)
        window.appDB.dbExec("UPDATE PROFILE_SETTINGS SET value='5-7' WHERE setting='FrameNumberIndices'")
        self.errors.clear()
        self.assertEqual(self.load('Q', askProject=True), (1, 0))
        window.closeDeployment()
        self.assertEqual(self.load(), (0, 0))
        self.opened('Q')

    def test_the_project_is_asked_when_the_databases_do_not_tell_it(self):
        self.makeTwo()
        self.assertEqual(self.load()[0], 1, 'both empty')
        self.window.closeDeployment()
        self.forgetChoices()
        for project in ('P', 'Q'):
            self.write(project, 'INSERT INTO targets (frame_number) VALUES (0)')
        self.assertEqual(self.load()[0], 1, 'both with annotations')
        self.window.closeDeployment()
        Path(self.database('Q')).write_bytes(b'not a database' * 100)
        self.assertEqual(self.load()[0], 1, 'one that cannot be read')

    def test_names_with_underscores_and_apostrophes(self):
        for project, deployment in (('Lagoon_north', 'Lagoon_north_test1'), ("Diver's reef", "Diver's_dive")):
            with self.subTest(project=project):
                self.addProject(project.split('_')[0] if '_' in project else 'reef')
                self.addProject(project)
                folder = str(Path(self.deploymentPath).parent / deployment).replace(os.sep, '/')
                shutil.copytree(self.deploymentPath, folder, ignore=shutil.ignore_patterns('data'))
                original, self.deploymentPath = self.deploymentPath, folder
                self.assertEqual(self.load(project), (1, 1))
                self.window.closeDeployment()
                self.assertEqual(self.load(), (0, 0))
                self.opened(project)
                self.window.closeDeployment()
                self.deploymentPath = original

    def test_a_project_that_is_not_active_opens_without_questions(self):
        self.load()
        self.window.closeDeployment()
        self.window.appDB.dbExec("UPDATE PROJECTS SET active='No'")
        self.assertEqual(self.load(), (0, 0))
        self.opened('P')
        self.assertEqual(self.window.speciesCollection, 'C')

    def test_another_project_can_be_chosen_from_the_menu(self):
        window = self.window
        self.addProject('Q')
        self.load()
        window.recordBtn.trigger()
        window.selectSpeciesByKey(1)
        annotation_fixture.AnnotationUndoTests.click(self)
        self.assertEqual(self.rows('SELECT COUNT(*) FROM targets'), [['1']])
        # Record would go on in the next project and write its frame there, which counts as recorded
        window.recordBtn.trigger()
        window.closeDeployment()
        first = Path(self.database('P')).read_bytes()
        with patch.object(main.QFileDialog, 'getExistingDirectory', return_value=self.deploymentPath):
            self.assertEqual(self.asked(window.actionLoadOther.trigger, 'Q'), (1, 1))
            self.opened('Q')
            # chosen again in the same project: asked all the same
            self.assertEqual(self.asked(window.actionLoadOther.trigger, 'Q'), (1, 0))
        window.closeDeployment()
        self.assertEqual(Path(self.database('P')).read_bytes(), first)
        self.assertEqual(self.load(), (0, 0))
        self.opened('Q')

    def test_cancelling_the_project_dialog_leaves_the_open_deployment(self):
        window = self.window
        self.load()
        window.recordBtn.trigger()
        before = window.dataDB, window.lockPath
        with patch.object(main.QFileDialog, 'getExistingDirectory', return_value=self.deploymentPath):
            self.assertEqual(self.asked(window.actionLoadOther.trigger, accept=False), (1, 0))
        self.opened('P')
        self.assertEqual((window.dataDB, window.lockPath), before)
        self.assertTrue(os.path.exists(window.lockPath))
        self.assertTrue(window.recordBtn.isChecked())


if __name__ == '__main__':
    unittest.main()
