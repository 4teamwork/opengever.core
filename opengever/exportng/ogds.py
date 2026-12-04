# -*- coding: utf-8 -*-
from Acquisition import aq_parent
from collections import OrderedDict
from datetime import date
from datetime import datetime
from DateTime import DateTime
from opengever.base.exceptions import InvalidOguidIntIdPart
from opengever.exportng.utils import Attribute
from opengever.exportng.utils import garbage_collect
from opengever.exportng.utils import timer
from opengever.exportng.utils import userid_to_email
from opengever.meeting.model import AgendaItem
from opengever.meeting.model import Committee
from opengever.meeting.model import Meeting
from opengever.meeting.model import Membership
from opengever.meeting.model import Proposal
from opengever.ogds.models.group import Group
from opengever.ogds.models.user import User
from plone.app.uuid.utils import uuidToObject
from sqlalchemy import and_
from sqlalchemy import bindparam
from zope.component.hooks import getSite
import logging


logger = logging.getLogger('opengever.exportng')


class OGDSItemSerializer(object):

    has_many = False
    mapping = []
    additional_mappings = {}

    def __init__(self, item):
        self.item = item

    def data(self):
        data = {}
        for attr in self.mapping:
            getter = getattr(self, attr.name, None)
            if getter is not None:
                value = getter()
            else:
                value = getattr(self.item, attr.name)
            data[attr.col_name] = value
        return data

    def as_datetime(self, value):
        if callable(value):
            value = value()
        if isinstance(value, date):
            value = datetime.combine(value, datetime.min.time())
        elif isinstance(value, DateTime):
            value = value.asdatetime().replace(tzinfo=None)
        return value


class OGDSSyncer(object):
    """Syncs OGDS items into the export tables.

    Existing rows are kept: new items are inserted, rows whose exported data
    changed are updated and rows of vanished items are flagged as deleted.
    Rows are identified by `sql_keys`, or by all their mapped columns if
    `sql_keys` is None. The additional tables of the serializer (link tables)
    are always identified by all their mapped columns.
    """

    filter = None
    sql_keys = None

    def __init__(self, engine, metadata):
        self.engine = engine
        self.metadata = metadata
        self.site = getSite()

    def get_sql_rows(self, tablename):
        table = self.metadata.tables[tablename]
        with self.engine.connect() as conn:
            return [dict(row.items())
                    for row in conn.execute(table.select()).fetchall()]

    def get_ogds_items(self):
        distinct_attr = getattr(self.model, self.key)
        query = self.model.query
        if self.filter is not None:
            query = query.filter(self.filter)
        return query.distinct(distinct_attr).all()

    def serialize(self):
        """Returns the rows of the main and the additional tables."""
        total_time = timer()
        lap_time = timer()
        counter = 0

        rows = {self.table: []}
        for tablename in self.serializer.additional_mappings:
            rows[tablename] = []
        ogds_items = self.get_ogds_items()
        ogds_items_len = len(ogds_items)
        logger.info('Exporting %s %s...', ogds_items_len, self.table)
        for item in ogds_items:
            serializer = self.serializer(item)
            if serializer.has_many:
                rows[self.table].extend(serializer.data())
            else:
                rows[self.table].append(serializer.data())
            for tablename in self.serializer.additional_mappings:
                rows[tablename].extend(serializer.additional_data(tablename))

            counter += 1
            if counter % 100 == 0:
                logger.info(
                    '%d of %d items processed (%.2f %%), last batch in %s',
                    counter, ogds_items_len, 100 * float(counter) / ogds_items_len, next(lap_time),
                )
                garbage_collect(self.site)
        logger.info('Processed %d items in %s.', counter, next(total_time))
        return rows

    def sync(self):
        rows = self.serialize()
        self.sync_table(
            self.table, self.serializer.mapping, self.sql_keys, rows[self.table])
        for tablename, mapping in self.serializer.additional_mappings.items():
            self.sync_table(tablename, mapping, None, rows[tablename])

    def sync_table(self, tablename, mapping, keys, rows):
        table = self.metadata.tables[tablename]
        columns = sorted(attr.col_name for attr in mapping)
        if keys is None:
            keys = columns

        def key_of(row):
            return tuple(row[key] for key in keys)

        ogds_rows = OrderedDict()
        for row in rows:
            row = normalize_row(row, columns)
            ogds_rows[key_of(row)] = row

        sql_rows = {}
        for row in self.get_sql_rows(tablename):
            key = key_of(row)
            # Prefer a row which is not deleted, if there are duplicates.
            if key not in sql_rows or sql_rows[key]['_deleted']:
                sql_rows[key] = row

        now = datetime.now()
        inserts = []
        updates = []
        deletes = []
        for key, row in ogds_rows.items():
            sql_row = sql_rows.get(key)
            if sql_row is None:
                inserts.append(dict(row, _modified_at=now, _deleted=False))
            elif sql_row['_deleted'] or any(
                    row[column] != sql_row[column] for column in columns):
                update = dict(row, _modified_at=now, _deleted=False)
                update.update(key_params(keys, key))
                updates.append(update)
        for key, sql_row in sql_rows.items():
            if key not in ogds_rows and not sql_row['_deleted']:
                delete = {'_modified_at': now, '_deleted': True}
                delete.update(key_params(keys, key))
                deletes.append(delete)

        condition = and_(*[
            table.c[key].isnot_distinct_from(bindparam(key_param(key)))
            for key in keys])
        with self.engine.begin() as conn:
            if inserts:
                conn.execute(table.insert(), inserts)
            if updates:
                conn.execute(table.update().where(condition), updates)
            if deletes:
                conn.execute(table.update().where(condition), deletes)
        logger.info('Added %s: %s, updated: %s, deleted: %s',
                    tablename, len(inserts), len(updates), len(deletes))


def key_param(key):
    return 'k_{}'.format(key)


def key_params(keys, values):
    return {key_param(key): value for key, value in zip(keys, values)}


def normalize_value(value):
    """Normalizes a value to how it is read back from the database."""
    if isinstance(value, str):
        return value.decode('utf-8')
    if isinstance(value, datetime) and value.tzinfo is not None:
        # Keep the wall-clock time, like `as_datetime` of the serializers.
        return value.replace(tzinfo=None)
    if isinstance(value, (list, tuple)):
        return [normalize_value(item) for item in value]
    return value


def normalize_row(row, columns):
    return {column: normalize_value(row.get(column)) for column in columns}


class UserSerializer(OGDSItemSerializer):

    mapping = [
        Attribute('email', 'email', 'varchar'),
        Attribute('firstname', 'firstname', 'varchar'),
        Attribute('lastname', 'lastname', 'varchar'),
        Attribute('active', 'active', 'boolean'),
    ]


class UserSyncer(OGDSSyncer):

    table = 'users'
    sql_keys = ('email',)
    model = User
    key = 'email'
    serializer = UserSerializer


class GroupSerializer(OGDSItemSerializer):

    mapping = [
        Attribute('groupname', 'groupname', 'varchar'),
        Attribute('title', 'title', 'varchar'),
        Attribute('active', 'active', 'boolean'),
    ]


class GroupSyncer(OGDSSyncer):

    table = 'groups'
    sql_keys = ('groupname',)
    model = Group
    key = 'groupname'
    serializer = GroupSerializer


class CommitteeSerializer(OGDSItemSerializer):

    mapping = [
        Attribute('committee_uid', 'objexternalkey', 'varchar'),
        Attribute('title', 'objname', 'varchar'),
        Attribute('workflow_state', 'cdeactivated', 'boolean'),
        Attribute('committee_dossier_location', 'cmeetingdossierlocation', 'varchar'),
        Attribute('protocoltype', 'cmeetingminutestype', 'varchar'),
        Attribute('created', 'objcreatedat', 'datetime'),
        Attribute('modified', 'objmodifiedat', 'datetime'),
        Attribute('objsecsecurity', 'objsecsecurity', 'jsonb'),
        Attribute('objsecchange', 'objsecchange', 'jsonb'),
        Attribute('objsecread', 'objsecread', 'jsonb'),
    ]

    def committee_uid(self):
        return self.item.resolve_committee().UID()

    def workflow_state(self):
        return self.item.workflow_state != 'active'

    def committee_dossier_location(self):
        return self.item.resolve_committee().get_repository_folder().UID()

    def created(self):
        return self.as_datetime(self.item.resolve_committee().created())

    def modified(self):
        return self.as_datetime(self.item.resolve_committee().modified())

    def protocoltype(self):
        return 'WORD'

    def objsecsecurity(self):
        members = self.item.get_active_members()
        return [member.email for member in members]

    def objsecchange(self):
        return []

    def objsecread(self):
        return []


class CommitteeSyncer(OGDSSyncer):

    table = 'committees'
    sql_keys = ('objexternalkey',)
    model = Committee
    key = 'committee_id'
    serializer = CommitteeSerializer


class CommitteeMemberSerializer(OGDSItemSerializer):

    mapping = [
        Attribute('committee_uid', 'committee', 'varchar'),
        Attribute('member_id', 'participant', 'varchar'),
        Attribute('role', 'role', 'varchar'),
        # Attribute('date_from'),
        # Attribute('date_to'),
    ]

    def committee_uid(self):
        return self.item.committee.resolve_committee().UID()

    def member_id(self):
        return self.item.member.email


class CommitteeMemberSyncer(OGDSSyncer):
    """A member may have several memberships in a committee, rows are
    therefore identified by all their columns.
    """

    table = 'committee_participants'
    model = Membership
    key = 'committee_id'
    serializer = CommitteeMemberSerializer

    def get_ogds_items(self):
        return self.model.query.all()


class MeetingSerializer(OGDSItemSerializer):

    # mlink (video call link)
    mapping = [
        Attribute('meeting_id', 'objexternalkey', 'varchar'),
        Attribute('title', 'objsubject', 'varchar'),
        Attribute('start', 'mbegin', 'datetime'),
        Attribute('end', 'mend', 'datetime'),
        Attribute('location', 'mlocation', 'varchar'),
        Attribute('committee_uid', 'mcommittee', 'varchar'),
        Attribute('dossier_uid', 'mdossier', 'varchar'),
        Attribute('timezone', 'mtimezone', 'varchar'),
        Attribute('workflow_state', 'mmeetingstate', 'varchar'),
        Attribute('created', 'objcreatedat', 'datetime'),
        Attribute('modified', 'objmodifiedat', 'datetime'),
        Attribute('objsecsecurity', 'objsecsecurity', 'jsonb'),
        Attribute('objsecchange', 'objsecchange', 'jsonb'),
        Attribute('objsecread', 'objsecread', 'jsonb'),
    ]

    additional_mappings = {
        'meeting_links': {
            Attribute('id', 'id', 'integer'),
            Attribute('meeting_id', 'meeting', 'varchar'),
            Attribute('document_uid', 'document', 'varchar'),
            Attribute('attributedefinitiontarget', 'attributedefinitiontarget', 'varchar'),
        },
    }

    def start(self):
        return DateTime(self.item.get_start()).asdatetime()

    def end(self):
        if self.item.end:
            return DateTime(self.item.get_end()).asdatetime()

    def meeting_id(self):
        return 'meeting-{}'.format(self.item.meeting_id)

    def timezone(self):
        return 'Europe/Zurich'

    def dossier_uid(self):
        if self.item.workflow_state == 'closed':
            try:
                dossier = self.item.dossier_oguid.resolve_object()
            except InvalidOguidIntIdPart:
                logger.warning('Could not resolve dossier for meeting.')
                return None
            return dossier.UID()

    def committee_uid(self):
        return self.item.committee.resolve_committee().UID()

    def workflow_state(self):
        state_mapping = {
            'pending': 'IN_PREPARATION',
            'held': 'COMPLETED',
            'closed': 'CLOSED',
        }
        return state_mapping.get(self.item.workflow_state)

    def created(self):
        # We don't have a creation date
        return None

    def objsecsecurity(self):
        return []

    def objsecchange(self):
        return []

    def objsecread(self):
        return []

    def additional_data(self, name):
        return []


class MeetingSyncer(OGDSSyncer):

    table = 'meetings'
    sql_keys = ('objexternalkey',)
    filter = Meeting.workflow_state != 'cancelled'
    model = Meeting
    key = 'meeting_id'
    serializer = MeetingSerializer


class MeetingParticipantsSerializer(OGDSItemSerializer):

    has_many = True
    mapping = [
        Attribute('meeting_id', 'meeting', 'varchar'),
        Attribute('participant', 'participant', 'varchar'),
        Attribute('role', 'role', 'varchar'),
        Attribute('attendance', 'attendance', 'boolean'),
    ]

    def data(self):
        meeting_id = 'meeting-{}'.format(self.item.meeting_id)
        participants = []
        for participant in self.item.participants:
            role = None
            if participant == self.item.presidency:
                role = 'Vorsitz'
            elif participant == self.item.secretary:
                role = 'Protokollführung'
            participants.append({
                'meeting': meeting_id,
                'participant': participant.email,
                'role': role,
                'attendance': True,
            })
        for absentee in self.item.absentees:
            participants.append({
                'meeting': meeting_id,
                'participant': absentee.email,
                'role': None,
                'attendance': False
            })
        return participants


class MeetingParticipantsSyncer(OGDSSyncer):

    table = 'meeting_participants'
    sql_keys = ('meeting', 'participant')
    filter = Meeting.workflow_state != 'cancelled'
    model = Meeting
    key = 'meeting_id'
    serializer = MeetingParticipantsSerializer


class AgendaItemSerializer(OGDSItemSerializer):

    mapping = [
        Attribute('agendaitem_id', 'objexternalkey', 'varchar'),
        Attribute('meeting_id', 'objprimaryrelated', 'varchar'),
        Attribute('title', 'objsubject', 'varchar'),
        Attribute('workflow_state', 'aistate', 'varchar'),
        Attribute('proposal_uid', 'aiproposal', 'varchar'),
        Attribute('dossier_uid', 'mdossier', 'varchar'),
        Attribute('sort_order', '_sort_key', 'integer'),
        Attribute('is_paragraph', '_is_subheading', 'boolean'),
        Attribute('created', 'objcreatedat', 'datetime'),
        Attribute('modified', 'objmodifiedat', 'datetime'),
    ]

    additional_mappings = {
        'agendaitem_links': {
            Attribute('id', 'id', 'integer'),
            Attribute('agendaitem_id', 'agendaitem', 'varchar'),
            Attribute('excerpt_uid', 'document', 'varchar'),
            Attribute('attributedefinitiontarget', 'attributedefinitiontarget', 'varchar'),
        },
    }

    def agendaitem_id(self):
        return 'agendaitem-{}'.format(self.item.agenda_item_id)

    def meeting_id(self):
        return 'meeting-{}'.format(self.item.meeting.meeting_id)

    def title(self):
        return self.item.get_title()

    def proposal_uid(self):
        if self.item.has_proposal:
            proposal = (
                self.item.proposal.resolve_submitted_proposal()
                or self.item.proposal.resolve_proposal()
            )
            return proposal.UID()

    def dossier_uid(self):
        if self.item.meeting.workflow_state == 'closed' and self.item.has_proposal:
            excerpt = self.item.proposal.resolve_submitted_excerpt_document()
            if excerpt:
                return aq_parent(excerpt).UID()

    def excerpt_uid(self):
        if self.item.meeting.workflow_state == 'closed' and self.item.has_proposal:
            excerpt = self.item.proposal.resolve_submitted_excerpt_document()
            if excerpt:
                return excerpt.UID()

    def workflow_state(self):
        state_mapping = {
            'pending': 'OPEN',
            'decided': 'DONE',
            'revision': 'DONE',
        }
        return state_mapping.get(self.item.workflow_state)

    def created(self):
        return None

    def modified(self):
        return None

    def additional_data(self, name):
        adata = []
        if not self.item.has_proposal:
            doc = self.item.resolve_document()
            if doc:
                adata.append({
                    'id': self.item.agenda_item_id,
                    'agendaitem': self.agendaitem_id(),
                    'document': doc.UID(),
                    'attributedefinitiontarget': 'references',
                })

        # OneGov NG only supports one excerpt per agenda item
        # Export the newest excerpt as excerpt and all other as referenced documents
        excerpts = sorted(
            self.item.get_excerpt_documents(unrestricted=True),
            key=lambda doc: doc.modified(),
            reverse=True,
        )
        if excerpts:
            doc = excerpts[0]
            adata.append({
                'id': self.item.agenda_item_id,
                'agendaitem': self.agendaitem_id(),
                'document': doc.UID(),
                'attributedefinitiontarget': 'aimeetingminutesword',
            })
        for doc in excerpts[1:]:
            adata.append({
                'id': self.item.agenda_item_id,
                'agendaitem': self.agendaitem_id(),
                'document': doc.UID(),
                'attributedefinitiontarget': 'references',
            })

        return adata


class AgendaItemSyncer(OGDSSyncer):

    table = 'agendaitems'
    sql_keys = ('objexternalkey',)
    model = AgendaItem
    key = 'agenda_item_id'
    serializer = AgendaItemSerializer


class ProposalSerializer(OGDSItemSerializer):

    # objcreatedat, objmodifiedat?
    mapping = [
        Attribute('proposal_uid', 'objexternalkey', 'varchar'),
        Attribute('committee_uid', 'pcommittee', 'varchar'),
        Attribute('title', 'objname', 'varchar'),
        Attribute('workflow_state', 'pstate', 'varchar'),
        Attribute('issuer', 'objcreatedby', 'varchar'),
        Attribute('creator', 'pproposedby', 'varchar'),
        Attribute('dossier_uid', 'poriginaldossier', 'varchar'),
        Attribute('agendaitem_id', 'pagendaitem', 'varchar'),
        Attribute('created', 'objcreatedat', 'datetime'),
        Attribute('modified', 'objmodifiedat', 'datetime'),
    ]

    additional_mappings = {
        'proposal_links': {
            Attribute('id', 'id', 'integer'),
            Attribute('proposal_id', 'proposal', 'varchar'),
            Attribute('document', 'document', 'varchar'),
            Attribute('attributedefinitiontarget', 'attributedefinitiontarget', 'varchar'),
        },
    }

    def __init__(self, item):
        super(ProposalSerializer, self).__init__(item)
        self.proposal = item.resolve_submitted_proposal() or item.resolve_proposal()

    def proposal_uid(self):
        return self.proposal.UID()

    def committee_uid(self):
        return self.item.committee.resolve_committee().UID()

    def issuer(self):
        return userid_to_email(self.item.issuer)

    def dossier_uid(self):
        return self.proposal.get_containing_dossier().UID()

    def creator(self):
        return userid_to_email(self.proposal.Creator())

    def agendaitem_id(self):
        if self.item.agenda_item is not None:
            return "agendaitem-{}".format(self.item.agenda_item.agenda_item_id)

    def workflow_state(self):
        state_mapping = {
            'scheduled': 'REGISTERED',
            'pending': 'IN_PREPARATION',
            'submitted': 'SUBMITTED',
            'decided': 'DECIDED',
            'cancelled': 'DISCARDED',
        }
        return state_mapping.get(self.item.workflow_state)

    def created(self):
        return self.as_datetime(self.item.resolve_proposal().created())

    def modified(self):
        return self.as_datetime(self.proposal.modified())

    def document(self):
        if self.proposal._proposal_document_uuid:
            document = uuidToObject(self.proposal._proposal_document_uuid)
            if document:
                return document.UID()
        # return self.proposal.get_proposal_document().UID()

    def attachments(self):
        return [doc.UID() for doc in self.proposal.get_documents()]

    def additional_data(self, name):
        links = []
        document = self.document()
        if document:
            links.append({
                'proposal': self.proposal_uid(),
                'document': document,
                'attributedefinitiontarget': 'pproposaldocument',
            })
        original_proposal = self.item.resolve_proposal()
        if original_proposal:
            links.append({
                'proposal': self.proposal_uid(),
                'document': original_proposal.get_proposal_document().UID(),
                'attributedefinitiontarget': 'poriginaldocument',
            })
        for attachment in self.attachments():
            links.append({
                'proposal': self.proposal_uid(),
                'document': attachment,
                'attributedefinitiontarget': 'pdocuments',
            })
        return links


class ProposalSyncer(OGDSSyncer):

    table = 'proposals'
    sql_keys = ('objexternalkey',)
    model = Proposal
    key = 'proposal_id'
    serializer = ProposalSerializer
