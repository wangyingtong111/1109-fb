"""Compute the times and states of alarms.

This takes different calendar software into account and the RFC 9074 (Alarm Extension).

- RFC 9074 defines an ACKNOWLEDGED property in the VALARM.
- Outlook does not export VALARM information.
- Google Calendar uses the DTSTAMP to acknowledge the alarms.
- Thunderbird snoozes the alarms with a X-MOZ-SNOOZE-TIME attribute in the event.
- Thunderbird acknowledges the alarms with a X-MOZ-LASTACK attribute in the event.
- Etar deletes alarms that are acknowledged.
- Nextcloud's Webinterface does not do anything with the alarms when the time passes.

Recurring events need acknowledgments that target one specific occurrence of one
specific alarm.  The identity of an alarm occurrence is the combination of the
alarm's :attr:`~icalendar.cal.alarm.Alarm.uid` and the *original* start of the
event occurrence (its ``RECURRENCE-ID``).  These acknowledgments are stored in
``X-ACKNOWLEDGED`` properties on the ``VALARM`` so that they survive writing the
calendar to disk and reading it back.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import TYPE_CHECKING, overload

from dateutil.rrule import rrulestr

from icalendar.cal.calendar import Calendar
from icalendar.cal.event import Event
from icalendar.cal.todo import Todo
from icalendar.error import (
    ComponentEndMissing,
    ComponentStartMissing,
    IncompleteAlarmInformation,
    LocalTimezoneMissing,
)
from icalendar.timezone import tzp
from icalendar.tools import is_date, normalize_pytz, to_datetime

if TYPE_CHECKING:
    from collections.abc import Generator, Iterable

    from icalendar.cal.alarm import Alarm
    from icalendar.enums import ACTION
    from icalendar.prop import vBinary, vUri

Parent = Event | Todo

#: Property used to persist per-occurrence acknowledgments on a VALARM.
ACKNOWLEDGED_PROPERTY = "X-ACKNOWLEDGED"


def _to_utc(dt: date | datetime) -> datetime:
    """Normalize any date or datetime to an aware UTC datetime.

    :meta private:
    """
    value = to_datetime(dt)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _format_utc(dt: date | datetime) -> str:
    """Format a date or datetime as an iCalendar UTC timestamp string.

    :meta private:
    """
    return _to_utc(dt).strftime("%Y%m%dT%H%M%SZ")


def _parse_utc(value: str) -> datetime:
    """Parse an iCalendar UTC timestamp string back into a datetime.

    :meta private:
    """
    return datetime.strptime(value.strip(), "%Y%m%dT%H%M%SZ").replace(
        tzinfo=timezone.utc
    )


@dataclass(frozen=True)
class AlarmOccurrence:
    """The identity of one occurrence of a recurring component.

    An occurrence is identified by the *original* start it would have had in
    the recurrence set, never by its (possibly moved) actual start.  This keeps
    the identity stable when an occurrence is rescheduled: the moved event keeps
    its ``RECURRENCE-ID`` pointing at the original start.

    Attributes:
        occurrence_id: The original start of the occurrence in UTC.  This is
            the value of the ``RECURRENCE-ID`` for overridden occurrences and
            the ``DTSTART`` of the recurrence set for its first occurrence.
        start: The actual (possibly moved) start of the occurrence.
        end: The actual (possibly moved) end of the occurrence.
    """

    occurrence_id: datetime
    start: date | datetime
    end: date | datetime | None = None

    @property
    def key(self) -> str:
        """The stable string used to persist this occurrence identity."""
        return _format_utc(self.occurrence_id)

    @classmethod
    def create(
        cls,
        occurrence_id: date | datetime,
        start: date | datetime,
        end: date | datetime | None = None,
    ) -> AlarmOccurrence:
        """Create an occurrence, normalizing the identity to UTC."""
        return cls(_to_utc(occurrence_id), start, end)


def _occurrence_acknowledgment_lines(alarm: Alarm) -> list[str]:
    """Return the raw ``X-ACKNOWLEDGED`` lines stored on an alarm.

    :meta private:
    """
    value = alarm.get(ACKNOWLEDGED_PROPERTY)
    if value is None:
        return []
    if isinstance(value, list):
        return [str(entry) for entry in value]
    return [str(value)]


def get_occurrence_acknowledgment(
    alarm: Alarm, occurrence: AlarmOccurrence
) -> datetime | None:
    """Return when an alarm occurrence was acknowledged, or ``None``.

    The lookup uses the alarm UID implicitly (the data is stored on the alarm)
    and the *original* start of the occurrence.  An acknowledgment therefore
    still matches an occurrence whose actual start was moved and never matches
    a different alarm or a different occurrence, even if they trigger at the
    same time.

    Parameters:
        alarm: The alarm component carrying the acknowledgments.
        occurrence: The occurrence to look up.
    """
    key = occurrence.key
    for line in _occurrence_acknowledgment_lines(alarm):
        parts = line.split()
        if len(parts) >= 2 and parts[0] == key:
            try:
                return _parse_utc(parts[1])
            except ValueError:
                continue
    return None


def acknowledge_occurrence(
    alarm: Alarm,
    occurrence: AlarmOccurrence,
    acknowledged_at: date | datetime | None = None,
) -> datetime:
    """Acknowledge one occurrence of an alarm and persist it on the alarm.

    Acknowledging the same occurrence again replaces its previous
    acknowledgment.  The data is written to an ``X-ACKNOWLEDGED`` property and
    round-trips through :meth:`~icalendar.cal.component.Component.to_ical` and
    :meth:`~icalendar.cal.component.Component.from_ical`.

    Parameters:
        alarm: The alarm to acknowledge.
        occurrence: The occurrence that was acknowledged.
        acknowledged_at: The UTC time of the acknowledgment.  Defaults to the
            current UTC time.

    Returns:
        The UTC datetime that was stored.
    """
    if acknowledged_at is None:
        acknowledged_at = datetime.now(timezone.utc)
    acknowledged_at = _to_utc(acknowledged_at)
    key = occurrence.key
    kept = [
        line
        for line in _occurrence_acknowledgment_lines(alarm)
        if not (len(line.split()) >= 2 and line.split()[0] == key)
    ]
    kept.append(f"{key} {_format_utc(acknowledged_at)}")
    alarm.pop(ACKNOWLEDGED_PROPERTY, None)
    for line in kept:
        alarm.add(ACKNOWLEDGED_PROPERTY, line)
    return acknowledged_at


class AlarmTime:
    """Represents a computed alarm occurrence with its timing and state.

    An AlarmTime instance combines an alarm component with its resolved
    trigger time and additional state information, such as acknowledgment
    and snoozing.

    Create an instance of ``AlarmTime`` with any of its parameters.

    Parameters:
        alarm: Required. The underlying alarm component.
        trigger: Required. A date or datetime at which to trigger the alarm.
        acknowledged_until: Datetime in UTC until which
            the alarm has been acknowledged.
        parent: Parent component to which the alarm refers.
        snoozed_until: Datetime in UTC until which
            the alarm has been snoozed.
        occurrence: The recurrence occurrence this alarm time belongs to,
            or ``None`` for a component without a recurrence set.
    """

    def __init__(
        self,
        alarm: Alarm,
        trigger: datetime,
        acknowledged_until: datetime | None = None,
        snoozed_until: datetime | None = None,
        parent: Parent | None = None,
        occurrence: AlarmOccurrence | None = None,
    ) -> None:
        self._alarm = alarm
        self._parent = parent
        self._trigger = trigger
        self._last_ack = acknowledged_until
        self._snooze_until = snoozed_until
        self._occurrence = occurrence

    @property
    def acknowledged(self) -> datetime | None:
        """The time in UTC at which this alarm was last acknowledged.

        If the alarm was not acknowledged (dismissed), then this is None.

        This combines, in order of precedence:

        - a per-occurrence acknowledgment stored on the alarm for exactly this
          recurrence occurrence,
        - the RFC 9074 ``ACKNOWLEDGED`` property of the alarm,
        - the component-wide "acknowledged until" time.
        """
        candidates = [
            self._occurrence_acknowledged(),
            self.alarm.ACKNOWLEDGED,
            self._last_ack,
        ]
        candidates = [candidate for candidate in candidates if candidate is not None]
        if not candidates:
            return None
        return max(candidates)

    def _occurrence_acknowledged(self) -> datetime | None:
        """The per-occurrence acknowledgment of this alarm time, if any.

        :meta private:
        """
        if self._occurrence is None:
            return None
        return get_occurrence_acknowledgment(self._alarm, self._occurrence)

    @property
    def occurrence(self) -> AlarmOccurrence | None:
        """The recurrence occurrence this alarm time belongs to.

        This is ``None`` when the alarm does not belong to an expanded
        recurrence set.
        """
        return self._occurrence

    def is_acknowledged(self) -> bool:
        """Whether this exact alarm occurrence has been acknowledged.

        In contrast to :meth:`is_active`, this is ``True`` as soon as a
        per-occurrence acknowledgment exists for this alarm and occurrence,
        regardless of the acknowledgment timestamp.  The identity is the alarm
        UID and the *original* occurrence start, so moving the occurrence to a
        different display time does not detach the acknowledgment.
        """
        return self._occurrence_acknowledged() is not None

    def acknowledge(
        self, acknowledged_at: date | datetime | None = None
    ) -> datetime:
        """Acknowledge this exact alarm occurrence and persist it on the alarm.

        The acknowledgment is keyed by the alarm UID and the *original* start of
        the occurrence, then stored in an ``X-ACKNOWLEDGED`` property on the
        :class:`~icalendar.cal.alarm.Alarm`.  It therefore survives serializing
        the calendar and reading it back.

        Parameters:
            acknowledged_at: The UTC time of the acknowledgment.  Defaults to
                the current UTC time.

        Returns:
            The UTC datetime that was stored.

        Raises:
            ValueError: If this alarm time is not tied to a recurrence
                occurrence.  Use
                :meth:`Alarms.acknowledge_until
                <icalendar.alarms.Alarms.acknowledge_until>` or set
                :attr:`Alarm.ACKNOWLEDGED
                <icalendar.cal.alarm.Alarm.ACKNOWLEDGED>` for non-recurring
                components instead.
        """
        if self._occurrence is None:
            raise ValueError(
                "This alarm time has no recurrence occurrence to acknowledge. "
                "Use Alarms.acknowledge_until() or set Alarm.ACKNOWLEDGED instead."
            )
        if acknowledged_at is None:
            acknowledged_at = datetime.now(timezone.utc)
        return acknowledge_occurrence(
            self._alarm, self._occurrence, acknowledged_at
        )

    @property
    def alarm(self) -> Alarm:
        """The alarm component."""
        return self._alarm

    @property
    def action(self) -> ACTION | str:
        """The action invoked when this alarm triggers.

        This delegates to :attr:`Alarm.ACTION <icalendar.cal.alarm.Alarm.ACTION>`.
        """
        return self.alarm.ACTION

    @property
    def uid(self) -> str:
        """The persistent, globally unique identifier of this alarm.

        This delegates to :attr:`Alarm.uid <icalendar.cal.alarm.Alarm.uid>`.
        """
        return self.alarm.uid

    @property
    def summary(self) -> str | None:
        """The short summary or subject for this alarm.

        This delegates to :attr:`Alarm.summary <icalendar.cal.alarm.Alarm.summary>`.
        """
        return self.alarm.summary

    @property
    def description(self) -> str | None:
        """A more complete description of the alarm than that provided by the
        SUMMARY property.

        This delegates to :attr:`Alarm.description
        <icalendar.cal.alarm.Alarm.description>`.
        """
        return self.alarm.description

    @property
    def attendees(self) -> list[str]:
        """List of email addresses to notify when this alarm is triggered.

        This delegates to :attr:`Alarm.attendees
        <icalendar.cal.alarm.Alarm.attendees>`.
        """
        return self.alarm.attendees

    @property
    def attachments(self) -> list[vUri | vBinary]:
        """The attachments of this alarm.

        This delegates to :attr:`Alarm.attachments
        <icalendar.cal.alarm.Alarm.attachments>`.
        """
        return self.alarm.attachments

    @property
    def parent(self) -> Parent | None:
        """The component that contains the alarm.

        This is ``None`` if you didn't use :meth:`Alarms.add_component()
        <icalendar.alarms.Alarms.add_component>`.
        """
        return self._parent

    def is_active(self) -> bool:
        """Whether this alarm is active (``True``) or acknowledged (``False``).

        For example, in some calendar software, this is ``True`` until the user
        views the alarm message and dismisses it.

        A per-occurrence acknowledgment (see :meth:`acknowledge`) dismisses this
        exact alarm occurrence by its identity: it stays dismissed even if the
        occurrence is later moved to a different display time.  The
        component-wide "acknowledged until" time and the alarm's
        ``ACKNOWLEDGED`` property keep their existing time-based interpretation.

        Alarms can be in local time without a timezone. To calculate whether
        the alarm has occurred, the time must include timezone information.

        Raises:
            LocalTimezoneMissing: If a timezone is required but not given.
        """
        if self.is_acknowledged():
            return False
        acknowledged = self.acknowledged
        if not acknowledged:
            return True
        if self._snooze_until is not None and self._snooze_until > acknowledged:
            return True
        trigger = self.trigger
        if trigger.tzinfo is None:
            raise LocalTimezoneMissing(
                "A local timezone is required to check if the alarm is still active. "
                "Use Alarms.set_local_timezone()."
            )
        return trigger > acknowledged

    @property
    def trigger(self) -> date:
        """The time at which the alarm triggers.

        If the alarm has been snoozed, this may differ from the TRIGGER property.
        """
        if self._snooze_until is not None and self._snooze_until > self._trigger:
            return self._snooze_until
        return self._trigger


class Alarms:
    """Compute the times and states of alarms.

    This is an example using RFC 9074.
    One alarm is 30 minutes before the event and acknowledged.
    Another alarm is 15 minutes before the event and still active.

    >>> from icalendar import Event, Alarms
    >>> event = Event.from_ical(
    ... '''BEGIN:VEVENT
    ... CREATED:20210301T151004Z
    ... UID:AC67C078-CED3-4BF5-9726-832C3749F627
    ... DTSTAMP:20210301T151004Z
    ... DTSTART;TZID=America/New_York:20210302T103000
    ... DTEND;TZID=America/New_York:20210302T113000
    ... SUMMARY:Meeting
    ... BEGIN:VALARM
    ... UID:8297C37D-BA2D-4476-91AE-C1EAA364F8E1
    ... TRIGGER:-PT30M
    ... ACKNOWLEDGED:20210302T150004Z
    ... DESCRIPTION:Event reminder
    ... ACTION:DISPLAY
    ... END:VALARM
    ... BEGIN:VALARM
    ... UID:8297C37D-BA2D-4476-91AE-C1EAA364F8E1
    ... TRIGGER:-PT15M
    ... DESCRIPTION:Event reminder
    ... ACTION:DISPLAY
    ... END:VALARM
    ... END:VEVENT
    ... ''')
    >>> alarms = Alarms(event)
    >>> len(alarms.times)   # all alarms including those acknowledged
    2
    >>> len(alarms.active)  # the alarms that are not acknowledged, yet
    1
    >>> alarms.active[0].trigger  # this alarm triggers 15 minutes before 10:30
    datetime.datetime(2021, 3, 2, 10, 15, tzinfo=ZoneInfo(key='America/New_York'))

    RFC 9074 specifies that alarms can also be triggered by proximity.
    This is not implemented yet.
    """

    def __init__(self, component: Alarm | Event | Todo | None = None) -> None:
        self._absolute_alarms: list[Alarm] = []
        self._start_alarms: list[Alarm] = []
        self._end_alarms: list[Alarm] = []
        self._start: date | None = None
        self._end: date | None = None
        self._parent: Parent | None = None
        self._last_ack: datetime | None = None
        self._snooze_until: datetime | None = None
        self._local_tzinfo: tzinfo | None = None
        self._occurrence: AlarmOccurrence | None = None

        if component is not None:
            self.add_component(component)

    def add_component(self, component: Alarm | Parent) -> None:
        """Add a component.

        If this is an alarm, it is added.
        Events and Todos are added as a parent and all
        their alarms are added, too.
        """
        if isinstance(component, (Event, Todo)):
            self.set_parent(component)
            self.set_start(component.start)
            self.set_end(component.end)
            if component.is_thunderbird():
                self.acknowledge_until(component.X_MOZ_LASTACK)
                self.snooze_until(component.X_MOZ_SNOOZE_TIME)
            else:
                self.acknowledge_until(component.DTSTAMP)

        for alarm in component.walk("VALARM"):
            self.add_alarm(alarm)

    def set_parent(self, parent: Parent) -> None:
        """Set the parent of all the alarms.

        If you would like to collect alarms from a component, use add_component
        """
        if self._parent is not None and self._parent is not parent:
            raise ValueError("You can only set one parent for this alarm calculation.")
        self._parent = parent

    def add_alarm(self, alarm: Alarm) -> None:
        """Optional: Add an alarm component."""
        trigger = alarm.TRIGGER
        if trigger is None:
            return
        if isinstance(trigger, date):
            self._absolute_alarms.append(alarm)
        elif alarm.TRIGGER_RELATED == "START":
            self._start_alarms.append(alarm)
        else:
            self._end_alarms.append(alarm)

    def set_start(self, dt: date | None) -> None:
        """Set the start of the component.

        If you have only absolute alarms, this is not required.
        If you have alarms relative to the start of a component, set the start here.
        """
        self._start = dt

    def set_end(self, dt: date | None) -> None:
        """Set the end of the component.

        If you have only absolute alarms, this is not required.
        If you have alarms relative to the end of a component, set the end here.
        """
        self._end = dt

    @overload
    def _add(self, dt: datetime, td: timedelta) -> datetime: ...

    @overload
    def _add(self, dt: date, td: timedelta) -> date: ...

    def _add(self, dt: date, td: timedelta) -> date | datetime:
        """Add a timedelta to a datetime.

        :meta private:
        """
        if is_date(dt):
            if td.seconds == 0:
                return dt + td
            dt = to_datetime(dt)
        return normalize_pytz(dt + td)

    def acknowledge_until(self, dt: date | None) -> None:
        """The time in UTC when all the alarms of this component were acknowledged.

        Only the last call counts.

        Since RFC 9074 (Alarm Extension) was created later,
        calendar implementations differ in how they acknowledge alarms.
        For example, Thunderbird and Google Calendar store the last time
        an event has been acknowledged because of an alarm.
        All alarms that happen before this time count as acknowledged.
        """
        self._last_ack = tzp.localize_utc(dt) if dt is not None else None

    def snooze_until(self, dt: date | None) -> None:
        """This is the time in UTC when all the alarms of this component were snoozed.

        Only the last call counts.

        The alarms are supposed to turn up again at dt when they are not acknowledged
        but snoozed.
        """
        self._snooze_until = tzp.localize_utc(dt) if dt is not None else None

    def set_local_timezone(self, tzinfo: tzinfo | str | None) -> None:
        """Set the local timezone.

        Events are sometimes in local time.
        In order to compute the exact time of the alarm, some
        alarms without timezone are considered local.

        Some computations work without setting this, others don't.
        If they need this information, expect a
        :exc:`~icalendar.error.LocalTimezoneMissing` exception
        somewhere down the line.
        """
        self._local_tzinfo = tzp.timezone(tzinfo) if isinstance(tzinfo, str) else tzinfo

    def set_occurrence(self, occurrence: AlarmOccurrence | None) -> None:
        """Tag every computed alarm time with a recurrence occurrence.

        This is used by :class:`RecurringAlarms` so that per-occurrence
        acknowledgments can be matched to the right alarm occurrence.  Set it to
        ``None`` (the default) for components without a recurrence set.
        """
        self._occurrence = occurrence

    @property
    def times(self) -> list[AlarmTime]:
        """Compute and return the times of the alarms given.

        If the information for calculation is incomplete, this will raise a
        :exc:`~icalendar.error.IncompleteAlarmInformation` exception.

        Please make sure to set all the required parameters before calculating.
        If you forget to set the acknowledged times, that is not problem.
        """
        return (
            self._get_end_alarm_times()
            + self._get_start_alarm_times()
            + self._get_absolute_alarm_times()
        )

    def _repeat(self, first: datetime, alarm: Alarm) -> Generator[datetime]:
        """The times when the alarm is triggered relative to start.

        :meta private:
        """
        yield first  # we trigger at the start
        repeat = alarm.repeat
        duration = alarm.DURATION
        if repeat and duration:
            for i in range(1, repeat + 1):
                yield self._add(first, duration * i)

    def _alarm_time(self, alarm: Alarm, trigger: date) -> AlarmTime:
        """Create an alarm time with the additional attributes.

        :meta private:
        """
        if getattr(trigger, "tzinfo", None) is None and self._local_tzinfo is not None:
            trigger = normalize_pytz(trigger.replace(tzinfo=self._local_tzinfo))
        return AlarmTime(
            alarm,
            trigger,
            self._last_ack,
            self._snooze_until,
            self._parent,
            self._occurrence,
        )

    def _get_absolute_alarm_times(self) -> list[AlarmTime]:
        """Return a list of absolute alarm times.

        :meta private:
        """
        return [
            self._alarm_time(alarm, trigger)
            for alarm in self._absolute_alarms
            for trigger in self._repeat(alarm.TRIGGER, alarm)
        ]

    def _get_start_alarm_times(self) -> list[AlarmTime]:
        """Return a list of alarm times relative to the start of the component.

        :meta private:
        """
        if self._start is None and self._start_alarms:
            raise ComponentStartMissing(
                "Use Alarms.set_start because at least one alarm is relative to the "
                "start of a component."
            )
        return [
            self._alarm_time(alarm, trigger)
            for alarm in self._start_alarms
            for trigger in self._repeat(self._add(self._start, alarm.TRIGGER), alarm)
        ]

    def _get_end_alarm_times(self) -> list[AlarmTime]:
        """Return a list of alarm times relative to the end of the component.

        :meta private:
        """
        if self._end is None and self._end_alarms:
            raise ComponentEndMissing(
                "Use Alarms.set_end because at least one alarm is relative to the end "
                "of a component."
            )
        return [
            self._alarm_time(alarm, trigger)
            for alarm in self._end_alarms
            for trigger in self._repeat(self._add(self._end, alarm.TRIGGER), alarm)
        ]

    @property
    def active(self) -> list[AlarmTime]:
        """The alarm times that are still active and not acknowledged.

        This considers snoozed alarms.

        Alarms can be in local time (without a timezone).
        To calculate if the alarm really happened, we need it to be in a timezone.
        If a timezone is required but not given, we throw an
        :exc:`~icalendar.error.IncompleteAlarmInformation`.
        """
        return [alarm_time for alarm_time in self.times if alarm_time.is_active()]


def _as_list(value: object) -> list:
    """Normalize a possibly-multi-valued component property to a list."""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _exdate_keys(event: Event) -> set[datetime]:
    """Collect the original occurrence starts excluded via ``EXDATE``."""
    keys: set[datetime] = set()
    for exdate in _as_list(event.get("EXDATE")):
        for entry in exdate.dts:
            keys.add(_to_utc(entry.dt))
    return keys


def _rdate_starts(event: Event) -> list[datetime]:
    """Collect the additional occurrence starts defined via ``RDATE``."""
    starts: list[datetime] = []
    for rdate in _as_list(event.get("RDATE")):
        for entry in rdate.dts:
            starts.append(_to_utc(entry.dt))
    return starts


def expand_occurrences(
    master: Event,
    *,
    count: int | None = None,
    until: date | datetime | None = None,
) -> list[AlarmOccurrence]:
    """Expand the recurrence set of a master event into occurrences.

    The master is the recurring :class:`~icalendar.cal.event.Event` carrying the
    ``RRULE``, ``RDATE`` and ``EXDATE`` properties.  Overridden occurrences
    (separate ``VEVENT`` components with a ``RECURRENCE-ID``) are *not* handled
    here; use :class:`RecurringAlarms`, which merges them in.

    Each occurrence keeps its *original* start as the identity.  ``EXDATE``
    removes occurrences by that original start.

    Parameters:
        master: The recurring master event.
        count: Optional maximum number of occurrences to generate.  Required to
            bound an ``RRULE`` without ``COUNT`` or ``UNTIL``.
        until: Optional cutoff; occurrences starting after it are dropped.

    Returns:
        The occurrences ordered by their original start.
    """
    start = master.start
    excluded = _exdate_keys(master)
    generated: list[datetime] = []

    rrule = master.get("RRULE")
    if rrule is not None:
        has_bound = "COUNT" in rrule or "UNTIL" in rrule
        if not has_bound and count is None and until is None:
            raise IncompleteAlarmInformation(
                "The RRULE has neither COUNT nor UNTIL; pass count or until to "
                "expand_occurrences()/RecurringAlarms to bound the recurrence set."
            )
        rule = rrulestr(
            rrule.to_ical().decode(),
            dtstart=to_datetime(start),
            ignoretz=getattr(start, "tzinfo", None) is None,
        )
        generated = list(rule)
        if count is not None:
            generated = generated[:count]
        if until is not None:
            cutoff = _to_utc(until)
            generated = [dt for dt in generated if _to_utc(dt) <= cutoff]

    generated.extend(_rdate_starts(master))

    occurrences: list[AlarmOccurrence] = []
    seen: set[datetime] = set()
    for original in sorted(generated):
        original_utc = _to_utc(original)
        if original_utc in excluded or original_utc in seen:
            continue
        seen.add(original_utc)
        occurrences.append(
            AlarmOccurrence.create(original_utc, original, master.end)
        )
    return occurrences


class RecurringAlarms:
    """Compute alarm occurrences across a recurring event and its overrides.

    This expands the recurrence set of one or more recurring
    :class:`~icalendar.cal.event.Event` components and computes every
    :class:`AlarmTime` for every occurrence.  Each alarm time is tagged with the
    :class:`AlarmOccurrence`, which makes per-occurrence acknowledgments
    possible.

    Overriding ``VEVENT`` components (those with a ``RECURRENCE-ID``) replace
    the matching occurrence.  Their actual ``DTSTART`` may differ from the
    original start; the identity stays the original ``RECURRENCE-ID`` so that an
    acknowledgment recorded before the move still finds the same occurrence.
    An override with ``STATUS:CANCELLED`` removes the occurrence, but the
    acknowledgments already stored on the alarm remain untouched.

    Parameters:
        component: A :class:`~icalendar.cal.calendar.Calendar`, a recurring
            master :class:`~icalendar.cal.event.Event`, or an iterable of
            ``VEVENT`` components belonging to the same recurrence set.
        count: Optional bound on the number of occurrences expanded from an
            ``RRULE`` without ``COUNT`` or ``UNTIL``.
        until: Optional cutoff for generated occurrences.
    """

    def __init__(
        self,
        component: Calendar | Event | Iterable[Event],
        *,
        count: int | None = None,
        until: date | datetime | None = None,
    ) -> None:
        if isinstance(component, Calendar):
            events = list(component.walk("VEVENT"))
        elif isinstance(component, Event):
            events = [component]
        else:
            events = list(component)
        self._count = count
        self._until = until
        self._groups: dict[str, list[Event]] = {}
        for event in events:
            self._groups.setdefault(event.uid, []).append(event)

    def _split(self, events: list[Event]) -> tuple[Event | None, dict[datetime, Event]]:
        """Separate the master event from its overrides."""
        master: Event | None = None
        overrides: dict[datetime, Event] = {}
        for event in events:
            recurrence_id = event.get("RECURRENCE-ID")
            if recurrence_id is None:
                master = event
            else:
                overrides[_to_utc(recurrence_id.dt)] = event
        return master, overrides

    def _occurrences(
        self, master: Event, overrides: dict[datetime, Event]
    ) -> list[tuple[AlarmOccurrence, Event]]:
        """Return ``(occurrence, effective_event)`` pairs in order."""
        result: list[tuple[AlarmOccurrence, Event]] = []
        for occurrence in expand_occurrences(
            master, count=self._count, until=self._until
        ):
            override = overrides.pop(occurrence.occurrence_id, None)
            if override is None:
                result.append((occurrence, master))
                continue
            if str(override.status).upper() == "CANCELLED":
                continue
            moved = AlarmOccurrence.create(
                occurrence.occurrence_id, override.start, override.end
            )
            result.append((moved, override if override.walk("VALARM") else master))

        # Overrides whose RECURRENCE-ID is not generated by the rule (for example
        # because a bound cut the expansion short) still represent occurrences.
        for original, override in sorted(overrides.items()):
            if str(override.status).upper() == "CANCELLED":
                continue
            occurrence = AlarmOccurrence.create(original, override.start, override.end)
            result.append(
                (occurrence, override if override.walk("VALARM") else master)
            )
        result.sort(key=lambda pair: pair[0].occurrence_id)
        return result

    def _alarms_for(
        self,
        master: Event,
        effective: Event,
        occurrence: AlarmOccurrence,
    ) -> list[AlarmTime]:
        """Compute the alarm times of one occurrence."""
        alarms = Alarms()
        alarms.set_parent(master)
        alarms.set_occurrence(occurrence)
        if master.is_thunderbird():
            alarms.acknowledge_until(master.X_MOZ_LASTACK)
            alarms.snooze_until(master.X_MOZ_SNOOZE_TIME)
        else:
            alarms.acknowledge_until(master.DTSTAMP)
        alarms.set_start(occurrence.start)
        alarms.set_end(occurrence.end if occurrence.end is not None else effective.end)
        for alarm in effective.walk("VALARM"):
            alarms.add_alarm(alarm)
        return alarms.times

    @property
    def occurrences(self) -> list[AlarmOccurrence]:
        """All occurrences across the grouped recurrence sets, in order."""
        result: list[AlarmOccurrence] = []
        for events in self._groups.values():
            master, overrides = self._split(events)
            if master is None:
                continue
            result.extend(
                occurrence for occurrence, _ in self._occurrences(master, overrides)
            )
        return result

    @property
    def times(self) -> list[AlarmTime]:
        """All alarm times of every occurrence of every grouped event."""
        result: list[AlarmTime] = []
        for events in self._groups.values():
            master, overrides = self._split(events)
            if master is None:
                continue
            for occurrence, effective in self._occurrences(master, overrides):
                result.extend(self._alarms_for(master, effective, occurrence))
        return result

    @property
    def active(self) -> list[AlarmTime]:
        """The alarm times that are still active and not acknowledged."""
        return [alarm_time for alarm_time in self.times if alarm_time.is_active()]


__all__ = [
    "ACKNOWLEDGED_PROPERTY",
    "AlarmOccurrence",
    "AlarmTime",
    "Alarms",
    "ComponentEndMissing",
    "ComponentStartMissing",
    "IncompleteAlarmInformation",
    "RecurringAlarms",
    "acknowledge_occurrence",
    "expand_occurrences",
    "get_occurrence_acknowledgment",
]
