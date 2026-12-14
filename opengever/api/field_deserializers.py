# -*- coding: utf-8 -*-
from datetime import date
from datetime import datetime
from opengever.base.interfaces import IOpengeverBaseLayer
from opengever.base.schema import IUTCDatetime
from persistent.interfaces import IPersistent
from plone.dexterity.interfaces import IDexterityContent
from plone.namedfile.interfaces import INamedField
from plone.restapi.deserializer.dxfields import DatetimeFieldDeserializer
from plone.restapi.deserializer.dxfields import DefaultFieldDeserializer
from plone.restapi.deserializer.dxfields import NamedFieldDeserializer
from plone.restapi.interfaces import IFieldDeserializer
from plone.restapi.services.content.tus import TUSUpload
from pytz import utc
from tempfile import _TemporaryFileWrapper
from zope.component import adapter
from zope.interface import implementer
from zope.publisher.interfaces.browser import IBrowserRequest
from zope.schema.interfaces import IDate
from zope.schema.interfaces import IDatetime
from zope.schema.interfaces import IField
from zope.schema.interfaces import RequiredMissing
import dateutil


@implementer(IFieldDeserializer)
@adapter(IField, IPersistent, IBrowserRequest)
class PersistentDefaultFieldDeserializer(DefaultFieldDeserializer):
    """Default field deserializer for persisten objects"""


@implementer(IFieldDeserializer)
@adapter(IDatetime, IPersistent, IBrowserRequest)
class PersistentDatetimeFieldDeserializer(DatetimeFieldDeserializer):
    """Datetime field deserializer for persisten objects"""


@implementer(IFieldDeserializer)
@adapter(IDate, IDexterityContent, IOpengeverBaseLayer)
class DateFieldDeserializer(DefaultFieldDeserializer):
    def __call__(self, value):
        value = super(DateFieldDeserializer, self).__call__(value)
        reject_year_before_1900(value)
        return value


@implementer(IFieldDeserializer)
@adapter(IDatetime, IDexterityContent, IOpengeverBaseLayer)
class DatetimeFieldDeserializer(DatetimeFieldDeserializer):
    def __call__(self, value):
        value = super(DatetimeFieldDeserializer, self).__call__(value)
        reject_year_before_1900(value)
        return value


@implementer(IFieldDeserializer)
@adapter(IUTCDatetime, IDexterityContent, IBrowserRequest)
class UTCDatetimeFieldDeserializer(DefaultFieldDeserializer):
    def __call__(self, value):
        # Inspired from DatetimeFieldDeserializer, but we always save the value
        # as timezone aware in UTC and reject years before 1900.

        # This happens when a 'null' is posted for a non-required field.
        if value is None:
            self.field.validate(value)
            return

        # Parse ISO 8601 string with dateutil
        try:
            dt = dateutil.parser.parse(value)
        except ValueError:
            raise ValueError(u"Invalid date: {}".format(value))

        # Convert to TZ aware in UTC
        if dt.tzinfo is not None:
            dt = dt.astimezone(utc)
        else:
            dt = utc.localize(dt)

        self.field.validate(dt)
        reject_year_before_1900(dt)
        return dt


def reject_year_before_1900(value):
    """Because strftime() methods don't support years before 1900, we can't
    represent them. We therefore reject them here.
    """
    if isinstance(value, (date, datetime)) and value.year < 1900:
        raise ValueError(
            'year=%s is invalid. Year must be >= 1900.' % value.year)


class TUSUploadNamedField(object):
    """Lightweight named file field used instead of the original INamedField
    when the file data is streamed (TUS uploads or a temporary file as data), to
    avoid loading the entire file content into RAM during field level
    validations.
    """

    def __init__(self, original_field):
        self.required = original_field.required
        self.missing_value = original_field.missing_value
        self.__name__ = original_field.__name__
        self._type = original_field._type

    def validate(self, value):
        if value == self.missing_value and self.required:
            raise RequiredMissing(self.__name__)


@implementer(IFieldDeserializer)
@adapter(INamedField, IDexterityContent, IOpengeverBaseLayer)
class GeverNamedFieldDeserializer(NamedFieldDeserializer):
    """For TUS uploads and for dicts whose data is a temporary file (as
    returned by WorkspaceClient.download_to_tempfile when retrieving a
    document from a linked workspace), replaces
    self.field with a TUSUploadNamedField before delegating to the parent.
    The parent's self.field.validate(value) call then hits
    TUSUploadNamedField.validate(), which only checks the required
    constraint without loading the blob content into RAM.
    """

    def __call__(self, value):
        if isinstance(value, TUSUpload) or self._has_tempfile_data(value):
            self.field = TUSUploadNamedField(self.field)
        return super(GeverNamedFieldDeserializer, self).__call__(value)

    @staticmethod
    def _has_tempfile_data(value):
        return (isinstance(value, dict)
                and isinstance(value.get('data'), _TemporaryFileWrapper))
