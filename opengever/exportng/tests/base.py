# -*- coding: utf-8 -*-
from datetime import datetime
from ftw.testing import freeze
from opengever.exportng.tests.layer import EXPORTNG_DB_INTEGRATION_TESTING
import pytz


SYSTEM_COLUMNS = ('_modified_at', '_deleted', '_imported_at', '_objaddress')

SYNC_1 = datetime(2026, 5, 20, 14, 30, tzinfo=pytz.utc)
MODIFIED = datetime(2026, 5, 21, 18, 0, tzinfo=pytz.utc)
SYNC_2 = datetime(2026, 5, 22, 8, 0, tzinfo=pytz.utc)
SYNC_3 = datetime(2026, 5, 23, 8, 0, tzinfo=pytz.utc)


class SyncerTestMixin(object):
    """Generic tests for subclasses of `CatalogSyncer`.

    Combine with `IntegrationTestCase` and implement the hooks below:

    - `syncer_class_name`: name of the syncer class in `opengever.exportng.catalog`.
    - `expected_rows()`: `{row_key: {column: value}}` for every row
      that has to be exported. Contains all mapped columns, without the
      system columns (`_modified_at`, `_deleted`, ...).
    - `object_to_modify()` / `modify(obj)`: modify an exported object so that
      it is reindexed, `modified_columns` are the resulting changed columns.
    - `object_to_delete()`: an exported object that may be deleted.

    The sync is always run with a new syncer instance, so no state is shared
    between consecutive syncs.
    """

    layer = EXPORTNG_DB_INTEGRATION_TESTING

    syncer_class_name = None
    modified_columns = {}

    def setUp(self):
        super(SyncerTestMixin, self).setUp()
        # Import lazily: the db module reads the DSN at import time, which is
        # set by the layer.
        from opengever.exportng.db import metadata
        from opengever.exportng.sync import Syncer
        metadata.drop_all()
        metadata.clear()
        Syncer().create_tables()
        self.metadata = metadata
        self.login(self.manager)

    # Hooks

    def expected_rows(self):
        raise NotImplementedError

    def object_to_modify(self):
        raise NotImplementedError

    def modify(self, obj):
        raise NotImplementedError

    def object_to_delete(self):
        raise NotImplementedError

    def delete(self, obj):
        from plone import api
        api.content.delete(obj=obj, check_linkintegrity=False)

    # Helpers

    def row_key(self, row):
        """Key of a row in `expected_rows()` and `fetch_rows()`."""
        return row['objexternalkey']

    def keys_of(self, obj):
        """Keys of all rows exported for `obj`."""
        return [obj.UID()]

    def new_syncer(self):
        from opengever.exportng import catalog
        return getattr(catalog, self.syncer_class_name)()

    def sync(self, at=None):
        if at is None:
            self.new_syncer().sync()
        else:
            with freeze(at):
                self.new_syncer().sync()

    def fetch_rows(self):
        """Returns all rows (including deleted ones) by objexternalkey."""
        from opengever.exportng.db import engine
        table = self.metadata.tables[self.new_syncer().table]
        with engine.connect() as conn:
            return {self.row_key(dict(row.items())): dict(row.items())
                    for row in conn.execute(table.select()).fetchall()}

    def data_of(self, row):
        return {k: v for k, v in row.items() if k not in SYSTEM_COLUMNS}

    # Tests

    def test_initial_sync_exports_all_objects(self):
        self.assertEqual({}, self.fetch_rows())

        self.sync()

        rows = self.fetch_rows()
        self.assertItemsEqual(self.expected_rows().keys(), rows.keys())
        for key, row in rows.items():
            self.assertFalse(row['_deleted'], key)
            self.assertIsNotNone(row['_modified_at'], key)
            self.assertIsNone(row['_imported_at'], key)
            self.assertIsNone(row['_objaddress'], key)

    def test_all_attributes_are_exported_as_expected(self):
        self.sync()

        rows = self.fetch_rows()
        for key, expected in self.expected_rows().items():
            self.assertEqual(expected, self.data_of(rows[key]), key)

    def test_all_mapped_columns_are_covered_by_expectations(self):
        columns = set(attr.col_name for attr in self.new_syncer().serializer.mapping)
        for key, expected in self.expected_rows().items():
            self.assertEqual(columns, set(expected.keys()), key)

    def test_consecutive_sync_without_changes_changes_nothing(self):
        self.sync(SYNC_1)
        before = self.fetch_rows()

        self.sync(SYNC_2)

        self.assertEqual(before, self.fetch_rows())

    def test_consecutive_sync_updates_only_modified_objects(self):
        self.sync(SYNC_1)
        before = self.fetch_rows()

        obj = self.object_to_modify()
        keys = self.keys_of(obj)
        with freeze(MODIFIED):
            self.modify(obj)
        self.sync(SYNC_2)

        after = self.fetch_rows()
        self.assertItemsEqual(before.keys(), after.keys())
        for other in set(before) - set(keys):
            self.assertEqual(before[other], after[other], other)

        for key in keys:
            expected = dict(self.data_of(before[key]), **self.modified_columns)
            self.assertEqual(expected, self.data_of(after[key]))
            self.assertGreater(after[key]['_modified_at'], before[key]['_modified_at'])
            self.assertFalse(after[key]['_deleted'])

        # The modification is not exported again
        self.sync(SYNC_3)
        self.assertEqual(after, self.fetch_rows())

    def test_deleted_objects_are_marked_as_deleted(self):
        self.sync(SYNC_1)
        before = self.fetch_rows()

        obj = self.object_to_delete()
        keys = self.keys_of(obj)
        self.delete(obj)
        self.sync(SYNC_2)

        after = self.fetch_rows()
        # Rows are kept, only flagged
        self.assertItemsEqual(before.keys(), after.keys())
        for key in keys:
            self.assertTrue(after[key]['_deleted'])
            self.assertEqual(self.data_of(before[key]), self.data_of(after[key]))
        for other in set(before) - set(keys):
            self.assertEqual(before[other], after[other], other)

        # Consecutive syncs keep it deleted
        self.sync(SYNC_3)
        self.assertEqual(after, self.fetch_rows())


DELETED = object()


class OGDSSyncerTestMixin(object):
    """Generic tests for subclasses of `OGDSSyncer`.

    Combine with `IntegrationTestCase` and implement the hooks below:

    - `syncer_class_name`: name of the syncer class in `opengever.exportng.ogds`.
    - `expected_rows()`: `{tablename: {row_key: {column: value}}}` for every
      row that has to be exported, for the main and all additional tables of
      the syncer. Contains all mapped columns, without the system columns.
    - `modify()` / `modified_rows()`: change OGDS data, and the resulting
      `{tablename: {row_key: data}}` of every row added or changed by it.
      Use `DELETED` as data for rows which are flagged as deleted.
    - `delete()` / `deleted_rows()`: delete OGDS data, and the resulting
      `{tablename: [row_key, ...]}` of the rows flagged as deleted.

    The row key is the value of the key column if the table has one key
    column, else a tuple of the key columns' values (see `key_columns`).
    """

    layer = EXPORTNG_DB_INTEGRATION_TESTING

    syncer_class_name = None

    def setUp(self):
        super(OGDSSyncerTestMixin, self).setUp()
        # Import lazily: the db module reads the DSN at import time, which is
        # set by the layer.
        from opengever.exportng.db import metadata
        from opengever.exportng.sync import Syncer
        metadata.drop_all()
        metadata.clear()
        Syncer().create_tables()
        self.metadata = metadata
        self.login(self.manager)

    # Hooks

    def expected_rows(self):
        raise NotImplementedError

    def modify(self):
        raise NotImplementedError

    def modified_rows(self):
        raise NotImplementedError

    def delete(self):
        raise NotImplementedError

    def deleted_rows(self):
        raise NotImplementedError

    # Helpers

    @property
    def syncer_class(self):
        from opengever.exportng import ogds
        return getattr(ogds, self.syncer_class_name)

    def new_syncer(self):
        from opengever.exportng.db import engine
        return self.syncer_class(engine, self.metadata)

    def mappings(self):
        """Mapping of every table of the syncer, by table name."""
        serializer = self.syncer_class.serializer
        mappings = {self.syncer_class.table: serializer.mapping}
        mappings.update(serializer.additional_mappings)
        return mappings

    def key_columns(self, tablename):
        if tablename == self.syncer_class.table and self.syncer_class.sql_keys:
            return list(self.syncer_class.sql_keys)
        return sorted(attr.col_name for attr in self.mappings()[tablename])

    def row_key(self, tablename, row):
        keys = self.key_columns(tablename)
        if len(keys) == 1:
            return row[keys[0]]
        return tuple(row[key] for key in keys)

    def sync(self, at=None):
        if at is None:
            self.new_syncer().sync()
        else:
            with freeze(at):
                self.new_syncer().sync()

    def fetch_rows(self):
        """All rows (including deleted ones) by table name and row key."""
        from opengever.exportng.db import engine
        result = {}
        for tablename in self.mappings():
            table = self.metadata.tables[tablename]
            with engine.connect() as conn:
                rows = [dict(row.items())
                        for row in conn.execute(table.select()).fetchall()]
            result[tablename] = {self.row_key(tablename, row): row for row in rows}
            self.assertEqual(len(rows), len(result[tablename]),
                             'Duplicate rows in {}'.format(tablename))
        return result

    def data_of(self, row):
        return {k: v for k, v in row.items() if k not in SYSTEM_COLUMNS}

    def set_imported(self, when):
        """Simulate the consumer marking all rows as imported."""
        from opengever.exportng.db import engine
        for tablename in self.mappings():
            table = self.metadata.tables[tablename]
            with engine.begin() as conn:
                # Keep `_modified_at`, which is updated by default.
                conn.execute(table.update().values(
                    _imported_at=when, _objaddress=u'imported',
                    _modified_at=table.c._modified_at))

    # Tests

    def test_initial_sync_exports_all_items(self):
        for tablename, rows in self.fetch_rows().items():
            self.assertEqual({}, rows, tablename)

        self.sync()

        rows = self.fetch_rows()
        expected = self.expected_rows()
        self.assertItemsEqual(self.mappings().keys(), expected.keys())
        for tablename, expected_rows in expected.items():
            self.assertItemsEqual(
                expected_rows.keys(), rows[tablename].keys(), tablename)
            for key, row in rows[tablename].items():
                self.assertFalse(row['_deleted'], key)
                self.assertIsNotNone(row['_modified_at'], key)
                self.assertIsNone(row['_imported_at'], key)
                self.assertIsNone(row['_objaddress'], key)

    def test_all_attributes_are_exported_as_expected(self):
        self.sync()

        rows = self.fetch_rows()
        for tablename, expected_rows in self.expected_rows().items():
            for key, expected in expected_rows.items():
                self.assertEqual(
                    expected, self.data_of(rows[tablename][key]),
                    (tablename, key))

    def test_all_mapped_columns_are_covered_by_expectations(self):
        mappings = self.mappings()
        for tablename, expected_rows in self.expected_rows().items():
            columns = set(attr.col_name for attr in mappings[tablename])
            for key, expected in expected_rows.items():
                self.assertEqual(columns, set(expected.keys()), (tablename, key))

    def test_consecutive_sync_without_changes_changes_nothing(self):
        self.sync(SYNC_1)
        before = self.fetch_rows()

        self.sync(SYNC_2)

        self.assertEqual(before, self.fetch_rows())

    def test_consecutive_sync_updates_only_modified_rows(self):
        self.sync(SYNC_1)
        self.set_imported(datetime(2026, 5, 21, 8, 0))
        before = self.fetch_rows()

        with freeze(MODIFIED):
            self.modify()
        self.sync(SYNC_2)

        after = self.fetch_rows()
        changes = self.modified_rows()
        self.assertTrue(any(changes.values()), 'modified_rows() is empty')
        for tablename in self.mappings():
            changed = changes.get(tablename, {})
            self.assertItemsEqual(
                set(before[tablename]) | set(changed), after[tablename].keys(),
                tablename)
            for key in set(before[tablename]) - set(changed):
                self.assertEqual(
                    before[tablename][key], after[tablename][key],
                    (tablename, key))
            for key, data in changed.items():
                row = after[tablename][key]
                old = before[tablename].get(key)
                if data is DELETED:
                    self.assertTrue(row['_deleted'], (tablename, key))
                    self.assertEqual(self.data_of(old), self.data_of(row))
                else:
                    self.assertFalse(row['_deleted'], (tablename, key))
                    self.assertEqual(data, self.data_of(row), (tablename, key))
                if old is not None:
                    self.assertGreater(row['_modified_at'], old['_modified_at'])
                    # State of the consumer is kept
                    self.assertEqual(old['_imported_at'], row['_imported_at'])
                    self.assertEqual(old['_objaddress'], row['_objaddress'])

        # The modification is not exported again
        self.sync(SYNC_3)
        self.assertEqual(after, self.fetch_rows())

    def test_deleted_items_are_marked_as_deleted(self):
        self.sync(SYNC_1)
        self.set_imported(datetime(2026, 5, 21, 8, 0))
        before = self.fetch_rows()

        self.delete()
        self.sync(SYNC_2)

        after = self.fetch_rows()
        deleted = self.deleted_rows()
        self.assertTrue(any(deleted.values()), 'deleted_rows() is empty')
        for tablename in self.mappings():
            keys = deleted.get(tablename, [])
            # Rows are kept, only flagged
            self.assertItemsEqual(
                before[tablename].keys(), after[tablename].keys(), tablename)
            for key in keys:
                old, row = before[tablename][key], after[tablename][key]
                self.assertTrue(row['_deleted'], (tablename, key))
                self.assertEqual(self.data_of(old), self.data_of(row))
                self.assertGreater(row['_modified_at'], old['_modified_at'])
                # State of the consumer is kept
                self.assertEqual(old['_imported_at'], row['_imported_at'])
                self.assertEqual(old['_objaddress'], row['_objaddress'])
            for key in set(before[tablename]) - set(keys):
                self.assertEqual(
                    before[tablename][key], after[tablename][key],
                    (tablename, key))

        # Consecutive syncs keep it deleted
        self.sync(SYNC_3)
        self.assertEqual(after, self.fetch_rows())
