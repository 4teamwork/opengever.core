from AccessControl import Unauthorized
from OFS.CopySupport import _cb_decode
from OFS.CopySupport import _cb_encode
from OFS.CopySupport import CopyError
from OFS.CopySupport import ResourceLockedError
from opengever.base.security import run_as_user
from opengever.bgtasks.task import BaseBackgroundTask
from opengever.bgtasks.task import register_task_type
from opengever.locking.lock import MOVE_LOCK
from plone import api
from plone.locking.interfaces import ILockable
from plone.locking.interfaces import ITTWLockable
from plone.uuid.interfaces import IUUID
import logging


logger = logging.getLogger('opengever.bgtasks')

TASK_TYPE = u'move-objects'


def paste_clipboard(destination, clipboard):
    """Paste a `manage_cutObjects()` clipboard into `destination`.

    `manage_pasteObjects` limits the clipboard to 8192 bytes, which a move
    of many items (or items with long ids) exceeds. The clipboard passed
    here is always built server-side (and, for queued moves, read from the
    trusted `background_tasks` table), never taken from a request or
    cookie, so it is pasted without a size limit. `_pasteObjects` still
    performs the paste-time permission checks (`_verifyObjectPaste` and the
    source access checks).
    """
    destination._pasteObjects(clipboard, cb_maxsize=0)


class MoveObjectsTask(BaseBackgroundTask):

    task_type = TASK_TYPE

    def execute(self, task, commit_checkpoint):
        args = self.get_arguments(task)
        destination_uid = args.get(u'destination_uid')
        clipboard = args.get(u'clipboard')
        user_id = args.get(u'user_id')
        object_uids = args.get(u'object_uids') or []

        try:
            if not destination_uid or not clipboard or not user_id:
                logger.warning(
                    u'Missing destination_uid, clipboard or user_id, skipping '
                    u'move_objects')
                return

            catalog = api.portal.get_tool('portal_catalog')
            results = catalog.unrestrictedSearchResults(UID=destination_uid)
            if not results:
                logger.warning(
                    u'Destination %s not found in catalog, skipping '
                    u'move_objects' % destination_uid)
                return

            try:
                destination = results[0]._unrestrictedGetObject()
            except Exception:
                logger.warning(
                    u'Could not retrieve destination %s, skipping '
                    u'move_objects' % destination_uid)
                return

            if destination is None:
                logger.warning(
                    u'getObject() returned None for %s, skipping '
                    u'move_objects' % destination_uid)
                return

            member = api.user.get(userid=user_id)
            real_user = member.getUser() if member is not None else None
            if real_user is None:
                # Never fall through to pasting as the worker's own (system)
                # user - that would bypass the paste-time permission checks
                # in _pasteObjects (_verifyObjectPaste) entirely.
                logger.warning(
                    u'Queuing user %s could not be resolved, skipping '
                    u'move_objects' % user_id)
                return

            real_user = real_user.__of__(api.portal.get().acl_users)

            checkpoint = self.get_checkpoint(task) or {}
            clipboard = checkpoint.get(u'clipboard') or clipboard
            object_uids = checkpoint.get(u'object_uids', object_uids)

            try:
                op, paths = _cb_decode(clipboard.encode('ascii'), maxsize=0)
            except Exception:
                logger.warning(
                    u'Invalid clipboard, skipping move_objects')
                return

            total = len(paths)
            paths = list(paths)
            object_uids = list(object_uids)
            while paths:
                path = paths.pop(0)
                single_clipboard = _cb_encode((op, [path]))
                moved_uid = self._get_uid(destination, path)

                with run_as_user(real_user):
                    try:
                        paste_clipboard(destination, single_clipboard)
                    except (ValueError, CopyError, ResourceLockedError,
                            Unauthorized) as exc:
                        # These are expected, non-retryable paste-time
                        # failures (e.g. pasting a checked-out document, or
                        # the queuing user lacking Add/access permission at
                        # the destination or source). Retrying would not help
                        # and would only generate noisy Sentry reports for
                        # conditions that are deliberately not reported when
                        # raised synchronously. The object is skipped, the
                        # remaining ones are still moved.
                        logger.warning(
                            u'Paste of %s into %s failed, skipping: %s' % (
                                u'/'.join(path), destination_uid, exc))

                if moved_uid in object_uids:
                    object_uids.remove(moved_uid)
                    self._release_locks([moved_uid])

                commit_checkpoint(
                    {u'clipboard': _cb_encode((op, paths)),
                     u'object_uids': object_uids},
                    total - len(paths), total)
        finally:
            self._release_locks(object_uids)

    def _get_uid(self, destination, path):
        try:
            obj = destination.getPhysicalRoot().unrestrictedTraverse(path)
        except Exception:
            return None
        return IUUID(obj, None)

    def cleanup_after_failure(self, task):
        """Release MOVE_LOCK once the task failed for good.

        The worker aborted the transaction, which also rolled back the
        release in the `finally` of `execute()`. While retries remain, the
        lock is kept so the objects cannot be queued for another move.
        """
        args = self.get_arguments(task)
        checkpoint = self.get_checkpoint(task) or {}
        self._release_locks(
            checkpoint.get(u'object_uids', args.get(u'object_uids')) or [])

    def _release_locks(self, object_uids):
        if not object_uids:
            return
        catalog = api.portal.get_tool('portal_catalog')
        for object_uid in object_uids:
            results = catalog.unrestrictedSearchResults(UID=object_uid)
            if not results:
                logger.warning(
                    u'Could not find object %s to unlock after '
                    u'move_objects' % object_uid)
                continue
            for brain in results:
                obj = brain._unrestrictedGetObject()
                if obj is not None and ITTWLockable.providedBy(obj) and ILockable(obj).locked():
                    ILockable(obj).unlock(MOVE_LOCK)


register_task_type(TASK_TYPE, MoveObjectsTask)
