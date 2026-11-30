""":rfc:`5545` iCalendar component."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING, Literal, cast, overload

from icalendar.attr import (
    CONCEPTS_TYPE_SETTER,
    LINKS_TYPE_SETTER,
    RELATED_TO_TYPE_SETTER,
    categories_property,
    images_property,
    multi_language_text_property,
    single_string_property,
    source_property,
    uid_property,
    url_property,
)
from icalendar.cal.component import Component
from icalendar.cal.examples import get_example
from icalendar.cal.timezone import Timezone
from icalendar.cal.timezone_references import (
    TimezoneReferences,
    collect_timezone_references,
)
from icalendar.error import IncompleteComponent
from icalendar.error import UnresolvableTimezoneError
from icalendar.parser.ical.calendar import CalendarIcalParser
from icalendar.timezone import TZP, tzp
from icalendar.version import __version__

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from datetime import datetime
    from pathlib import Path

    from icalendar.cal import (
        Availability,
        Event,
        FreeBusy,
        Journal,
        Todo,
    )
    from icalendar.compatibility import Self
    from icalendar.parser.ical.component import ComponentIcalParser


DEFAULT_PRODID = f"-//PyCalendar//icalendar//{__version__}//EN"
"""The value for :attr:`~icalendar.cal.calendar.Calendar.prodid` when it's not provided."""


@dataclass
class TimezoneCompletionResult:
    """The outcome of :meth:`Calendar.add_missing_timezones`.

    Attributes:
        added_tzids: The literal TZIDs for which a new ``VTIMEZONE`` was
            generated and inserted into the calendar.
        existing_tzids: The TZIDs already covered by a ``VTIMEZONE``
            component supplied with the calendar. These are kept as-is and
            never rewritten.
        unresolvable_tzids: The referenced TZIDs that are neither supplied
            with the calendar nor known to the timezone provider. They stay
            untouched, together with the properties that reference them.
        references: The complete
            :class:`~icalendar.cal.timezone_references.TimezoneReferences`
            collected before the completion, used to trace every TZID back to
            the events and properties that depend on it.
    """

    added_tzids: tuple[str, ...] = ()
    existing_tzids: tuple[str, ...] = ()
    unresolvable_tzids: tuple[str, ...] = ()
    references: TimezoneReferences | None = None

    @property
    def tzids(self) -> tuple[str, ...]:
        """All TZIDs that were referenced by the calendar."""
        return () if self.references is None else self.references.tzids

    def is_resolved(self, tzid: str) -> bool:
        """Whether the TZID is covered after the completion."""
        return tzid in self.added_tzids or tzid in self.existing_tzids

    def references_of(self, tzid: str):
        """Return the references that depend on the given TZID."""
        if self.references is None:
            return ()
        return self.references.get(tzid)

    def locations_of(self, tzid: str) -> tuple[str, ...]:
        """Return the human readable locations referencing the given TZID."""
        if self.references is None:
            return ()
        return self.references.locations_of(tzid)


class Calendar(Component):
    """
        The "VCALENDAR" object is a collection of calendar information.
        This information can include a variety of components, such as
        "VEVENT", "VTODO", "VJOURNAL", "VFREEBUSY", "VTIMEZONE", or any
        other type of calendar component.

    Example:
        Create a new Calendar:

            >>> from icalendar import Calendar
            >>> calendar = Calendar.new(name="My Calendar")
            >>> print(calendar.calendar_name)
            My Calendar

        Get the example Calendar:

        .. code-block:: pycon

            >>> from icalendar import Calendar
            >>> calendar = Calendar.example()
            >>> print(calendar.calendar_name)
            Holidays
            >>> len(calendar.events)
            3

    """

    name = "VCALENDAR"
    canonical_order = (
        "VERSION",
        "PRODID",
        "CALSCALE",
        "METHOD",
        "URL",
        "DESCRIPTION",
        "X-WR-CALDESC",
        "NAME",
        "X-WR-CALNAME",
    )
    required = (
        "PRODID",
        "VERSION",
    )
    singletons = (
        "PRODID",
        "VERSION",
        "CALSCALE",
        "METHOD",
        "COLOR",  # RFC 7986
    )
    multiple = (
        "CATEGORIES",  # RFC 7986
        "DESCRIPTION",  # RFC 7986
        "NAME",  # RFC 7986
    )

    @classmethod
    def example(cls, name: str = "example") -> Calendar:
        """Return the calendar example with the given name.

        Example:

            .. code-block:: pycon

                >>> from icalendar import Calendar
                >>> print(Calendar.example().to_ical().decode())
                BEGIN:VCALENDAR
                VERSION:2.0
                PRODID:PyCalendar/icalendar
                CALSCALE:GREGORIAN
                METHOD:PUBLISH
                X-WR-CALNAME:Holidays
                X-WR-TIMEZONE:Etc/GMT
                BEGIN:VEVENT
                SUMMARY:New Year's Day
                DTSTART:20220101
                DTEND:20220101
                DTSTAMP:20221108T080105Z
                UID:636a0cc1dbd5a1667894465@icalendar
                SEQUENCE:0
                DESCRIPTION:Happy New Year!
                STATUS:CONFIRMED
                TRANSP:TRANSPARENT
                END:VEVENT
                BEGIN:VEVENT
                SUMMARY:Orthodox Christmas
                DTSTART:20220107
                DTEND:20220107
                UID:636a0cc1dbfd91667894465@icalendar
                SEQUENCE:0
                DESCRIPTION:It is Christmas again!
                LOCATION:Russia
                STATUS:CONFIRMED
                TRANSP:TRANSPARENT
                END:VEVENT
                BEGIN:VEVENT
                SUMMARY:International Women's Day
                DTSTART:20220308
                DTEND:20220308
                UID:636a0cc1dc0f11667894465@icalendar
                SEQUENCE:0
                DESCRIPTION:May the feminine be honoured!
                STATUS:CONFIRMED
                TRANSP:TRANSPARENT
                END:VEVENT
                END:VCALENDAR
        """
        return cls.from_ical(get_example("calendars", name))

    @classmethod
    def _get_ical_parser(cls, st: str | bytes) -> ComponentIcalParser:
        """Get the iCal parser for the given input string.

        :meta private:
        """
        return CalendarIcalParser(st, cls._get_component_factory(), cls.types_factory)

    @overload
    @classmethod
    def from_ical(
        cls, st: str | bytes | Path, multiple: Literal[False] = False
    ) -> Calendar: ...

    @overload
    @classmethod
    def from_ical(
        cls, st: str | bytes | Path, multiple: Literal[True]
    ) -> list[Calendar]: ...

    @classmethod
    def from_ical(
        cls, st: str | bytes | Path, multiple: bool = False
    ) -> Calendar | list[Calendar]:
        """Parse iCalendar data into calendar instances.

        Parameters:
            st: iCalendar data as bytes or string, or a path to an iCalendar file.
            multiple: If ``True``, returns a list of calendars.
                If ``False``, returns a single calendar.

        Returns:
            Calendar or list of calendars.
        """
        return cast(
            "Calendar | list[Calendar]", super().from_ical(st, multiple=multiple)
        )

    @property
    def events(self) -> list[Event]:
        """All event components in the calendar.

        This is a shortcut to get all events.
        Modifications do not change the calendar.
        Use :meth:`Component.add_component <icalendar.cal.component.Component.add_component>`.

        >>> from icalendar import Calendar
        >>> calendar = Calendar.example()
        >>> event = calendar.events[0]
        >>> event.start
        datetime.date(2022, 1, 1)
        >>> print(event["SUMMARY"])
        New Year's Day
        """
        return self.walk("VEVENT")

    @property
    def todos(self) -> list[Todo]:
        """All todo components in the calendar.

        This is a shortcut to get all todos.
        Modifications do not change the calendar.
        Use :meth:`Component.add_component <icalendar.cal.component.Component.add_component>`.
        """
        return self.walk("VTODO")

    @property
    def journals(self) -> list[Journal]:
        """All journal components in the calendar.

        This is a shortcut to get all journals.
        Modifications do not change the calendar.
        Use :meth:`Component.add_component <icalendar.cal.component.Component.add_component>`.
        """
        return self.walk("VJOURNAL")

    @property
    def availabilities(self) -> list[Availability]:
        """All :class:`~icalendar.cal.availability.Availability` components in the calendar.

        This is a shortcut to get all availabilities.
        Modifications do not change the calendar.
        Use :meth:`Component.add_component <icalendar.cal.component.Component.add_component>`.
        """
        return self.walk("VAVAILABILITY")

    @property
    def freebusy(self) -> list[FreeBusy]:
        """All FreeBusy components in the calendar.

        This is a shortcut to get all FreeBusy.
        Modifications do not change the calendar.
        Use :meth:`Component.add_component <icalendar.cal.component.Component.add_component>`.
        """
        return self.walk("VFREEBUSY")

    def get_used_tzids(self) -> set[str]:
        """The set of TZIDs in use.

        This goes through the whole calendar to find all occurrences of
        timezone information like the TZID parameter in all attributes.

        >>> from icalendar import Calendar
        >>> calendar = Calendar.example("timezone_rdate")
        >>> calendar.get_used_tzids()
        {'posix/Europe/Vaduz'}

        Even if you use UTC, this will not show up.
        """
        return set(self.get_timezone_references().tzids)

    def get_timezone_references(self) -> TimezoneReferences:
        """Collect all actual TZID references in this calendar.

        The references are taken from the calendar model and its property
        parameters: every event, recurrence exception (``RECURRENCE-ID``),
        to-do, journal, alarm and other component contributes each date or
        time property that carries a ``TZID`` parameter. Floating values
        without a ``TZID`` and UTC values with a ``Z`` suffix are not
        referenced and therefore never lead to a generated ``VTIMEZONE``.

        Returns:
            A :class:`~icalendar.cal.timezone_references.TimezoneReferences`
            object that groups every reference by its literal TZID and can
            trace each one back to its component and property.
        """
        return collect_timezone_references(self)

    def get_missing_tzids(self) -> set[str]:
        """The set of missing timezone component tzids.

        To create a :rfc:`5545` compatible calendar,
        all of these timezones should be added.

        The comparison uses the literal TZID values: an existing
        ``VTIMEZONE`` is only treated as a match when its ``TZID`` property
        equals the referenced identifier character for character.

        UTC is excluded: per :rfc:`5545#section-3.2.19`, UTC datetimes use
        the ``Z`` suffix and never require a VTIMEZONE component.
        """
        references = self.get_timezone_references()
        missing = {
            tzid
            for tzid in references.tzids
            if tzid != "UTC"
            and not any(timezone.tz_name == tzid for timezone in self.timezones)
        }
        return missing

    @property
    def timezones(self) -> list[Timezone]:
        """Return the timezones components in this calendar.

        >>> from icalendar import Calendar
        >>> calendar = Calendar.example("pacific_fiji")
        >>> [timezone.tz_name for timezone in calendar.timezones]
        ['custom_Pacific/Fiji']

        .. note::

            This is a read-only property.
        """
        return self.walk("VTIMEZONE")

    def add_missing_timezones(
        self,
        first_date: date | None = None,
        last_date: date | None = None,
        strict: bool = False,
        tzp: TZP = tzp,
        return_result: bool = True,
    ):
        r"""Add all missing VTIMEZONE components.

        The actual references of the calendar are collected first: every
        event, recurrence exception and other component contributes its date
        and time properties that carry a ``TZID`` parameter. Floating
        date-times and UTC date-times are ignored and never add a
        ``VTIMEZONE``.

        Timezones already supplied with the calendar take precedence and are
        matched by their literal ``TZID``; their content is never rewritten.
        Each remaining TZID is looked up exactly once in the local timezone
        provider and, when known, a ``VTIMEZONE`` is generated and inserted
        before the other components. TZIDs that cannot be resolved stay
        untouched and are reported in the result.

        Parameters:
            first_date: Earlier than anything that happens in the calendar.
                When ``None``, the start of the year of the earliest reference
                of each timezone is used, falling back to
                :attr:`Timezone.DEFAULT_FIRST_DATE`.
            last_date: Later than anything happening in the calendar. When
                ``None``, the end of the year of the latest reference of each
                timezone is used, falling back to
                :attr:`Timezone.DEFAULT_LAST_DATE`.
            strict: When ``True``, any TZID that cannot be resolved aborts the
                whole completion and raises
                :class:`~icalendar.error.UnresolvableTimezoneError` without
                modifying the calendar. When ``False`` (the default),
                unresolvable TZIDs are reported in the result.
            tzp: The timezone provider used to resolve the TZIDs.
            return_result: When ``True`` (the default), a
                :class:`TimezoneCompletionResult` is returned. When ``False``,
                the method returns ``None`` as in older versions.

        Returns:
            The :class:`TimezoneCompletionResult` or ``None`` when
            ``return_result`` is ``False``.

        >>> from icalendar import Calendar, Event
        >>> from datetime import datetime
        >>> from zoneinfo import ZoneInfo
        >>> calendar = Calendar()
        >>> event = Event()
        >>> calendar.add_component(event)
        >>> event.start = datetime(1990, 10, 11, 12, tzinfo=ZoneInfo("Europe/Berlin"))
        >>> calendar.timezones
        []
        >>> result = calendar.add_missing_timezones()
        >>> result.added_tzids
        ('Europe/Berlin',)
        >>> calendar.timezones[0].tz_name
        'Europe/Berlin'
        >>> calendar.get_missing_tzids()  # check that all are added
        set()
        """
        references = self.get_timezone_references()
        existing_tzids = tuple(
            tzid
            for tzid in references.tzids
            if tzid != "UTC"
            and any(timezone.tz_name == tzid for timezone in self.timezones)
        )
        missing_tzids = tuple(
            tzid
            for tzid in references.tzids
            if tzid != "UTC" and tzid not in existing_tzids
        )

        added_tzids: list[str] = []
        unresolvable_tzids: list[str] = []
        resolved_timezones = {}
        for tzid in missing_tzids:
            # Resolve each TZID exactly once through the provider.
            resolved_timezones[tzid] = tzp.timezone(tzid)
            if resolved_timezones[tzid] is None:
                unresolvable_tzids.append(tzid)
        if strict and unresolvable_tzids:
            raise UnresolvableTimezoneError(unresolvable_tzids, references)

        existing_timezone_count = len(self.timezones)
        for tzid in missing_tzids:
            if tzid in unresolvable_tzids:
                continue
            timezone_first_date, timezone_last_date = self._timezone_date_range(
                tzid, references, first_date, last_date
            )
            timezone = Timezone.from_tzinfo(
                resolved_timezones[tzid],
                tzid=tzid,
                first_date=timezone_first_date,
                last_date=timezone_last_date,
            )
            self.subcomponents.insert(existing_timezone_count, timezone)
            existing_timezone_count += 1
            added_tzids.append(tzid)

        if not return_result:
            return None
        return TimezoneCompletionResult(
            added_tzids=tuple(added_tzids),
            existing_tzids=existing_tzids,
            unresolvable_tzids=tuple(unresolvable_tzids),
            references=references,
        )

    @staticmethod
    def _timezone_date_range(
        tzid: str,
        references: TimezoneReferences,
        first_date: date | None,
        last_date: date | None,
    ) -> tuple[date, date]:
        """Derive the generation range for one timezone.

        Explicit arguments win. Otherwise the range covers the whole years of
        the earliest and latest reference to the TZID.
        :meta private:
        """
        if first_date is not None and last_date is not None:
            return first_date, last_date
        date_range = references.date_range_of(tzid)
        if date_range is None:
            return (
                first_date or Timezone.DEFAULT_FIRST_DATE,
                last_date or Timezone.DEFAULT_LAST_DATE,
            )
        earliest, latest = date_range
        derived_first = date(earliest.year, 1, 1)
        derived_last = date(latest.year, 12, 31)
        return (
            first_date or derived_first,
            last_date or derived_last,
        )

    calendar_name = multi_language_text_property(
        "NAME",
        "X-WR-CALNAME",
        """The display name of this calendar, per :rfc:`7986#section-5.1`.

    Implements both the ``NAME`` property from :rfc:`7986#section-5.1` and the widely used
    ``X-WR-CALNAME`` extension for broader client compatibility.

    Multiple language variants can be stored by setting this property more than
    once, each with a different ``LANGUAGE`` parameter value.

    Example:
        Set the name of the calendar.

        .. code-block:: pycon

            >>> from icalendar import Calendar
            >>> calendar = Calendar()
            >>> calendar.calendar_name = "My Calendar"
            >>> print(calendar.to_ical().decode())
            BEGIN:VCALENDAR
            NAME:My Calendar
            X-WR-CALNAME:My Calendar
            END:VCALENDAR

    """,
    )

    description = multi_language_text_property(
        "DESCRIPTION",
        "X-WR-CALDESC",
        """A description of the calendar's content.

    Implements both ``DESCRIPTION`` from :rfc:`5545#section-3.8.1.5` and
    :rfc:`7986#section-5.2` and ``X-WR-CALDESC`` for broader calendar client
    compatibility.

    Multiple language variants can be stored by setting this property more than
    once with different ``LANGUAGE`` parameter values.

    Example:
        Add a description to a calendar.

        .. code-block:: pycon

            >>> from icalendar import Calendar
            >>> calendar = Calendar()
            >>> calendar.description = "This is a calendar"
            >>> print(calendar.to_ical().decode())
            BEGIN:VCALENDAR
            DESCRIPTION:This is a calendar
            X-WR-CALDESC:This is a calendar
            END:VCALENDAR

    """,
    )

    color = single_string_property(
        "COLOR",
        """A CSS3 color name or value used to visually distinguish this calendar, per :rfc:`7986#section-5.9`.

    Implements both ``COLOR`` from :rfc:`7986#section-5.9` and ``X-APPLE-CALENDAR-COLOR``.
    The value is a case-insensitive CSS3 color name, for example, ``"turquoise"``, or
    a hex code, for example, ``"#ffffff"``, drawn from the
    `CSS3 color specification <https://www.w3.org/TR/css-color-3/>`_.

    Since :rfc:`7986`, individual ``VEVENT``, ``VTODO``, and ``VJOURNAL``
    subcomponents may also carry their own color.

    Example:
        .. code-block:: pycon

            >>> from icalendar import Calendar
            >>> calendar = Calendar()
            >>> calendar.color = "black"
            >>> print(calendar.to_ical().decode())
            BEGIN:VCALENDAR
            COLOR:black
            END:VCALENDAR

    """,
        "X-APPLE-CALENDAR-COLOR",
    )
    categories = categories_property
    uid = uid_property
    prodid = single_string_property(
        "PRODID",
        """The product identifier for the software that created this iCalendar object.

This property is defined in :rfc:`5545#section-3.7.3`.
It's required exactly once per iCalendar object.

The value should be a globally unique string. The conventional format is a
Formal Public Identifier (FPI), for example, ``-//My Company//My Product//EN``, but any
unique string is acceptable.

Example:
    Set a custom product identifier on a new calendar.

    .. code-block:: pycon

        >>> from icalendar import Calendar
        >>> cal = Calendar()
        >>> cal.prodid = "-//MyApp//MyCalendar//EN"
        >>> str(cal.prodid)
        '-//MyApp//MyCalendar//EN'

See also:
    :attr:`version`
""",
    )
    version = single_string_property(
        "VERSION",
        """The iCalendar specification version required to interpret this object.

This property is defined in :rfc:`5545#section-3.7.4`.
It's required exactly once per calendar object.
The value ``"2.0"`` indicates :rfc:`5545` compliance, which is the default used
by this library. A range such as ``"1.0;2.0"`` may indicate minimum and maximum
supported versions.

Example:
    .. code-block:: pycon

        >>> from icalendar import Calendar
        >>> cal = Calendar()
        >>> cal.version = "2.0"
        >>> str(cal.version)
        '2.0'

See also:
    :attr:`prodid`
""",
    )

    calscale = single_string_property(
        "CALSCALE",
        """The calendar scale for date and time values in this iCalendar object.

This property is defined in :rfc:`5545#section-3.7.1`. The only value currently defined is
``"GREGORIAN"`` (the default). When this property is absent, Gregorian is assumed.

Per :rfc:`7529`, non-Gregorian calendar systems are expressed via ``RRULE``
transformations rather than a different ``CALSCALE`` value. However, icalendar
currently implements only the parsing of this value, not a transformation.

Example:
    .. code-block:: pycon

        >>> from icalendar import Calendar
        >>> cal = Calendar()
        >>> cal.calscale
        'GREGORIAN'

        """,
        default="GREGORIAN",
    )
    method = single_string_property(
        "METHOD",
        """The iTIP scheduling method associated with this calendar object, per :rfc:`5545#section-3.7.2`.

When present, ``METHOD`` indicates that this object is part of a scheduling
transaction, such as a meeting invitation or cancellation. Scheduling methods
are defined by :rfc:`5546#section-1.4` (iTIP), with values such as ``"REQUEST"``,
``"REPLY"``, ``"CANCEL"``, and ``"PUBLISH"``.

When used inside a MIME message, this value must match the ``method`` parameter
of the ``Content-Type`` header. If absent, the calendar is treated as a plain
data snapshot with no scheduling semantics.

Example:
    .. code-block:: pycon

        >>> from icalendar import Calendar
        >>> cal = Calendar()
        >>> cal.method = "REQUEST"
        >>> str(cal.method)
        'REQUEST'

""",
    )
    url = url_property
    source = source_property

    @property
    def refresh_interval(self) -> timedelta | None:
        """A suggested minimum polling interval for fetching updates to this calendar, per :rfc:`7986#section-5.7`.

        Calendar clients should not poll more frequently than this interval.
        The value must be a positive duration.

        Returns:
            A :class:`~datetime.timedelta`, or ``None`` when not set.

        Raises:
            ValueError: When setting a non-positive (zero or negative) duration.
            TypeError: When setting a value that is not a :class:`~datetime.timedelta` or ``None``.

        Example:
            .. code-block:: pycon

                >>> from datetime import timedelta
                >>> from icalendar import Calendar
                >>> cal = Calendar()
                >>> cal.refresh_interval = timedelta(hours=1)
                >>> cal.refresh_interval
                datetime.timedelta(seconds=3600)

        """
        refresh_interval = self.get("REFRESH-INTERVAL")
        return refresh_interval.dt if refresh_interval else None

    @refresh_interval.setter
    def refresh_interval(self, value: timedelta | None):
        """Set the REFRESH-INTERVAL."""
        if not isinstance(value, timedelta) and value is not None:
            raise TypeError(
                "REFRESH-INTERVAL must be either a positive timedelta,"
                " or None to delete it."
            )
        if value is not None and value.total_seconds() <= 0:
            raise ValueError("REFRESH-INTERVAL must be a positive timedelta.")
        if value is not None:
            del self.refresh_interval
            self.add("REFRESH-INTERVAL", value)
        else:
            del self.refresh_interval

    @refresh_interval.deleter
    def refresh_interval(self):
        """Delete REFRESH-INTERVAL."""
        self.pop("REFRESH-INTERVAL")

    images = images_property

    @classmethod
    def new(
        cls,
        /,
        calscale: str | None = None,
        categories: Sequence[str] = (),
        color: str | None = None,
        concepts: CONCEPTS_TYPE_SETTER = None,
        description: str | None = None,
        language: str | None = None,
        last_modified: date | datetime | None = None,
        links: LINKS_TYPE_SETTER = None,
        method: str | None = None,
        name: str | None = None,
        organization: str | None = None,
        prodid: str | None = None,
        refresh_interval: timedelta | None = None,
        refids: list[str] | str | None = None,
        related_to: RELATED_TO_TYPE_SETTER = None,
        source: str | None = None,
        subcomponents: Iterable[Component] | None = None,
        uid: str | uuid.UUID | None = None,
        url: str | None = None,
        version: str = "2.0",
    ) -> Self:
        """Create a new Calendar.

        This creates a new Calendar in accordance with :rfc:`5545` and :rfc:`7986`.

        Parameters:
            calscale: The :attr:`calscale` of the calendar.
            categories: The :attr:`categories` of the calendar.
            color: The :attr:`color` of the calendar.
            concepts: The :attr:`~icalendar.cal.component.Component.concepts` of the calendar.
            description: The :attr:`description` of the calendar.
            language: The language for the calendar. Used to generate localized `prodid`.
            last_modified: The :attr:`~icalendar.cal.component.Component.last_modified` of the calendar.
            links: The :attr:`~icalendar.cal.component.Component.links` of the calendar.
            method: The :attr:`method` of the calendar.
            name: The :attr:`calendar_name` of the calendar.
            organization: The organization name. Used to generate `prodid` if not provided.
            prodid: The :attr:`prodid` of the component. If ``None`` and ``organization`` is provided,
                generates a `prodid` in the format of "-//organization//name//language".
                If ``None`` and ``organization`` is not provided, sets it to
                :attr:`~icalendar.cal.calendar.DEFAULT_PRODID`.
            refresh_interval: The :attr:`refresh_interval` of the calendar.
            refids: :attr:`~icalendar.cal.component.Component.refids` of the calendar.
            related_to: :attr:`~icalendar.cal.component.Component.related_to` of the calendar.
            source: The :attr:`source` of the calendar.
            subcomponents: The subcomponents of the calendar.
            uid: The :attr:`uid` of the calendar.
                If None, this is set to a new :func:`uuid.uuid4`.
            url: The :attr:`url` of the calendar.
            version: The :attr:`version` of the calendar.

        Returns:
            :class:`Calendar`

        Raises:
            ~icalendar.error.InvalidCalendar: If the content is not valid according to :rfc:`5545`.

        .. warning:: As time progresses, we will be stricter with the validation.
        """
        calendar: Self = super().new(
            last_modified=last_modified,
            links=links,
            related_to=related_to,
            refids=refids,
            concepts=concepts,
            subcomponents=subcomponents,
        )

        # Generate prodid if not provided but organization is given
        if prodid is None and organization:
            app_name = name or "Calendar"
            lang = language.upper() if language else "EN"
            prodid = f"-//{organization}//{app_name}//{lang}"
        elif prodid is None:
            prodid = DEFAULT_PRODID

        calendar.prodid = prodid
        calendar.version = version
        calendar.calendar_name = name
        calendar.color = color
        calendar.description = description
        calendar.method = method
        calendar.calscale = calscale
        calendar.categories = categories
        calendar.uid = uid if uid is not None else uuid.uuid4()
        calendar.url = url
        calendar.refresh_interval = refresh_interval
        calendar.source = source

        return calendar

    def validate(self):
        """Validate that the calendar has required properties and components.

        This method can be called explicitly to validate a calendar before output.

        Raises:
            ~icalendar.error.IncompleteComponent: If the calendar lacks required properties or
                components.
        """
        if not self.get("PRODID"):
            raise IncompleteComponent("Calendar must have a PRODID")
        if not self.get("VERSION"):
            raise IncompleteComponent("Calendar must have a VERSION")
        if not self.subcomponents:
            raise IncompleteComponent(
                "Calendar must contain at least one component (event, todo, etc.)"
            )


__all__ = ["Calendar"]
