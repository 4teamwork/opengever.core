from ftw.mail.mail import IMail
from mock import patch
from opengever.api.field_deserializers import TUSUploadNamedField
from opengever.document.document import IDocumentSchema
from opengever.testing import IntegrationTestCase
from plone.namedfile.file import NamedBlobFile
from plone.restapi.interfaces import IFieldDeserializer
from tempfile import NamedTemporaryFile
from zope.component import getMultiAdapter
from zope.schema.interfaces import RequiredMissing


DOCX_CONTENT_TYPE = ('application/vnd.openxmlformats-officedocument.'
                     'wordprocessingml.document')


def raise_on_data_access(self):
    raise AssertionError('NamedBlobFile.data must not be accessed')


class TestGeverNamedFieldDeserializer(IntegrationTestCase):

    def deserialize(self, field, context, value):
        deserializer = getMultiAdapter(
            (field, context, self.request), IFieldDeserializer)
        return deserializer(value)

    def deserialize_tempfile(self, field, context, content, filename,
                             content_type):
        tmpfile = NamedTemporaryFile()
        try:
            tmpfile.write(content)
            tmpfile.seek(0)
            data_property = property(raise_on_data_access,
                                     NamedBlobFile._setData)
            with patch.object(NamedBlobFile, 'data', data_property):
                value = self.deserialize(field, context, {
                    'data': tmpfile,
                    'filename': filename,
                    'content-type': content_type,
                })
        finally:
            tmpfile.close()
        return value

    def test_document_file_with_file_object_data_is_not_read_for_validation(self):
        self.login(self.regular_user)
        value = self.deserialize_tempfile(
            IDocumentSchema['file'], self.document, 'Some content',
            u'v\xe4rtrag.docx', DOCX_CONTENT_TYPE)

        self.assertIsInstance(value, NamedBlobFile)
        self.assertEqual('Some content', value.open().read())
        self.assertEqual(u'v\xe4rtrag.docx', value.filename)
        self.assertEqual(DOCX_CONTENT_TYPE, value.contentType)

    def test_mail_message_with_file_object_data_is_not_read_for_validation(self):
        self.login(self.regular_user)
        value = self.deserialize_tempfile(
            IMail['message'], self.mail_eml, 'Subject: Hello\n\nWorld',
            u'hello.eml', 'message/rfc822')

        self.assertIsInstance(value, NamedBlobFile)
        self.assertEqual('Subject: Hello\n\nWorld', value.open().read())
        self.assertEqual(u'hello.eml', value.filename)
        self.assertEqual('message/rfc822', value.contentType)

    def test_string_data_is_still_fully_validated(self):
        self.login(self.regular_user)
        field = IDocumentSchema['file']
        with patch.object(field, 'validate') as validate:
            value = self.deserialize(field, self.document, {
                'data': 'Some content',
                'filename': u'vertrag.docx',
                'content-type': 'application/octet-stream',
            })

        validate.assert_called_once_with(value)
        self.assertEqual('Some content', value.data)

    def test_required_missing_is_raised_for_empty_value(self):
        self.login(self.regular_user)
        field = IMail['message']
        with patch.object(field, 'required', True):
            with self.assertRaises(RequiredMissing):
                self.deserialize(field, self.mail_eml, {
                    'data': '',
                    'filename': u'hello.eml',
                    'content-type': 'message/rfc822',
                })

    def test_light_validation_raises_required_missing_for_missing_value(self):
        field = IMail['message']
        with patch.object(field, 'required', True):
            light_field = TUSUploadNamedField(field)

        with self.assertRaises(RequiredMissing):
            light_field.validate(field.missing_value)

    def test_uses_light_validation_for_file_object_data(self):
        self.login(self.regular_user)
        tmpfile = NamedTemporaryFile()
        self.addCleanup(tmpfile.close)
        tmpfile.write('Some content')
        tmpfile.seek(0)
        deserializer = getMultiAdapter(
            (IDocumentSchema['file'], self.document, self.request),
            IFieldDeserializer)
        deserializer({'data': tmpfile, 'filename': u'vertrag.txt',
                      'content-type': 'text/plain'})

        self.assertIsInstance(deserializer.field, TUSUploadNamedField)
