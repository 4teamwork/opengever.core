# -*- coding: utf-8 -*-
from datetime import datetime
from opengever.base.model import create_session
from opengever.exportng.tests.base import OGDSSyncerTestMixin
from opengever.meeting.model import AgendaItem
from opengever.meeting.model import Meeting
from opengever.meeting.model import Member
from opengever.meeting.model import Proposal
from opengever.testing import IntegrationTestCase


RPK = u'createcommittees0000000000000002'
MEETING_DOSSIER = u'createmeetings000000000000000003'
EXCERPT = u'createmeetings000000000000000004'
PARTICIPANT_1 = u'g.woelfl@example.com'
PARTICIPANT_2 = u'jens-wendler@example.com'
ABSENTEE = u'h.schoeller@example.org'
SUBMITTED_PROPOSAL = u'createtreatydossiers000000000005'
DRAFT_PROPOSAL = u'createtreatydossiers000000000009'
DECIDED_PROPOSAL = u'createtreatydossiers000000000013'
ORIGINAL_DOSSIER = u'createtreatydossiers000000000001'
ISSUER = u'robert.ziegler@gever.local'


def delete_rows(model, *conditions):
    """Delete rows without the ORM cascades (foreign keys are not enforced)."""
    create_session().execute(model.__table__.delete().where(*conditions))


def meeting_row(number, title, start, end, modified, state=u'IN_PREPARATION',
                dossier=None):
    return {
        'objexternalkey': u'meeting-{}'.format(number),
        'objsubject': title,
        'mbegin': start,
        'mend': end,
        'mlocation': u'B\xfcren an der Aare',
        'mcommittee': RPK,
        'mdossier': dossier,
        'mtimezone': u'Europe/Zurich',
        'mmeetingstate': state,
        'objcreatedat': None,
        'objmodifiedat': modified,
        'objsecsecurity': [],
        'objsecchange': [],
        'objsecread': [],
    }


class TestMeetingSyncer(OGDSSyncerTestMixin, IntegrationTestCase):

    syncer_class_name = 'MeetingSyncer'

    def expected_rows(self):
        rows = [
            meeting_row(
                1, u'9. Sitzung der Rechnungspr\xfcfungskommission',
                datetime(2016, 9, 12, 17, 30), datetime(2016, 9, 12, 19, 0),
                datetime(2016, 8, 31, 15, 13, 33)),
            meeting_row(
                2, u'8. Sitzung der Rechnungspr\xfcfungskommission',
                datetime(2016, 7, 17, 17, 30), datetime(2016, 7, 17, 18, 30),
                datetime(2016, 8, 31, 15, 17, 33),
                state=u'CLOSED', dossier=MEETING_DOSSIER),
            meeting_row(
                3, u'7. Sitzung der Rechnungspr\xfcfungskommission',
                datetime(2015, 7, 17, 17, 30), datetime(2015, 7, 17, 18, 30),
                datetime(2016, 8, 31, 15, 21, 33)),
        ]
        # The cancelled meeting (meeting-4) is not exported.
        return {
            'meetings': {row['objexternalkey']: row for row in rows},
            'meeting_links': {},
        }

    def modify(self):
        Meeting.query.get(1).title = u'Foo Bar'

    def modified_rows(self):
        row = self.expected_rows()['meetings'][u'meeting-1']
        return {'meetings': {u'meeting-1': dict(row, objsubject=u'Foo Bar')}}

    def delete(self):
        Meeting.query.get(3).workflow_state = 'cancelled'

    def deleted_rows(self):
        return {'meetings': [u'meeting-3']}

    def test_reappearing_meeting_is_undeleted(self):
        self.sync()
        meeting = Meeting.query.get(3)
        meeting.workflow_state = 'cancelled'
        self.sync()
        self.assertTrue(self.fetch_rows()['meetings'][u'meeting-3']['_deleted'])

        meeting.workflow_state = 'pending'
        self.sync()

        rows = self.fetch_rows()['meetings']
        self.assertEqual(3, len(rows))
        self.assertFalse(rows[u'meeting-3']['_deleted'])
        self.assertEqual(
            self.expected_rows()['meetings'][u'meeting-3'],
            self.data_of(rows[u'meeting-3']))


class TestMeetingParticipantsSyncer(OGDSSyncerTestMixin, IntegrationTestCase):

    syncer_class_name = 'MeetingParticipantsSyncer'

    def expected_rows(self):
        rows = {}
        # The cancelled meeting (meeting-4) is not exported.
        for number in range(1, 4):
            meeting = u'meeting-{}'.format(number)
            for participant, attendance in [(PARTICIPANT_1, True),
                                            (PARTICIPANT_2, True),
                                            (ABSENTEE, False)]:
                rows[(meeting, participant)] = {
                    'meeting': meeting,
                    'participant': participant,
                    'role': None,
                    'attendance': attendance,
                }
        return {'meeting_participants': rows}

    def modify(self):
        meeting = Meeting.query.get(1)
        meeting.participants.append(Member.query.filter_by(email=ABSENTEE).one())

    def modified_rows(self):
        key = (u'meeting-1', ABSENTEE)
        row = self.expected_rows()['meeting_participants'][key]
        # The absentee is the presidency of the meeting
        return {'meeting_participants': {
            key: dict(row, attendance=True, role=u'Vorsitz')}}

    def delete(self):
        Meeting.query.get(3).workflow_state = 'cancelled'

    def deleted_rows(self):
        return {'meeting_participants': [
            (u'meeting-3', PARTICIPANT_1),
            (u'meeting-3', PARTICIPANT_2),
            (u'meeting-3', ABSENTEE),
        ]}


class TestAgendaItemSyncer(OGDSSyncerTestMixin, IntegrationTestCase):

    syncer_class_name = 'AgendaItemSyncer'

    def expected_rows(self):
        link = {
            'id': 1,
            'agendaitem': u'agendaitem-1',
            'document': EXCERPT,
            'attributedefinitiontarget': u'aimeetingminutesword',
        }
        return {
            'agendaitems': {u'agendaitem-1': {
                'objexternalkey': u'agendaitem-1',
                'objprimaryrelated': u'meeting-2',
                'objsubject': u'Initialvertrag f\xfcr Bearbeitung',
                'aistate': u'DONE',
                'aiproposal': DECIDED_PROPOSAL,
                'mdossier': MEETING_DOSSIER,
                '_sort_key': 1,
                '_is_subheading': False,
                'objcreatedat': None,
                'objmodifiedat': None,
            }},
            # Keyed by all columns, sorted by name
            'agendaitem_links': {
                (u'agendaitem-1', u'aimeetingminutesword', EXCERPT, 1): link,
            },
        }

    def modify(self):
        AgendaItem.query.get(1).workflow_state = 'pending'

    def modified_rows(self):
        row = self.expected_rows()['agendaitems'][u'agendaitem-1']
        return {'agendaitems': {u'agendaitem-1': dict(row, aistate=u'OPEN')}}

    def delete(self):
        delete_rows(AgendaItem, AgendaItem.agenda_item_id == 1)

    def deleted_rows(self):
        return {
            'agendaitems': [u'agendaitem-1'],
            'agendaitem_links': [
                (u'agendaitem-1', u'aimeetingminutesword', EXCERPT, 1)],
        }


def proposal_row(uid, title, committee, state, created, agendaitem=None):
    return {
        'objexternalkey': uid,
        'pcommittee': committee,
        'objname': title,
        'pstate': state,
        'objcreatedby': ISSUER,
        'pproposedby': ISSUER,
        'poriginaldossier': ORIGINAL_DOSSIER,
        'pagendaitem': agendaitem,
        'objcreatedat': created,
        'objmodifiedat': created,
    }


def proposal_link(proposal, target, document):
    """Key and row of a proposal link, keyed by all columns sorted by name."""
    return (target, document, None, proposal), {
        'id': None,
        'proposal': proposal,
        'document': document,
        'attributedefinitiontarget': target,
    }


class TestProposalSyncer(OGDSSyncerTestMixin, IntegrationTestCase):

    syncer_class_name = 'ProposalSyncer'

    def expected_rows(self):
        proposals = [
            proposal_row(
                SUBMITTED_PROPOSAL, u'Vertr\xe4ge', RPK, u'SUBMITTED',
                datetime(2016, 8, 31, 16, 9, 33)),
            proposal_row(
                DRAFT_PROPOSAL, u'Antrag f\xfcr Kreiselbau',
                u'createcommittees0000000000000004', u'IN_PREPARATION',
                datetime(2016, 8, 31, 16, 13, 33)),
            proposal_row(
                DECIDED_PROPOSAL, u'Initialvertrag f\xfcr Bearbeitung', RPK,
                u'DECIDED', datetime(2016, 8, 31, 16, 15, 33),
                agendaitem=u'agendaitem-1'),
        ]
        links = [
            proposal_link(SUBMITTED_PROPOSAL, u'pproposaldocument',
                          u'createtreatydossiers000000000006'),
            proposal_link(SUBMITTED_PROPOSAL, u'poriginaldocument',
                          u'createtreatydossiers000000000004'),
            proposal_link(SUBMITTED_PROPOSAL, u'pdocuments',
                          u'createtreatydossiers000000000007'),
            proposal_link(DRAFT_PROPOSAL, u'pproposaldocument',
                          u'createtreatydossiers000000000010'),
            proposal_link(DRAFT_PROPOSAL, u'poriginaldocument',
                          u'createtreatydossiers000000000010'),
            proposal_link(DECIDED_PROPOSAL, u'pproposaldocument',
                          u'createtreatydossiers000000000014'),
            proposal_link(DECIDED_PROPOSAL, u'poriginaldocument',
                          u'createtreatydossiers000000000012'),
        ]
        return {
            'proposals': {row['objexternalkey']: row for row in proposals},
            'proposal_links': dict(links),
        }

    def draft_proposal_model(self):
        return Proposal.query.filter_by(workflow_state='pending').one()

    def modify(self):
        self.draft_proposal_model().title = u'Foo Bar'

    def modified_rows(self):
        row = self.expected_rows()['proposals'][DRAFT_PROPOSAL]
        return {'proposals': {DRAFT_PROPOSAL: dict(row, objname=u'Foo Bar')}}

    def delete(self):
        delete_rows(Proposal, Proposal.proposal_id
                    == self.draft_proposal_model().proposal_id)

    def deleted_rows(self):
        return {
            'proposals': [DRAFT_PROPOSAL],
            'proposal_links': [
                proposal_link(DRAFT_PROPOSAL, u'pproposaldocument',
                              u'createtreatydossiers000000000010')[0],
                proposal_link(DRAFT_PROPOSAL, u'poriginaldocument',
                              u'createtreatydossiers000000000010')[0],
            ],
        }
