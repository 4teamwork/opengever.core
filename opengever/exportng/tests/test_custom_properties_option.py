# -*- coding: utf-8 -*-
from opengever.exportng.tests.layer import EXPORTNG_DB_INTEGRATION_TESTING
from opengever.testing import IntegrationTestCase


CONTRACT = u'IDocumentMetadata.document_type.contract'


class TestCustomPropertiesOption(IntegrationTestCase):

    layer = EXPORTNG_DB_INTEGRATION_TESTING

    def setUp(self):
        super(TestCustomPropertiesOption, self).setUp()
        # Import lazily: the db module reads the DSN at import time, which is
        # set by the layer.
        from opengever.exportng.db import metadata
        from opengever.exportng.sync import Syncer
        metadata.drop_all()
        metadata.clear()
        Syncer().create_tables()
        self.metadata = metadata
        self.login(self.manager)

    def fetch_rows(self, table_name):
        from opengever.exportng.db import engine
        table = self.metadata.tables[table_name]
        with engine.connect() as conn:
            return {row['objexternalkey']: dict(row.items())
                    for row in conn.execute(table.select()).fetchall()}

    def sync(self, with_dossier_custom_properties=False,
             with_document_custom_properties=False):
        from opengever.exportng import catalog
        catalog.DossierSyncer(
            with_custom_properties=with_dossier_custom_properties).sync()
        catalog.SubdossierSyncer(
            with_custom_properties=with_dossier_custom_properties).sync()
        catalog.DocumentSyncer(
            with_custom_properties=with_document_custom_properties).sync()

    def category_rows(self, table_name):
        rows = self.fetch_rows(table_name)
        return {key: (row['objcategory'], row['customfieldsjson'])
                for key, row in rows.items()}

    def test_not_exported_by_default(self):
        self.sync()
        for table in ('dossiers', 'subdossiers', 'documents'):
            for key, value in self.category_rows(table).items():
                self.assertEqual((None, None), value, (table, key))

    def test_document_type_exported_with_document_option(self):
        self.sync(with_document_custom_properties=True)
        documents = self.category_rows('documents')
        self.assertEqual(CONTRACT, documents[u'createtreatydossiers000000000002'][0])
        for table in ('dossiers', 'subdossiers'):
            for key, value in self.category_rows(table).items():
                self.assertEqual((None, None), value, (table, key))

    def test_dossier_option_does_not_affect_documents(self):
        self.sync(with_dossier_custom_properties=True)
        documents = self.category_rows('documents')
        self.assertEqual((None, None), documents[u'createtreatydossiers000000000002'])

    def test_both_options(self):
        self.sync(with_dossier_custom_properties=True,
                  with_document_custom_properties=True)
        documents = self.category_rows('documents')
        self.assertEqual(CONTRACT, documents[u'createtreatydossiers000000000002'][0])
