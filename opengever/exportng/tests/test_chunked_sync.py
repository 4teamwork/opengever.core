# -*- coding: utf-8 -*-
from opengever.exportng.tests.layer import EXPORTNG_DB_INTEGRATION_TESTING
from opengever.testing import IntegrationTestCase
from sqlalchemy.sql.expression import true


class TestChunkedSync(IntegrationTestCase):
    """Chunks are written immediately and a failing chunk is skipped."""

    layer = EXPORTNG_DB_INTEGRATION_TESTING

    def setUp(self):
        super(TestChunkedSync, self).setUp()
        from opengever.exportng.db import metadata
        from opengever.exportng.sync import Syncer
        metadata.drop_all()
        metadata.clear()
        Syncer().create_tables()
        self.metadata = metadata
        self.login(self.manager)

    def new_syncer(self):
        from opengever.exportng import catalog
        return catalog.FileplanEntrySyncer()

    def sync(self):
        self.new_syncer().sync()

    def fetch_rows(self):
        from opengever.exportng.db import engine
        table = self.metadata.tables['fileplanentries']
        with engine.connect() as conn:
            return {row['objexternalkey']: dict(row.items())
                    for row in conn.execute(table.select()).fetchall()}

    def fail_on(self, failing_uid):
        from opengever.exportng import catalog
        original = catalog.FileplanEntrySerializer.data

        def data(serializer):
            if serializer.obj.UID() == failing_uid:
                raise ValueError('boom')
            return original(serializer)
        return data

    def active_uids(self):
        return set(key for key, row in self.fetch_rows().items()
                   if not row['_deleted'])

    def test_chunks_before_a_failing_one_are_written_and_sync_resumes(self):
        from opengever.exportng import catalog
        from opengever.exportng.db import engine
        self.sync()
        all_uids = self.active_uids()
        self.assertGreater(len(all_uids), 1)
        table = self.metadata.tables['fileplanentries']
        with engine.begin() as conn:
            conn.execute(table.delete())

        original_size = catalog.CHUNK_SIZE
        catalog.CHUNK_SIZE = 1
        failing_uid = sorted(all_uids)[0]
        try:
            original = catalog.FileplanEntrySerializer.data
            catalog.FileplanEntrySerializer.data = self.fail_on(failing_uid)
            try:
                self.new_syncer().sync()
            finally:
                catalog.FileplanEntrySerializer.data = original

            self.assertEqual(all_uids - set([failing_uid]), self.active_uids())

            # The next sync picks up the object which failed.
            self.new_syncer().sync()
            self.assertEqual(all_uids, self.active_uids())
        finally:
            catalog.CHUNK_SIZE = original_size

    def test_failing_update_chunk_does_not_prevent_other_updates(self):
        from opengever.exportng import catalog
        self.sync()
        uids = sorted(self.active_uids())
        old_titles = {k: r['fcstitle'] for k, r in self.fetch_rows().items()}
        original = catalog.FileplanEntrySerializer.data

        def data(serializer):
            if serializer.obj.UID() == uids[0]:
                raise ValueError('boom')
            row = original(serializer)
            row['fcstitle'] = {u'de': u'Updated'}
            return row

        original_size = catalog.CHUNK_SIZE
        catalog.CHUNK_SIZE = 1
        catalog.FileplanEntrySerializer.data = data
        try:
            self.new_syncer().update_objects(set(uids))
        finally:
            catalog.FileplanEntrySerializer.data = original
            catalog.CHUNK_SIZE = original_size

        rows = self.fetch_rows()
        self.assertEqual(old_titles[uids[0]], rows[uids[0]]['fcstitle'])
        for uid in uids[1:]:
            self.assertEqual({u'de': u'Updated'}, rows[uid]['fcstitle'])

    def test_deleting_flags_objects_chunk_wise(self):
        from opengever.exportng import catalog
        from opengever.exportng.db import engine
        self.sync()
        table = self.metadata.tables['fileplanentries']
        uids = sorted(self.active_uids())
        original_size = catalog.CHUNK_SIZE
        catalog.CHUNK_SIZE = 1
        try:
            self.new_syncer().delete_objects(set(uids))
        finally:
            catalog.CHUNK_SIZE = original_size
        with engine.connect() as conn:
            deleted = conn.execute(table.select().where(
                table.c._deleted == true())).fetchall()
        self.assertEqual(len(uids), len(deleted))


class TestDeletedFlagOfNewRows(IntegrationTestCase):
    """New rows are not flagged as deleted, also in reflected tables."""

    layer = EXPORTNG_DB_INTEGRATION_TESTING

    def setUp(self):
        super(TestDeletedFlagOfNewRows, self).setUp()
        from opengever.exportng.db import metadata
        from opengever.exportng.sync import Syncer
        metadata.drop_all()
        metadata.clear()
        Syncer().create_tables()
        # Simulate an existing database: reflected tables carry no
        # client side defaults.
        metadata.clear()
        metadata.reflect()
        self.metadata = metadata
        self.login(self.manager)

    def test_new_rows_of_reflected_tables_are_not_deleted(self):
        from opengever.exportng import catalog
        from opengever.exportng.db import engine
        table = self.metadata.tables['fileplanentries']
        self.assertIsNone(table.c._deleted.default)

        catalog.FileplanEntrySyncer().sync()

        with engine.connect() as conn:
            rows = conn.execute(table.select()).fetchall()
        self.assertGreater(len(rows), 0)
        self.assertEqual([False] * len(rows), [r['_deleted'] for r in rows])

    def test_deleted_column_has_a_server_default(self):
        from opengever.exportng.db import engine
        table = self.metadata.tables['subdossiers']
        with engine.begin() as conn:
            conn.execute(table.insert(), [{'objexternalkey': u'x'}])
            row = conn.execute(table.select()).fetchone()
        self.assertIs(False, row['_deleted'])
