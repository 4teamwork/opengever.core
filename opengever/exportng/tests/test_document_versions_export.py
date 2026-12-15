# -*- coding: utf-8 -*-
from ftw.builder import Builder
from ftw.builder import create
from ftw.testing import freeze
from mock import patch
from opengever.exportng.tests.base import MODIFIED
from opengever.exportng.tests.base import SYNC_1
from opengever.exportng.tests.base import SYNC_2
from opengever.exportng.tests.base import SYNC_3
from opengever.exportng.tests.base import SYSTEM_COLUMNS
from opengever.exportng.tests.layer import EXPORTNG_DB_INTEGRATION_TESTING
from opengever.testing import IntegrationTestCase
from opengever.testing.helpers import create_document_version
from ZODB.blob import Blob
import hashlib
import os
import shutil
import tempfile


def stable_blob_path(test):
    def committed(blob):
        blob_file = blob.open('r')
        try:
            data = blob_file.read()
        finally:
            blob_file.close()
        path = os.path.join(test.blob_dir, hashlib.sha1(data).hexdigest())
        if not os.path.exists(path):
            with open(path, 'wb') as stable_file:
                stable_file.write(data)
        return path
    return committed


class TestDocumentVersionsExport(IntegrationTestCase):
    """Tests for the `document_versions` table, filled by the document syncer.

    Rows are identified by `objexternalkey` and `version`.
    """

    layer = EXPORTNG_DB_INTEGRATION_TESTING

    def setUp(self):
        super(TestDocumentVersionsExport, self).setUp()
        # Import lazily: the db module reads the DSN at import time, which is
        # set by the layer.
        from opengever.exportng.db import metadata
        from opengever.exportng.sync import Syncer
        metadata.drop_all()
        metadata.clear()
        Syncer().create_tables()
        self.metadata = metadata
        self.login(self.manager)
        self.uid = self.document.UID()

        # Blobs created in a test are never "committed" in the sense of ZODB,
        # because the test layer keeps them in a savepoint, and the path of
        # their file changes. Use a stable copy named after the content.
        self.blob_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.blob_dir)
        patcher = patch.object(Blob, 'committed', stable_blob_path(self))
        patcher.start()
        self.addCleanup(patcher.stop)

    def sync(self, at):
        from opengever.exportng.catalog import DocumentSyncer
        with freeze(at):
            DocumentSyncer().sync()

    def modify(self, obj):
        with freeze(MODIFIED):
            obj.reindexObject()

    def versions(self, *uids):
        """Rows (deleted ones included) of the given documents, by version,
        without the system columns, except for `_deleted` and `_uploaded_at`.
        """
        from opengever.exportng.db import engine
        table = self.metadata.tables['document_versions']
        with engine.connect() as conn:
            rows = [dict(row.items()) for row in conn.execute(
                table.select()).fetchall()]
        return sorted(
            ({k: v for k, v in row.items()
              if k not in SYSTEM_COLUMNS or k in ('_deleted', '_uploaded_at')}
             for row in rows if row['objexternalkey'] in (uids or [self.uid])),
            key=lambda row: (row['objexternalkey'], row['version']))

    def system_column(self, column, version):
        from opengever.exportng.db import engine
        table = self.metadata.tables['document_versions']
        with engine.connect() as conn:
            return conn.execute(table.select().where(
                (table.c.objexternalkey == self.uid)
                & (table.c.version == version))).fetchone()[column]

    def test_initial_sync_exports_the_current_file_as_version(self):
        self.sync(SYNC_1)

        rows = self.versions()
        self.assertEqual([0], [row['version'] for row in rows])
        self.assertEqual(u'Vertraegsentwurf.docx', rows[0]['filename'])
        self.assertFalse(rows[0]['_deleted'])

    def test_update_exports_new_versions_once(self):
        self.sync(SYNC_1)
        before = self.versions()

        create_document_version(self.document, 1, data='ONE')
        create_document_version(self.document, 2, data='TWO')
        self.modify(self.document)
        self.sync(SYNC_2)

        after = self.versions()
        self.assertEqual(
            [u'Vertraegsentwurf.docx'] * len(after),
            [row['filename'] for row in after])
        self.assertGreater(len(after), len(before))
        self.assertEqual(
            sorted(set(row['version'] for row in after)),
            [row['version'] for row in after])

        self.sync(SYNC_3)
        self.assertEqual(after, self.versions())

    def test_update_replaces_changed_version_row(self):
        self.sync(SYNC_1)
        self.assertEqual(1, len(self.versions()))

        self.document.file.filename = u'renamed.docx'
        self.modify(self.document)
        self.sync(SYNC_2)

        rows = self.versions()
        self.assertEqual([u'renamed.docx'], [row['filename'] for row in rows])

    def test_update_keeps_state_of_unchanged_version_rows(self):
        from datetime import datetime
        from opengever.exportng.db import engine
        create_document_version(self.document, 1, data='ONE')
        self.sync(SYNC_1)
        table = self.metadata.tables['document_versions']
        uploaded = datetime(2026, 5, 21, 1, 2, 3)
        with engine.connect() as conn:
            conn.execute(table.update().values(_uploaded_at=uploaded))
        versions = self.versions()

        create_document_version(self.document, 2, data='TWO')
        self.modify(self.document)
        self.sync(SYNC_2)

        after = self.versions()
        self.assertEqual(versions, after[:len(versions)])
        self.assertGreater(len(after), len(versions))
        self.assertEqual(uploaded, self.system_column('_uploaded_at', 0))

    def test_update_keeps_rows_of_other_documents(self):
        other = create(Builder('document').within(self.empty_dossier)
                       .titled(u'Other').with_dummy_content())
        self.sync(SYNC_1)
        before = self.versions(other.UID())
        self.assertEqual(1, len(before))

        create_document_version(self.document, 1, data='ONE')
        self.modify(self.document)
        self.sync(SYNC_2)

        self.assertEqual(before, self.versions(other.UID()))

    def test_delete_flags_versions(self):
        from plone import api
        other = create(Builder('document').within(self.empty_dossier)
                       .titled(u'Other').with_dummy_content())
        create_document_version(self.document, 1, data='ONE')
        self.sync(SYNC_1)
        before = self.versions()
        other_before = self.versions(other.UID())

        api.content.delete(obj=self.document, check_linkintegrity=False)
        self.sync(SYNC_2)

        self.assertEqual(
            [dict(row, _deleted=True) for row in before], self.versions())
        self.assertEqual(other_before, self.versions(other.UID()))
