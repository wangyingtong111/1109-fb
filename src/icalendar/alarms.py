"""Compute the times and states of alarms.

This takes different calendar software into account and the RFC 9074 (Alarm Extension).

- RFC 9074 defines an ACKNOWLEDGED property in the VALARM.
- Outlook does not export VALARM information.
- Google Calendar uses the DTSTAMP to acknowledge the alarms.
- Thunderbird snoozes the alarms with a X-MOZ-SNOOZE-TIME attribute in the event.
- Thunderbird acknowledges the alarms with a X-MOZ-LASTACK attribute in the event.
- Etar deletes alarms that are acknowledged.
- Nextcloud's Webinterface does not do anything with the alarms when the time passes.
"""

from __future__ import annotations

import heapq
import warnings
from datetime import date, datetime, timedelta, timezone, tzinfo
from math import floor
from typing import TYPE_CHECKING, overload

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
    from collections.abc import Callable, Generator, Iterator

    from icalendar.cal.alarm import Alarm
    from icalendar.enums import ACTION
    from icalendar.prop import vBinary, vUri

Parent = Event | Todo

_SOURCE_ABSOLUTE = "ABSOLUTE"
_SOURCE_END = "END"
_SOURCE_START = "START"
_SOURCE_PRIORITY = {
    _SOURCE_END: 0,
    _SOURCE_START: 1,
    _SOURCE_ABSOLUTE: 2,
}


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
        source: The ``TRIGGER`` source: ``"START"``, ``"END"``, or
            ``"ABSOLUTE"``.
        repeat_index: The zero-based index in the alarm's repeat sequence.
    """

    def __init__(
        self,
        alarm: Alarm,
        trigger: datetime,
        acknowledged_until: datetime | None = None,
        snoozed_until: datetime | None = None,
        parent: Parent | None = None,
        source: str | None = None,
        repeat_index: int = 0,
    ) -> None:
        self._alarm = alarm
        self._parent = parent
        self._trigger = trigger
        self._last_ack = acknowledged_until
        self._snooze_until = snoozed_until
        self._source = source
        self._repeat_index = repeat_index

    @property
    def acknowledged(self) -> datetime | None:
        """The time in UTC at which this alarm was last acknowledged.

        If the alarm was not acknowledged (dismissed), then this is None.
        """
        ack = self.alarm.ACKNOWLEDGED
        if ack is None:
            return self._last_ack
        if self._last_ack is None:
            return ack
        return max(ack, self._last_ack)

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

    @property
    def repeat_index(self) -> int:
        """The zero-based index in the alarm's repeat sequence.

        The initial trigger has index ``0``. Additional triggers produced by
        ``REPEAT`` have indices ``1`` through ``REPEAT``.
        """
        return self._repeat_index

    @property
    def source(self) -> str | None:
        """The source of the trigger: ``"START"``, ``"END"``, ``"ABSOLUTE"``.

        This is ``None`` for an :class:`AlarmTime` created directly without
        providing the source.
        """
        return self._source

    @property
    def trigger_source(self) -> str | None:
        """Alias for :attr:`source`."""
        return self._source

    def is_active(self) -> bool:
        """Whether this alarm is active (``True``) or acknowledged (``False``).

        For example, in some calendar software, this is ``True`` until the user
        views the alarm message and dismisses it.

        Alarms can be in local time without a timezone. To calculate whether
        the alarm has occurred, the time must include timezone information.

        Raises:
            LocalTimezoneMissing: If a timezone is required but not given.
        """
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
        if self._snooze_until is not None:
            if getattr(self._trigger, "tzinfo", None) is None:
                raise LocalTimezoneMissing(
                    "A local timezone is required to compare a snoozed alarm with "
                    "its trigger. Use Alarms.set_local_timezone()."
                )
            if self._snooze_until > self._trigger:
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
        self._alarm_entries: list[tuple[Alarm, str]] = []
        self._start: date | None = None
        self._end: date | None = None
        self._parent: Parent | None = None
        self._last_ack: datetime | None = None
        self._snooze_until: datetime | None = None
        self._local_tzinfo: tzinfo | None = None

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
            source = _SOURCE_ABSOLUTE
        elif alarm.TRIGGER_RELATED == "START":
            self._start_alarms.append(alarm)
            source = _SOURCE_START
        else:
            self._end_alarms.append(alarm)
            source = _SOURCE_END
        self._alarm_entries.append((alarm, source))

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

    @property
    def times(self) -> list[AlarmTime]:
        """Compute and return the times of the alarms in chronological order.

        The result merges alarms relative to the start, relative to the end,
        and absolute alarms. Repeats are ordered by their actual trigger
        instant. Equal instants use a stable source, alarm registration, and
        repeat-index order.

        If the information for calculation is incomplete, this will raise a
        :exc:`~icalendar.error.IncompleteAlarmInformation` exception.

        Please make sure to set all the required parameters before calculating.
        If you forget to set the acknowledged times, that is not problem.

        If floating and timezone-aware triggers are mixed and no local
        timezone was configured, this legacy list falls back to the old
        grouped order. Use :meth:`iter_times` when a comparison basis must be
        explicit.
        """
        try:
            return list(self.iter_times())
        except LocalTimezoneMissing:
            if self._local_tzinfo is not None:
                raise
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

    def _alarm_time(
        self,
        alarm: Alarm,
        trigger: date,
        source: str | None = None,
        repeat_index: int = 0,
    ) -> AlarmTime:
        """Create an alarm time with the additional attributes.

        :meta private:
        """
        trigger = self._localize_trigger(trigger)
        return AlarmTime(
            alarm,
            trigger,
            self._last_ack,
            self._snooze_until,
            self._parent,
            source,
            repeat_index,
        )

    def _missing_anchor(
        self,
        error_type: type[IncompleteAlarmInformation],
        message: str,
        alarm: Alarm | None = None,
    ) -> IncompleteAlarmInformation:
        """Add the parent context to a missing anchor error.

        :meta private:
        """
        if self._parent is not None:
            identity = self._parent.uid or self._parent.summary
            if identity:
                message = f"{message} The alarm belongs to {identity!r}."
        error = error_type(message)
        error.alarm = alarm
        error.parent = self._parent
        error.component = self._parent
        error.event = self._parent if isinstance(self._parent, Event) else None
        error.todo = self._parent if isinstance(self._parent, Todo) else None
        return error

    def _get_absolute_alarm_times(self) -> list[AlarmTime]:
        """Return a list of absolute alarm times.

        :meta private:
        """
        return [
            self._alarm_time(alarm, trigger, _SOURCE_ABSOLUTE, index)
            for alarm in self._absolute_alarms
            for index, trigger in enumerate(self._repeat(alarm.TRIGGER, alarm))
        ]

    def _get_start_alarm_times(self) -> list[AlarmTime]:
        """Return a list of alarm times relative to the start of the component.

        :meta private:
        """
        if self._start is None and self._start_alarms:
            raise self._missing_anchor(
                ComponentStartMissing,
                "Use Alarms.set_start because at least one alarm is relative to the "
                "start of a component.",
                self._start_alarms[0],
            )
        return [
            self._alarm_time(alarm, trigger, _SOURCE_START, index)
            for alarm in self._start_alarms
            for index, trigger in enumerate(
                self._repeat(self._add(self._start, alarm.TRIGGER), alarm)
            )
        ]

    def _get_end_alarm_times(self) -> list[AlarmTime]:
        """Return a list of alarm times relative to the end of the component.

        :meta private:
        """
        if self._end is None and self._end_alarms:
            raise self._missing_anchor(
                ComponentEndMissing,
                "Use Alarms.set_end because at least one alarm is relative to the end "
                "of a component.",
                self._end_alarms[0],
            )
        return [
            self._alarm_time(alarm, trigger, _SOURCE_END, index)
            for alarm in self._end_alarms
            for index, trigger in enumerate(
                self._repeat(self._add(self._end, alarm.TRIGGER), alarm)
            )
        ]

    def _localize_trigger(self, trigger: date) -> date:
        """Interpret a floating trigger in the configured local timezone.

        :meta private:
        """
        if getattr(trigger, "tzinfo", None) is None and self._local_tzinfo is not None:
            return normalize_pytz(
                tzp.localize(to_datetime(trigger), self._local_tzinfo)
            )
        return trigger

    def _comparable_trigger(self, trigger: date) -> datetime:
        """Return a value whose natural ordering is the trigger instant.

        Floating values stay naive when no local timezone was configured.
        Mixing them with timezone-aware values is rejected before ordering.

        :meta private:
        """
        value = to_datetime(self._localize_trigger(trigger))
        if value.tzinfo is None:
            return value
        return value.astimezone(timezone.utc)

    def _trigger_mode(self, trigger: date) -> int:
        """Return ``0`` for floating values and ``1`` for aware values.

        :meta private:
        """
        return 0 if getattr(trigger, "tzinfo", None) is None else 1

    def _ordering_key(
        self,
        alarm_time: AlarmTime,
        source: str,
        alarm_order: int,
    ) -> tuple[int, datetime, int, int, int]:
        """Create the stable key used to merge alarm occurrences.

        :meta private:
        """
        trigger = alarm_time.trigger
        return (
            self._trigger_mode(trigger),
            self._comparable_trigger(trigger),
            _SOURCE_PRIORITY[source],
            alarm_order,
            alarm_time.repeat_index,
        )

    def _handle_alarm_error(
        self,
        error: IncompleteAlarmInformation,
        on_error: str | Callable[[IncompleteAlarmInformation], object],
    ) -> None:
        """Apply the caller-selected policy for an uncomputable alarm.

        :meta private:
        """
        if callable(on_error):
            on_error(error)
            return
        if on_error == "raise":
            raise error
        if on_error == "skip":
            return
        if on_error == "warn":
            warnings.warn(str(error), RuntimeWarning, stacklevel=3)
            return
        raise ValueError("on_error must be 'raise', 'skip', 'warn', or a callable.")

    def _first_trigger(self, alarm: Alarm, source: str) -> date:
        """Compute the initial trigger for one alarm source.

        :meta private:
        """
        if source == _SOURCE_ABSOLUTE:
            return alarm.TRIGGER
        if source == _SOURCE_START:
            return self._add(self._start, alarm.TRIGGER)
        return self._add(self._end, alarm.TRIGGER)

    def _repeat_trigger(
        self,
        first: date,
        duration: timedelta,
        index: int,
    ) -> date:
        """Compute one trigger without expanding preceding repetitions.

        :meta private:
        """
        if index == 0:
            return first
        return self._add(first, duration * index)

    def _skip_to_window_start(
        self,
        first: date,
        duration: timedelta,
        repeat: int,
        start: datetime,
    ) -> int:
        """Find the first positive-direction repeat at or after ``start``.

        The calculation jumps close to the requested instant and only adjusts
        over the small discrepancy that daylight-saving transitions can cause.

        :meta private:
        """
        first_key = self._comparable_trigger(first)
        if first_key >= start:
            return 0
        if self._snooze_until is not None and start <= self._snooze_until:
            return 0

        step = duration.total_seconds()
        if step <= 0:
            return 0
        try:
            index = floor((start - first_key).total_seconds() / step)
        except (OverflowError, ValueError):
            return 0
        index = max(0, min(repeat, index))

        while index > 0:
            previous = self._localize_trigger(
                self._repeat_trigger(first, duration, index - 1)
            )
            if self._comparable_trigger(previous) < start:
                break
            index -= 1

        while index <= repeat:
            current = self._localize_trigger(
                self._repeat_trigger(first, duration, index)
            )
            if self._comparable_trigger(current) >= start:
                break
            index += 1
        return index

    def _iter_sequence(
        self,
        alarm: Alarm,
        first: date,
        source: str,
        alarm_order: int,
        start: datetime | None,
        end: datetime | None,
    ) -> Iterator[tuple[tuple[int, datetime, int, int, int], AlarmTime]]:
        """Yield one alarm's occurrences lazily in trigger order.

        :meta private:
        """
        repeat = alarm.repeat
        duration = alarm.DURATION
        has_repeats = bool(repeat and duration)
        max_index = repeat if has_repeats else 0

        if not has_repeats or duration >= timedelta(0):
            index = 0
            if has_repeats and duration > timedelta(0) and start is not None:
                index = self._skip_to_window_start(first, duration, repeat, start)
            while index <= max_index:
                trigger = (
                    first
                    if index == 0
                    else self._repeat_trigger(first, duration, index)
                )
                alarm_time = self._alarm_time(alarm, trigger, source, index)
                key = self._ordering_key(alarm_time, source, alarm_order)
                if start is not None and key[1] < start:
                    index += 1
                    continue
                if end is not None and key[1] > end:
                    return
                yield key, alarm_time
                index += 1
            return

        index = max_index
        while index >= 0:
            trigger = (
                first if index == 0 else self._repeat_trigger(first, duration, index)
            )
            alarm_time = self._alarm_time(alarm, trigger, source, index)
            key = self._ordering_key(alarm_time, source, alarm_order)
            if start is not None and key[1] < start:
                index -= 1
                continue
            if end is not None and key[1] > end:
                index -= 1
                continue
            yield key, alarm_time
            index -= 1

    def iter_times(
        self,
        start: date | None = None,
        end: date | None = None,
        *,
        on_error: str | Callable[[IncompleteAlarmInformation], object] = "raise",
    ) -> Iterator[AlarmTime]:
        """Iterate over alarm occurrences in chronological order.

        This is the lazy counterpart to :attr:`times`. It returns the earliest
        occurrence first and only advances each alarm's repeat sequence as the
        caller consumes results.

        Parameters:
            start: Optional inclusive lower bound for the trigger instant.
            end: Optional inclusive upper bound for the trigger instant.
            on_error: How to handle an alarm source that cannot be computed.
                ``"raise"`` raises the documented
                :exc:`~icalendar.error.IncompleteAlarmInformation` subclass.
                ``"skip"`` omits that source and continues with computable
                alarms. ``"warn"`` emits a runtime warning and skips it. A
                callable receives the error and then the source is skipped.

        Raises:
            LocalTimezoneMissing: If floating dates and timezone-aware dates
                would be compared without a configured local timezone.
            IncompleteAlarmInformation: If required start/end information is
                missing and ``on_error="raise"``.

        Equal instants are ordered by source (end, start, absolute), then by
        the order in which their alarms were added, then by repeat index.
        """
        if not callable(on_error) and on_error not in {"raise", "skip", "warn"}:
            raise ValueError("on_error must be 'raise', 'skip', 'warn', or a callable.")

        missing_sources: set[str] = set()
        if self._end is None and any(
            source == _SOURCE_END for _, source in self._alarm_entries
        ):
            self._handle_alarm_error(
                self._missing_anchor(
                    ComponentEndMissing,
                    "Use Alarms.set_end because at least one alarm is relative to "
                    "the end of a component.",
                    next(
                        alarm
                        for alarm, source in self._alarm_entries
                        if source == _SOURCE_END
                    ),
                ),
                on_error,
            )
            missing_sources.add(_SOURCE_END)
        if self._start is None and any(
            source == _SOURCE_START for _, source in self._alarm_entries
        ):
            self._handle_alarm_error(
                self._missing_anchor(
                    ComponentStartMissing,
                    "Use Alarms.set_start because at least one alarm is relative to "
                    "the start of a component.",
                    next(
                        alarm
                        for alarm, source in self._alarm_entries
                        if source == _SOURCE_START
                    ),
                ),
                on_error,
            )
            missing_sources.add(_SOURCE_START)

        entries = [
            (alarm, source, order)
            for order, (alarm, source) in enumerate(self._alarm_entries)
            if source not in missing_sources
        ]
        if not entries:
            return

        first_alarm_times = [
            self._alarm_time(alarm, self._first_trigger(alarm, source), source, 0)
            for alarm, source, _ in entries
        ]
        modes = {self._trigger_mode(item.trigger) for item in first_alarm_times}
        if len(modes) > 1 and self._local_tzinfo is None:
            raise LocalTimezoneMissing(
                "A local timezone is required to compare alarms with and without "
                "a timezone. Use Alarms.set_local_timezone()."
            )

        start_instant = None
        if start is not None:
            start_instant = self._comparable_trigger(start)
            if modes and self._trigger_mode(start) not in modes:
                raise LocalTimezoneMissing(
                    "A local timezone is required to compare the time window with "
                    "the alarms. Use Alarms.set_local_timezone()."
                )
        end_instant = None
        if end is not None:
            end_instant = self._comparable_trigger(end)
            if modes and self._trigger_mode(end) not in modes:
                raise LocalTimezoneMissing(
                    "A local timezone is required to compare the time window with "
                    "the alarms. Use Alarms.set_local_timezone()."
                )

        sequences = [
            self._iter_sequence(
                alarm,
                self._first_trigger(alarm, source),
                source,
                order,
                start_instant,
                end_instant,
            )
            for alarm, source, order in entries
        ]
        for _, alarm_time in heapq.merge(*sequences, key=lambda item: item[0]):
            yield alarm_time

    def times_between(
        self,
        start: date | None = None,
        end: date | None = None,
        *,
        on_error: str | Callable[[IncompleteAlarmInformation], object] = "raise",
    ) -> list[AlarmTime]:
        """Return alarm occurrences inside an inclusive time window."""
        return list(self.iter_times(start, end, on_error=on_error))

    def __iter__(self) -> Iterator[AlarmTime]:
        """Iterate over alarm occurrences in chronological order."""
        return self.iter_times()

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


__all__ = [
    "AlarmTime",
    "Alarms",
    "ComponentEndMissing",
    "ComponentStartMissing",
    "IncompleteAlarmInformation",
]
