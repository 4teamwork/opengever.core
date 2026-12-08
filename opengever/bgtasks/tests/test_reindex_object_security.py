from collective.indexing.config import REINDEX
from collective.indexing.queue import getQueue
from collective.indexing.queue import IndexQueue
from collective.indexing.queue import processQueue
from mock import patch
from OFS.SimpleItem import SimpleItem
from opengever.base.model import create_session
from opengever.base.role_assignments import RoleAssignmentManager
from opengever.base.role_assignments import SharingRoleAssignment
from opengever.bgtasks.model import BackgroundTask
from opengever.bgtasks.model import TASK_STATUS_PENDING
from opengever.bgtasks.reindex_object_security import ReindexObjectSecurityTask
from opengever.bgtasks.reindex_object_security import TASK_TYPE
from opengever.ogds.base.interfaces import IAdminUnitConfiguration
from opengever.testing import IntegrationTestCase
from opengever.testing import solr_data_for
from opengever.testing import SolrIntegrationTestCase
from plone import api
import json
import transaction


PRINCIPAL = u'hugo.boss'
INDEXED_PRINCIPAL = 'user:hugo.boss'


def grant_role(obj, reindex=False):
    RoleAssignmentManager(obj).add_or_update_assignment(
        SharingRoleAssignment(PRINCIPAL, ['Reader']), reindex=reindex)


def deferred_reindex(queue, obj, attributes=None):
    """IndexQueue.reindex as in production. In tests it is patched to process
    the queue immediately.
    """
    queue.queue.append((REINDEX, obj, attributes))
    queue.hook()


def is_principal_indexed(obj):
    catalog = api.portal.get_tool('portal_catalog')
    rid = catalog.getrid('/'.join(obj.getPhysicalPath()))
    return INDEXED_PRINCIPAL in catalog.getIndexDataForRID(rid)['allowedRolesAndUsers']


class TestReindexObjectSecurityPatch(IntegrationTestCase):
    """Tests for PatchCMFCatalogAwareReindexObjectSecurity."""

    features = ('bgtasks',)

    def setUp(self):
        super(TestReindexObjectSecurityPatch, self).setUp()
        self.login(self.regular_user)
        self._clear_queue()

    def _clear_queue(self):
        session = create_session()
        session.query(BackgroundTask).delete()
        transaction.commit()

    def _pending_tasks_for(self, uid):
        session = create_session()
        tasks = (session.query(BackgroundTask)
                 .filter_by(task_type=TASK_TYPE,
                            status=TASK_STATUS_PENDING)
                 .all())
        return [t for t in tasks
                if json.loads(t.task_arguments or u'{}').get(u'uid') == uid]

    def test_enqueues_background_task_on_reindex_object_security(self):
        uid = self.dossier.UID()
        self.dossier.reindexObjectSecurity()

        tasks = self._pending_tasks_for(uid)
        self.assertEqual(1, len(tasks))
        args = json.loads(tasks[0].task_arguments)
        self.assertEqual(uid, args[u'uid'])
        self.assertFalse(args[u'skip_self'])

    def test_deduplication_replaces_existing_pending_task(self):
        uid = self.dossier.UID()
        self.dossier.reindexObjectSecurity()
        transaction.commit()

        first_task_id = self._pending_tasks_for(uid)[0].task_id
        self.dossier.reindexObjectSecurity()

        tasks = self._pending_tasks_for(uid)
        self.assertEqual(1, len(tasks))
        self.assertNotEqual(first_task_id, tasks[0].task_id)

    def test_skip_self_stored_in_task_arguments(self):
        uid = self.dossier.UID()
        self.dossier.reindexObjectSecurity(skip_self=True)

        tasks = self._pending_tasks_for(uid)
        self.assertEqual(1, len(tasks))
        args = json.loads(tasks[0].task_arguments)
        self.assertTrue(args[u'skip_self'])

    def test_falls_through_to_original_when_no_admin_unit(self):
        uid = self.dossier.UID()
        api.portal.set_registry_record(
            'current_unit_id', interface=IAdminUnitConfiguration, value=u'')

        import opengever.bgtasks.patches as _patches_mod
        original_called = []

        real_original = _patches_mod._original_reindex_object_security

        def spy_original(self_obj, skip_self=False):
            original_called.append((self_obj, skip_self))
            return real_original(self_obj, skip_self=skip_self)

        _patches_mod._original_reindex_object_security = spy_original
        try:
            self.dossier.reindexObjectSecurity()
        finally:
            _patches_mod._original_reindex_object_security = real_original

        self.assertEqual(1, len(original_called))
        self.assertEqual(0, len(self._pending_tasks_for(uid)))

    def test_queued_task_updates_children_of_already_reindexed_object(self):
        children = (self.subdossier, self.document, self.mail_eml)
        grant_role(self.dossier, reindex=True)
        self.dossier.reindexObject()

        self.assertTrue(is_principal_indexed(self.dossier))
        for child in children:
            self.assertFalse(is_principal_indexed(child))

        task, = self._pending_tasks_for(self.dossier.UID())
        ReindexObjectSecurityTask().execute(task, lambda data: None)

        for child in children:
            self.assertTrue(is_principal_indexed(child), child)

    def assert_original_updates_descendants_with_deferred_reindex(self):
        uid = self.dossier.UID()

        import opengever.bgtasks.patches as _patches_mod
        original_called = []
        real_original = _patches_mod._original_reindex_object_security

        def spy_original(self_obj, skip_self=False):
            original_called.append((self_obj, skip_self))
            return real_original(self_obj, skip_self=skip_self)

        _patches_mod._original_reindex_object_security = spy_original
        try:
            with patch.object(IndexQueue, 'reindex', deferred_reindex):
                self.dossier.reindexObject(idxs=['allowedRolesAndUsers'])
                self.assertFalse(is_principal_indexed(self.dossier))

                self.dossier.reindexObjectSecurity()
                processQueue()
        finally:
            _patches_mod._original_reindex_object_security = real_original

        self.assertEqual([(self.dossier, False)], original_called)
        self.assertEqual([], self._pending_tasks_for(uid))
        for obj in (self.dossier, self.subdossier, self.document, self.mail_eml):
            self.assertTrue(is_principal_indexed(obj), obj)

    def test_runs_original_directly_when_bgtasks_are_disabled(self):
        self.deactivate_feature('bgtasks')
        grant_role(self.dossier)

        self.assert_original_updates_descendants_with_deferred_reindex()

    def test_updates_descendants_with_deferred_reindex_without_admin_unit(self):
        # Granting roles needs an admin unit, remove it afterwards
        grant_role(self.dossier)
        api.portal.set_registry_record(
            'current_unit_id', interface=IAdminUnitConfiguration, value=u'')

        self.assert_original_updates_descendants_with_deferred_reindex()


class TestReindexObjectSecurityTask(IntegrationTestCase):
    """Tests for ReindexObjectSecurityTask handler."""

    def setUp(self):
        super(TestReindexObjectSecurityTask, self).setUp()
        self.login(self.regular_user)

    def _make_task(self, uid, skip_self=False):
        task = BackgroundTask()
        task.admin_unit_id = u'plone'
        task.task_type = TASK_TYPE
        task.status = TASK_STATUS_PENDING
        task.priority = 5
        task.task_arguments = json.dumps({u'uid': uid, u'skip_self': skip_self})
        from datetime import datetime
        task.created = datetime.now()
        task.retries = 0
        task.max_retries = 3
        create_session().add(task)
        transaction.commit()
        return task

    def _no_op_commit_checkpoint(self, data):
        pass

    def _execute(self, uid, skip_self=False):
        """Run the task and return the paths of the objects it has reindexed.
        """
        task = self._make_task(uid, skip_self=skip_self)
        paths = []
        reindex = IndexQueue.reindex.__func__

        def spy_reindex(queue, obj, attributes=None):
            paths.append('/'.join(obj.getPhysicalPath()))
            return reindex(queue, obj, attributes)

        with patch.object(IndexQueue, 'reindex', spy_reindex):
            ReindexObjectSecurityTask().execute(task, self._no_op_commit_checkpoint)
        return paths

    def _descendants(self):
        return (self.subdossier, self.subdocument, self.document, self.mail_eml)

    def test_updates_descendants_if_queued_object_is_up_to_date(self):
        grant_role(self.dossier)
        self.dossier.reindexObject(idxs=['allowedRolesAndUsers'])

        paths = self._execute(self.dossier.UID())

        self.assertNotIn('/'.join(self.dossier.getPhysicalPath()), paths)
        for obj in self._descendants():
            self.assertTrue(is_principal_indexed(obj), obj)

    def test_updates_queued_object_if_outdated(self):
        grant_role(self.dossier)

        paths = self._execute(self.dossier.UID())

        self.assertIn('/'.join(self.dossier.getPhysicalPath()), paths)
        self.assertTrue(is_principal_indexed(self.dossier))

    def test_does_not_write_if_everything_is_up_to_date(self):
        self._execute(self.dossier.UID())

        self.assertEqual([], self._execute(self.dossier.UID()))

    def test_skip_self_leaves_queued_object_untouched(self):
        grant_role(self.dossier)

        self._execute(self.dossier.UID(), skip_self=True)

        self.assertFalse(is_principal_indexed(self.dossier))
        for obj in self._descendants():
            self.assertTrue(is_principal_indexed(obj), obj)

    def test_updates_grandchild_below_up_to_date_child(self):
        grant_role(self.dossier)
        self.dossier.reindexObject(idxs=['allowedRolesAndUsers'])
        self.subdossier.reindexObject(idxs=['allowedRolesAndUsers'])

        paths = self._execute(self.dossier.UID())

        self.assertNotIn('/'.join(self.subdossier.getPhysicalPath()), paths)
        self.assertTrue(is_principal_indexed(self.subdocument))

    def test_skips_subobjects_which_are_not_catalog_aware(self):
        item = SimpleItem()
        item.id = 'not-catalog-aware'
        self.dossier._setObject(item.id, item, suppress_events=True)
        grant_role(self.dossier)

        paths = self._execute(self.dossier.UID())

        self.assertNotIn(
            '/'.join(self.dossier[item.id].getPhysicalPath()), paths)
        self.assertTrue(is_principal_indexed(self.document))

    def test_updates_all_descendants_when_releasing_memory_in_batches(self):
        import opengever.bgtasks.reindex_object_security as module
        grant_role(self.dossier)
        batch_size = module.BATCH_SIZE
        module.BATCH_SIZE = 2
        try:
            with patch.object(IndexQueue, 'reindex', deferred_reindex):
                self._execute(self.dossier.UID())
                # Flushed during the walk, not only at the end of the transaction
                self.assertLess(getQueue().length(), module.BATCH_SIZE)
                processQueue()
        finally:
            module.BATCH_SIZE = batch_size

        for obj in self._descendants():
            self.assertTrue(is_principal_indexed(obj), obj)

    def test_execute_skips_missing_object_without_raising(self):
        paths = self._execute(u'nonexistent-uid-0000-0000-000000000000')

        self.assertEqual([], paths)


class TestReindexObjectSecurityTaskSolr(SolrIntegrationTestCase):

    def test_updates_descendants_in_solr(self):
        self.login(self.regular_user)
        grant_role(self.dossier)
        self.dossier.reindexObject(idxs=['allowedRolesAndUsers'])
        self.commit_solr()
        self.assertNotIn(
            INDEXED_PRINCIPAL,
            solr_data_for(self.document, 'allowedRolesAndUsers'))

        task = BackgroundTask()
        task.task_arguments = json.dumps({u'uid': self.dossier.UID()})
        ReindexObjectSecurityTask().execute(task, lambda data: None)
        self.commit_solr()

        for obj in (self.subdossier, self.document, self.mail_eml):
            self.assertIn(
                INDEXED_PRINCIPAL,
                solr_data_for(obj, 'allowedRolesAndUsers'), obj)
