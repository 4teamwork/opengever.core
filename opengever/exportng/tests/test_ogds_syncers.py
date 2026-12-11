# -*- coding: utf-8 -*-
from datetime import datetime
from opengever.base.model import create_session
from opengever.exportng.tests.base import DELETED
from opengever.exportng.tests.base import OGDSSyncerTestMixin
from opengever.meeting.model import Member
from opengever.meeting.model import Membership
from opengever.ogds.models.group import Group
from opengever.ogds.models.user import User
from opengever.testing import IntegrationTestCase


RPK = u'createcommittees0000000000000002'
VER = u'createcommittees0000000000000004'
REPOFOLDER = u'createrepositorytree000000000004'


def user_row(email, firstname, lastname, active=True):
    return {
        'email': email,
        'firstname': firstname,
        'lastname': lastname,
        'active': active,
    }


def group_row(groupname, title, active=True):
    return {
        'groupname': groupname,
        'title': title,
        'active': active,
    }


class TestUserSyncer(OGDSSyncerTestMixin, IntegrationTestCase):

    syncer_class_name = 'UserSyncer'

    def expected_rows(self):
        rows = [
            user_row(u'', u'', u''),
            user_row(u'beatrice.schrodinger@gever.local', u'B\xe9atrice', u'Schr\xf6dinger'),
            user_row(u'committee.secretary@example.com', u'C\xf6mmittee', u'Secretary'),
            user_row(u'david.meier@gever.local', u'David', u'Meier'),
            user_row(u'faivel.fruhling@gever.local', u'F\xe4ivel', u'Fr\xfchling'),
            user_row(u'foo@example.com', u'K\xe4thi', u'B\xe4rfuss'),
            user_row(u'franzi.muller@gever.local', u'Fr\xe4nzi', u'M\xfcller'),
            user_row(u'fridolin.hugentobler@gever.local', u'Fridolin', u'Hugentobler'),
            user_row(u'gunther.frohlich@gever.local', u'G\xfcnther', u'Fr\xf6hlich'),
            user_row(u'hans.peter@gever.local', u'Hans', u'Peter'),
            user_row(u'herbert@jager.com', u'Herbert', u'J\xe4ger'),
            user_row(u'james.bond@gever.local', u'James', u'B\xf6nd'),
            user_row(u'jurgen.fischer@gever.local', u'J\xfcrgen', u'Fischer'),
            user_row(u'jurgen.konig@gever.local', u'J\xfcrgen', u'K\xf6nig'),
            user_row(u'lucklicher.laser@gever.local', u'L\xfccklicher', u'L\xe4ser'),
            user_row(u'maja.harzig@gever.local', u'Maja', u'H\xe4rzig'),
            user_row(u'nicole.kohler@gever.local', u'Nicole', u'Kohler'),
            user_row(u'propertysheets.manager@gever.local', u'PropertySheets', u'Manager'),
            user_row(u'ramon.flucht@gever.local', u'Ramon', u'Flucht'),
            user_row(u'robert.ziegler@gever.local', u'Robert', u'Ziegler'),
            user_row(u'service.user@gever.local', u'Service', u'User'),
            user_row(u'test@example.org', u'Inactive', u'User', active=False),
            user_row(u'webaction.manager@gever.local', u'WebAction', u'Manager'),
        ]
        return {'users': {row['email']: row for row in rows}}

    def modify(self):
        user = User.query.filter_by(email=u'foo@example.com').one()
        user.firstname = u'Foo'
        user.active = False

    def modified_rows(self):
        return {'users': {
            u'foo@example.com': user_row(
                u'foo@example.com', u'Foo', u'B\xe4rfuss', active=False),
        }}

    def delete(self):
        session = create_session()
        session.delete(User.query.filter_by(email=u'test@example.org').one())
        session.flush()

    def deleted_rows(self):
        return {'users': [u'test@example.org']}

    def test_new_users_are_added(self):
        self.sync()
        user = User.query.filter_by(email=u'foo@example.com').one()
        user.email = u'new@example.com'

        self.sync()

        rows = self.fetch_rows()['users']
        self.assertTrue(rows[u'foo@example.com']['_deleted'])
        self.assertFalse(rows[u'new@example.com']['_deleted'])
        self.assertEqual(
            user_row(u'new@example.com', u'K\xe4thi', u'B\xe4rfuss'),
            self.data_of(rows[u'new@example.com']))

    def test_reappearing_user_is_undeleted(self):
        self.sync()
        user = User.query.filter_by(email=u'foo@example.com').one()
        user.email = u'new@example.com'
        self.sync()
        user.email = u'foo@example.com'

        self.sync()

        rows = self.fetch_rows()['users']
        self.assertFalse(rows[u'foo@example.com']['_deleted'])
        self.assertTrue(rows[u'new@example.com']['_deleted'])


class TestGroupSyncer(OGDSSyncerTestMixin, IntegrationTestCase):

    syncer_class_name = 'GroupSyncer'

    def expected_rows(self):
        rows = [
            group_row(u'committee_rpk_group', u'Gruppe Rechnungspr\xfcfungskommission'),
            group_row(u'committee_ver_group', u'Gruppe Kommission f\xfcr Verkehr'),
            group_row(u'fa_inbox_users', u'fa Inbox Users Group'),
            group_row(u'fa_users', u'fa Users Group'),
            group_row(u'projekt_a', u'Projekt A'),
            group_row(u'projekt_b', u'Projekt B'),
            # The fixture's title is double encoded
            group_row(u'projekt_laeaer', u'Projekt L\xc3\xa4\xc3\xa4r'),
            group_row(u'rk_inbox_users', u'rk Inbox Users Group'),
            group_row(u'rk_users', u'rk Users Group'),
        ]
        return {'groups': {row['groupname']: row for row in rows}}

    def modify(self):
        Group.query.filter_by(groupname=u'projekt_a').one().title = u'Foo'

    def modified_rows(self):
        return {'groups': {u'projekt_a': group_row(u'projekt_a', u'Foo')}}

    def delete(self):
        # Teams reference the group, delete it without the ORM cascade.
        create_session().execute(
            Group.__table__.delete().where(Group.groupname == u'projekt_b'))

    def deleted_rows(self):
        return {'groups': [u'projekt_b']}


def committee_row(uid, title, created, modified):
    return {
        'objexternalkey': uid,
        'objname': title,
        'cdeactivated': False,
        'cmeetingdossierlocation': REPOFOLDER,
        'cmeetingminutestype': u'WORD',
        'objcreatedat': created,
        'objmodifiedat': modified,
        'objsecsecurity': [],
        'objsecchange': [],
        'objsecread': [],
    }


class TestCommitteeSyncer(OGDSSyncerTestMixin, IntegrationTestCase):

    syncer_class_name = 'CommitteeSyncer'

    def expected_rows(self):
        rows = [
            committee_row(
                RPK, u'Rechnungspr\xfcfungskommission',
                datetime(2016, 8, 31, 12, 7, 33), datetime(2016, 8, 31, 16, 15, 33)),
            committee_row(
                VER, u'Kommission f\xfcr Verkehr',
                datetime(2016, 8, 31, 12, 33, 33), datetime(2016, 8, 31, 12, 33, 33)),
        ]
        return {'committees': {row['objexternalkey']: row for row in rows}}

    def modify(self):
        self.empty_committee.load_model().workflow_state = 'inactive'

    def modified_rows(self):
        row = self.expected_rows()['committees'][VER]
        return {'committees': {VER: dict(row, cdeactivated=True)}}

    def delete(self):
        session = create_session()
        session.delete(self.empty_committee.load_model())
        session.flush()

    def deleted_rows(self):
        return {'committees': [VER]}


class TestCommitteeMemberSyncer(OGDSSyncerTestMixin, IntegrationTestCase):

    syncer_class_name = 'CommitteeMemberSyncer'

    def expected_rows(self):
        rows = {}
        for email in [u'g.woelfl@example.com', u'h.schoeller@example.org',
                      u'jens-wendler@example.com', u'pablo-neruda@example.com']:
            rows[(RPK, email, None)] = {
                'committee': RPK,
                'participant': email,
                'role': None,
            }
        return {'committee_participants': rows}

    def membership(self, email):
        member = Member.query.filter_by(email=email).one()
        return Membership.query.filter_by(member=member).one()

    def modify(self):
        self.membership(u'g.woelfl@example.com').role = u'Pr\xe4sident'

    def modified_rows(self):
        # Rows are identified by all their columns, a changed row is
        # therefore replaced by a new one.
        return {'committee_participants': {
            (RPK, u'g.woelfl@example.com', None): DELETED,
            (RPK, u'g.woelfl@example.com', u'Pr\xe4sident'): {
                'committee': RPK,
                'participant': u'g.woelfl@example.com',
                'role': u'Pr\xe4sident',
            },
        }}

    def delete(self):
        session = create_session()
        session.delete(self.membership(u'pablo-neruda@example.com'))
        session.flush()

    def deleted_rows(self):
        return {'committee_participants': [
            (RPK, u'pablo-neruda@example.com', None)]}
