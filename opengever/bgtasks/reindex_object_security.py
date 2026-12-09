from collective.indexing.queue import processQueue
from opengever.bgtasks.task import BaseBackgroundTask
from opengever.bgtasks.task import register_task_type
from Products.CMFCore.interfaces import ICatalogAware
from Products.CMFCore.utils import getToolByName
from zope.component.hooks import getSite
import logging
import transaction


logger = logging.getLogger('opengever.bgtasks')

TASK_TYPE = u'reindex-object-security'

# Number of visited objects after which memory is released
BATCH_SIZE = 1000


def walk_subtree(obj):
    """Yield obj and all its catalog aware descendants.
    """
    # objectValues() also returns e.g. placeful workflow policy objects
    if not ICatalogAware.providedBy(obj):
        return

    yield obj
    for subobj in obj.objectValues():
        for descendant in walk_subtree(subobj):
            yield descendant


def reindex_subtree_security(catalog, obj, skip_self=False):
    """Update the outdated security indexes of obj and all its descendants.

    Unlike ftw.solr's recursive_index_security this never stops early: obj
    has usually been reindexed already when the task runs, which says nothing
    about its descendants.
    """
    from ftw.solr.patches import is_index_up_to_date

    for count, item in enumerate(walk_subtree(obj), 1):
        # The first item is obj itself
        if not (skip_self and count == 1):
            outdated = [
                name for name in item._cmf_security_indexes
                if not is_index_up_to_date(catalog, item, name)]
            if outdated:
                item.reindexObject(idxs=outdated)

        if count % BATCH_SIZE == 0:
            # Release the queued objects and pending changes, so that they
            # can be evicted from the ZODB cache.
            processQueue()
            transaction.savepoint(optimistic=True)
            catalog._p_jar.cacheGC()


class ReindexObjectSecurityTask(BaseBackgroundTask):

    task_type = TASK_TYPE

    def execute(self, task, commit_checkpoint):
        args = self.get_arguments(task)
        uid = args.get(u'uid')
        skip_self = args.get(u'skip_self', False)

        if not uid:
            logger.warning(u'No uid in task arguments, skipping reindexObjectSecurity')
            return

        site = getSite()
        if site is None:
            logger.warning(
                u'No site available, skipping reindexObjectSecurity for %s' % uid)
            return

        catalog = getToolByName(site, 'portal_catalog', None)
        if catalog is None:
            logger.warning(
                u'portal_catalog not found, skipping reindexObjectSecurity for %s' % uid)
            return

        results = catalog.unrestrictedSearchResults(UID=uid)
        if not results:
            logger.warning(
                u'Object %s not found in catalog, skipping reindexObjectSecurity' % uid)
            return

        try:
            obj = results[0]._unrestrictedGetObject()
        except Exception:
            logger.warning(
                u'Could not retrieve object %s, skipping reindexObjectSecurity' % uid)
            return

        if obj is None:
            logger.warning(
                u'getObject() returned None for %s, skipping reindexObjectSecurity' % uid)
            return

        reindex_subtree_security(catalog, obj, skip_self=skip_self)


register_task_type(TASK_TYPE, ReindexObjectSecurityTask)
