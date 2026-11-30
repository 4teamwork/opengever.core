from ftw.builder import Builder
from ftw.builder import create
from opengever.tasktemplates.move import TaskTemplateFolderMovabiliyChecker
from opengever.testing import IntegrationTestCase
from opengever.testing import SolrIntegrationTestCase
from plone import api
from zExceptions import Forbidden


class TestTaskTemplateFolderMovabilityChecker(IntegrationTestCase):

    def test_can_only_move_tasktemplatefolder_into_tasktemplatefolder_if_nesting_enabled(self):
        self.login(self.administrator)
        tasktemplatefolder = create(Builder('tasktemplatefolder').within(self.templates))

        with self.assertRaises(Forbidden):
            TaskTemplateFolderMovabiliyChecker(tasktemplatefolder).validate_movement(
                self.tasktemplatefolder)

        self.activate_feature('tasktemplatefolder_nesting')
        TaskTemplateFolderMovabiliyChecker(tasktemplatefolder).validate_movement(
            self.tasktemplatefolder)


class TestTaskTemplateFolderIndexesOnMove(SolrIntegrationTestCase):

    features = ('tasktemplatefolder_nesting',)

    def test_reindexes_is_subtasktemplatefolder_when_moved_into_tasktemplatefolder(self):
        self.login(self.administrator)
        folder = create(Builder('tasktemplatefolder').within(self.templates))
        self.commit_solr()
        self.assert_solr_field_value(False, 'is_subtasktemplatefolder', folder)

        folder = api.content.move(source=folder, target=self.tasktemplatefolder)
        self.commit_solr()
        self.assert_solr_field_value(True, 'is_subtasktemplatefolder', folder)

    def test_reindexes_is_subtasktemplatefolder_when_moved_out_of_tasktemplatefolder(self):
        self.login(self.administrator)
        folder = create(Builder('tasktemplatefolder').within(self.tasktemplatefolder))
        self.commit_solr()
        self.assert_solr_field_value(True, 'is_subtasktemplatefolder', folder)

        folder = api.content.move(source=folder, target=self.templates)
        self.commit_solr()
        self.assert_solr_field_value(False, 'is_subtasktemplatefolder', folder)
