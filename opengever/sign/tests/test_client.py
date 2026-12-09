from ftw.bumblebee.hashing import get_conversion_access_token
from ftw.bumblebee.tests.helpers import DOCX_CHECKSUM
from opengever.sign.client import SignServiceClient
from opengever.testing import IntegrationTestCase
from requests.exceptions import HTTPError
from zope.testing.loggingsupport import InstalledHandler
import logging
import os
import re
import requests_mock


DEFAULT_MOCK_RESPONSE = {
    'id': '1',
    'redirect_url': 'http://external.example.org/signing-requests/123',
}

TOKEN = '<access-token>'


@requests_mock.Mocker()
class TestSigningClient(IntegrationTestCase):

    def setUp(self):
        super(TestSigningClient, self).setUp()
        self.log_handler = InstalledHandler('opengever.sign')
        self.addCleanup(self.log_handler.uninstall)

    def logged_messages(self):
        return [record.getMessage() for record in self.log_handler.records]

    def tearDown(self):
        os.environ['BUMBLEBEE_PUBLIC_URL'] = 'http://bumblebee.local/'
        if 'SIGN_SERVICE_GEVER_URL' in os.environ:
            del os.environ['SIGN_SERVICE_GEVER_URL']

    def test_add_a_signing_job(self, mocker):
        self.login(self.regular_user)

        mocker.post(re.compile('/signing-jobs'), json=DEFAULT_MOCK_RESPONSE)

        editors = ['foo@example.com']
        response = SignServiceClient().queue_signing(
            self.document, TOKEN, editors)

        request_json = mocker.last_request.json()
        request_json['bumblebee_access_token'] = '<bumblebee_access_token>'
        request_json['bumblebee_convert_url'] = request_json['bumblebee_convert_url'].split('?')[0]

        self.assertDictEqual(
            {
                u'access_token': u'<access-token>',
                u'bumblebee_access_token': u'<bumblebee_access_token>',
                u'bumblebee_app_id': u'local',
                u'bumblebee_convert_url': u'http://bumblebee.local/YnVtYmxlYmVl/api/v3/convert',
                u'document_uid': u'createtreatydossiers000000000002',
                u'document_url': u'http://nohost/plone/ordnungssystem/fuhrung/vertrage-und-vereinbarungen/dossier-1/document-14', # noqa
                u'download_url': u'http://nohost/plone/bumblebee_download?checksum={}&uuid=createtreatydossiers000000000002'.format(DOCX_CHECKSUM), # noqa
                u'editors': ['foo@example.com'],
                u'title': u'Vertr\xe4gsentwurf',
                u'upload_url': u'http://nohost/plone/ordnungssystem/fuhrung/vertrage-und-vereinbarungen/dossier-1/document-14/@upload-signed-pdf', # noqa
                u'update_url': u'http://nohost/plone/ordnungssystem/fuhrung/vertrage-und-vereinbarungen/dossier-1/document-14/@update-pending-signing-job', # noqa
            },
            request_json)

        self.assertDictEqual(DEFAULT_MOCK_RESPONSE, response)

    def test_abort_signing_job(self, mocker):
        self.login(self.regular_user)

        mocker.delete(re.compile('/signing-jobs/123'))

        response = SignServiceClient().abort_signing('123')

        self.assertEqual(200, response.status_code)

    def test_get_backoff_status(self, mocker):
        self.login(self.regular_user)
        mocker.get(re.compile('/signing-jobs/123/backoff_status'),
                   json={'scheduled_poll_time': '2024-02-18T16:00:00'})

        backoff_status = SignServiceClient().get_backoff_status('123')

        self.assertEqual({'scheduled_poll_time': '2024-02-18T16:00:00'}, backoff_status)

    def test_can_use_a_different_gever_callback_url(self, mocker):
        self.login(self.regular_user)
        os.environ['SIGN_SERVICE_GEVER_URL'] = "http://example.com/mygever"

        mocker.post(re.compile('/signing-jobs'), json=DEFAULT_MOCK_RESPONSE)

        response = SignServiceClient().queue_signing(
            self.document, TOKEN, [])

        request_json = mocker.last_request.json()
        request_json['bumblebee_access_token'] = '<bumblebee_access_token>'
        request_json['bumblebee_convert_url'] = request_json['bumblebee_convert_url'].split('?')[0]

        self.assertDictEqual(
            {
                u'access_token': u'<access-token>',
                u'bumblebee_access_token': u'<bumblebee_access_token>',
                u'bumblebee_app_id': u'local',
                u'bumblebee_convert_url': u'http://bumblebee.local/YnVtYmxlYmVl/api/v3/convert',
                u'document_uid': u'createtreatydossiers000000000002',
                u'document_url': u'http://example.com/mygever/ordnungssystem/fuhrung/vertrage-und-vereinbarungen/dossier-1/document-14', # noqa
                u'download_url': u'http://nohost/plone/bumblebee_download?checksum={}&uuid=createtreatydossiers000000000002'.format(DOCX_CHECKSUM), # noqa
                u'editors': [],
                u'title': u'Vertr\xe4gsentwurf',
                u'upload_url': u'http://example.com/mygever/ordnungssystem/fuhrung/vertrage-und-vereinbarungen/dossier-1/document-14/@upload-signed-pdf', # noqa
                u'update_url': u'http://example.com/mygever/ordnungssystem/fuhrung/vertrage-und-vereinbarungen/dossier-1/document-14/@update-pending-signing-job', # noqa
            },
            request_json)

        self.assertDictEqual(DEFAULT_MOCK_RESPONSE, response)

    def test_queue_signing_logs_error_response_body(self, mocker):
        self.login(self.regular_user)

        error_body = {
            'type': 'validation_error',
            'errors': [
                {'code': 'max_length',
                 'detail': 'Ensure this field has no more than 255 characters.',
                 'attr': 'upload_url'},
                {'code': 'max_length',
                 'detail': 'Ensure this field has no more than 255 characters.',
                 'attr': 'update_url'},
            ]}
        mocker.post(re.compile('/signing-jobs'), status_code=400, json=error_body)

        with self.assertRaises(HTTPError):
            SignServiceClient().queue_signing(self.document, TOKEN, [])

        self.assertEqual(1, len(self.log_handler.records))
        record = self.log_handler.records[0]
        self.assertEqual(logging.ERROR, record.levelno)

        message = record.getMessage()
        self.assertIn(self.document.absolute_url(), message)
        self.assertIn(self.document.UID(), message)
        self.assertIn('status 400', message)
        self.assertIn('max_length', message)
        self.assertIn('upload_url', message)
        self.assertIn('update_url', message)

        self.assertNotIn(TOKEN, message)
        self.assertNotIn(get_conversion_access_token(), message)
        self.assertNotIn('access_token', message)

    def test_queue_signing_truncates_long_error_response_body(self, mocker):
        self.login(self.regular_user)

        mocker.post(re.compile('/signing-jobs'), status_code=400,
                    text='a' * 1000 + 'b' * 4000)

        with self.assertRaises(HTTPError):
            SignServiceClient().queue_signing(self.document, TOKEN, [])

        message, = self.logged_messages()
        self.assertTrue(message.endswith(': ' + 'a' * 1000), message[-50:])
        self.assertNotIn('b', message.split(': ')[-1])

    def test_queue_signing_logs_nothing_on_success(self, mocker):
        self.login(self.regular_user)

        mocker.post(re.compile('/signing-jobs'), json=DEFAULT_MOCK_RESPONSE)
        SignServiceClient().queue_signing(self.document, TOKEN, [])

        self.assertEqual([], self.logged_messages())

    def test_get_backoff_status_logs_error_response_body(self, mocker):
        self.login(self.regular_user)
        mocker.get(re.compile('/signing-jobs/123/backoff_status'),
                   status_code=404, json={'detail': 'Not found.'})

        with self.assertRaises(HTTPError):
            SignServiceClient().get_backoff_status('123')

        message, = self.logged_messages()
        self.assertIn('signing job 123', message)
        self.assertIn('status 404', message)
        self.assertIn('Not found.', message)
