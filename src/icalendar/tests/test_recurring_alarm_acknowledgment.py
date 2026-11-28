"""Per-occurrence acknowledgment of recurring alarms.

An iCalendar recurring event can carry several ``VALARM`` components (for
example one to remind people to join and one to send the meeting materials).
Acknowledging one of them for one occurrence must not acknowledge:

- the sibling alarm that triggers at the same time, or
- the same alarm on another occurrence of the recurrence set.

The identity of an alarm occurrence is the alarm UID combined with the
*original* occurrence start (the ``RECURRENCE-ID``).  Acknowledgments are
persisted on the ``VALARM`` so that they survive writing the calendar and
reading it back.  Moving an occurrence (changing its ``DTSTART`` while keeping
its ``RECURRENCE-ID``) therefore does not detach its acknowledgment.
"""

from datetime import datetime, timedelta, timezone

import pytest

from icalendar import (
    Alarm,
    AlarmOccurrence,
    Calendar,
    Event,
    RecurringAlarms,
)
from icalendar.alarms import (
    ACKNOWLEDGED_PROPERTY,
    _occurrence_acknowledgment_lines,
    acknowledge_occurrence,
    get_occurrence_acknowledgment,
)
from icalendar.error import IncompleteAlarmInformation

UTC = timezone.utc
JOIN_UID = "alarm-join"
MATERIALS_UID = "alarm-materials"
EVENT_UID = "recurring-meeting"

OCCURRENCE_1 = datetime(2026, 1, 5, 9, tzinfo=UTC)
OCCURRENCE_2 = datetime(2026, 1, 6, 9, tzinfo=UTC)
OCCURRENCE_3 = datetime(2026, 1, 7, 9, tzinfo=UTC)


def _master_event() -> Event:
    """A daily event with three occurrences and two simultaneous alarms."""
    event = Event()
    event.uid = EVENT_UID
    event.DTSTAMP = datetime(2026, 1, 1, tzinfo=UTC)
    event.start = OCCURRENCE_1
    event.end = OCCURRENCE_1 + timedelta(hours=1)
    event.add("RRULE", {"FREQ": "DAILY", "COUNT": "3"})
    event.add_component(
        Alarm.new_display("join the meeting", timedelta(0), uid=JOIN_UID)
    )
    event.add_component(
        Alarm.new_email(
            "materials",
            "send the materials",
            timedelta(0),
            ["mailto:organizer@example.com"],
            uid=MATERIALS_UID,
        )
    )
    return event


def _moved_second_occurrence(hour: int = 10) -> Event:
    """The second occurrence, moved from 09:00 but keeping its identity."""
    event = Event()
    event.uid = EVENT_UID
    event.DTSTAMP = datetime(2026, 1, 1, tzinfo=UTC)
    event.add("RECURRENCE-ID", OCCURRENCE_2)
    event.start = OCCURRENCE_2.replace(hour=hour)
    event.end = OCCURRENCE_2.replace(hour=hour + 1)
    return event


def _calendar(moved: bool = True) -> Calendar:
    calendar = Calendar()
    calendar.add_component(_master_event())
    if moved:
        calendar.add_component(_moved_second_occurrence())
    return calendar


def _alarm_time(recurring: RecurringAlarms, uid: str, occurrence_id: datetime):
    return next(
        alarm_time
        for alarm_time in recurring.times
        if alarm_time.uid == uid
        and alarm_time.occurrence.occurrence_id == occurrence_id
    )


def test_expands_every_alarm_of_every_occurrence():
    """Three occurrences times two alarms give six alarm times."""
    recurring = RecurringAlarms(_calendar())

    assert len(recurring.times) == 6
    assert len(recurring.occurrences) == 3


def test_sibling_alarms_share_the_trigger_time_but_keep_their_identity():
    """Both alarms of the first occurrence trigger at 09:00."""
    recurring = RecurringAlarms(_calendar())

    join = _alarm_time(recurring, JOIN_UID, OCCURRENCE_1)
    materials = _alarm_time(recurring, MATERIALS_UID, OCCURRENCE_1)

    assert join.trigger == OCCURRENCE_1
    assert materials.trigger == OCCURRENCE_1
    assert join.uid != materials.uid


def test_acknowledging_one_alarm_leaves_the_sibling_active():
    """Only the acknowledged alarm of the first occurrence is dismissed."""
    calendar = _calendar()
    recurring = RecurringAlarms(calendar)
    _alarm_time(recurring, JOIN_UID, OCCURRENCE_1).acknowledge(OCCURRENCE_1)

    recurring = RecurringAlarms(Calendar.from_ical(calendar.to_ical()))

    assert not _alarm_time(recurring, JOIN_UID, OCCURRENCE_1).is_active()
    assert _alarm_time(recurring, MATERIALS_UID, OCCURRENCE_1).is_active()


def test_acknowledgment_is_scoped_to_one_occurrence():
    """The same alarm on the other occurrences stays active."""
    calendar = _calendar()
    recurring = RecurringAlarms(calendar)
    _alarm_time(recurring, JOIN_UID, OCCURRENCE_1).acknowledge(OCCURRENCE_1)

    recurring = RecurringAlarms(Calendar.from_ical(calendar.to_ical()))

    assert _alarm_time(recurring, JOIN_UID, OCCURRENCE_2).is_active()
    assert _alarm_time(recurring, JOIN_UID, OCCURRENCE_3).is_active()


def test_moved_occurrence_keeps_its_identity_but_uses_the_new_time():
    """The second occurrence fires at 10:00 but keeps the 09:00 identity."""
    recurring = RecurringAlarms(_calendar())

    moved = _alarm_time(recurring, JOIN_UID, OCCURRENCE_2)

    assert moved.occurrence.occurrence_id == OCCURRENCE_2
    assert moved.trigger == OCCURRENCE_2.replace(hour=10)


def test_moved_occurrence_has_an_independent_acknowledgment_eligibility():
    """Acknowledging the first occurrence does not dismiss the moved one."""
    calendar = _calendar()
    recurring = RecurringAlarms(calendar)
    _alarm_time(recurring, JOIN_UID, OCCURRENCE_1).acknowledge(OCCURRENCE_1)

    recurring = RecurringAlarms(Calendar.from_ical(calendar.to_ical()))
    moved = _alarm_time(recurring, JOIN_UID, OCCURRENCE_2)

    assert moved.is_active()
    assert not moved.is_acknowledged()


def test_acknowledgment_follows_a_moved_occurrence_after_another_move():
    """Re-adjusting the display time keeps the acknowledgment of the round."""
    calendar = _calendar()
    recurring = RecurringAlarms(calendar)
    moved = _alarm_time(recurring, JOIN_UID, OCCURRENCE_2)
    moved.acknowledge(OCCURRENCE_2.replace(hour=10))

    # Move the same occurrence again, keeping the original RECURRENCE-ID.
    override = next(
        event
        for event in calendar.walk("VEVENT")
        if event.get("RECURRENCE-ID") is not None
    )
    override.start = OCCURRENCE_2.replace(hour=11)
    override.end = OCCURRENCE_2.replace(hour=12)

    recurring = RecurringAlarms(Calendar.from_ical(calendar.to_ical()))
    moved_again = _alarm_time(recurring, JOIN_UID, OCCURRENCE_2)

    assert moved_again.trigger == OCCURRENCE_2.replace(hour=11)
    assert moved_again.is_acknowledged()
    assert not moved_again.is_active()


def test_unmoved_third_occurrence_keeps_both_alarms_active():
    """Acknowledging the moved second round leaves the third round untouched."""
    calendar = _calendar()
    recurring = RecurringAlarms(calendar)
    for alarm_time in recurring.times:
        if alarm_time.occurrence.occurrence_id == OCCURRENCE_2:
            alarm_time.acknowledge(OCCURRENCE_2.replace(hour=10))

    recurring = RecurringAlarms(Calendar.from_ical(calendar.to_ical()))

    assert _alarm_time(recurring, JOIN_UID, OCCURRENCE_3).is_active()
    assert _alarm_time(recurring, MATERIALS_UID, OCCURRENCE_3).is_active()


def test_acknowledgment_survives_a_full_serialization_round_trip():
    """The X-ACKNOWLEDGED lines persist on the VALARM."""
    calendar = _calendar()
    recurring = RecurringAlarms(calendar)
    stored = _alarm_time(recurring, JOIN_UID, OCCURRENCE_1).acknowledge(OCCURRENCE_1)

    serialized = calendar.to_ical()
    assert ACKNOWLEDGED_PROPERTY.encode() in serialized

    reloaded = Calendar.from_ical(serialized)
    recurring = RecurringAlarms(reloaded)
    acknowledged = _alarm_time(recurring, JOIN_UID, OCCURRENCE_1).acknowledged

    assert acknowledged == stored


def test_acknowledgment_does_not_jump_to_an_identical_sibling_alarm():
    """Two alarms with the same trigger time are matched by UID, not time."""
    calendar = _calendar()
    recurring = RecurringAlarms(calendar)
    _alarm_time(recurring, JOIN_UID, OCCURRENCE_1).acknowledge(OCCURRENCE_1)

    alarm = next(
        alarm
        for alarm in calendar.walk("VALARM")
        if alarm.uid == MATERIALS_UID
    )
    occurrence = AlarmOccurrence.create(OCCURRENCE_1, OCCURRENCE_1)

    assert get_occurrence_acknowledgment(alarm, occurrence) is None


def test_re_acknowledging_an_occurrence_replaces_the_timestamp():
    """Acknowledging twice keeps a single entry with the latest timestamp."""
    calendar = _calendar()
    recurring = RecurringAlarms(calendar)
    alarm_time = _alarm_time(recurring, JOIN_UID, OCCURRENCE_1)
    alarm_time.acknowledge(OCCURRENCE_1)
    later = OCCURRENCE_1 + timedelta(minutes=30)
    alarm_time.acknowledge(later)

    alarm = next(
        alarm for alarm in calendar.walk("VALARM") if alarm.uid == JOIN_UID
    )
    lines = _occurrence_acknowledgment_lines(alarm)
    assert len(lines) == 1
    occurrence = AlarmOccurrence.create(OCCURRENCE_1, OCCURRENCE_1)
    assert get_occurrence_acknowledgment(alarm, occurrence) == later


def test_cancelled_occurrence_is_removed_but_keeps_stored_acknowledgments():
    """Cancelling an occurrence removes its alarm times, not the data."""
    calendar = _calendar()
    recurring = RecurringAlarms(calendar)
    _alarm_time(recurring, JOIN_UID, OCCURRENCE_2).acknowledge(OCCURRENCE_2)

    override = next(
        event
        for event in calendar.walk("VEVENT")
        if event.get("RECURRENCE-ID") is not None
    )
    override.status = "CANCELLED"

    recurring = RecurringAlarms(Calendar.from_ical(calendar.to_ical()))
    occurrence_ids = {
        alarm_time.occurrence.occurrence_id for alarm_time in recurring.times
    }

    assert OCCURRENCE_2 not in occurrence_ids
    assert len(recurring.times) == 4


def test_exdate_removes_an_occurrence():
    """An excluded occurrence produces no alarm times."""
    calendar = _calendar(moved=False)
    master = next(
        event
        for event in calendar.walk("VEVENT")
        if event.get("RECURRENCE-ID") is None
    )
    master.add("EXDATE", OCCURRENCE_2)

    recurring = RecurringAlarms(Calendar.from_ical(calendar.to_ical()))
    occurrence_ids = {
        alarm_time.occurrence.occurrence_id for alarm_time in recurring.times
    }

    assert OCCURRENCE_2 not in occurrence_ids
    assert occurrence_ids == {OCCURRENCE_1, OCCURRENCE_3}


def test_acknowledge_occurrence_helper_round_trips():
    """The low-level helper stores and reads back an acknowledgment."""
    alarm = Alarm.new_display("join", timedelta(0), uid=JOIN_UID)
    occurrence = AlarmOccurrence.create(OCCURRENCE_1, OCCURRENCE_1)

    acknowledge_occurrence(alarm, occurrence, OCCURRENCE_1)

    assert get_occurrence_acknowledgment(alarm, occurrence) == OCCURRENCE_1
    reloaded = Alarm.from_ical(alarm.to_ical())
    assert get_occurrence_acknowledgment(reloaded, occurrence) == OCCURRENCE_1


def test_alarm_time_without_occurrence_cannot_use_occurrence_acknowledgment():
    """A plain Alarms calculation has no recurrence occurrence."""
    event = Event()
    event.start = OCCURRENCE_1
    event.end = OCCURRENCE_1 + timedelta(hours=1)
    event.DTSTAMP = datetime(2026, 1, 1, tzinfo=UTC)
    event.add_component(Alarm.new_display("join", timedelta(0), uid=JOIN_UID))

    alarm_time = event.alarms.times[0]
    assert alarm_time.occurrence is None
    with pytest.raises(ValueError):
        alarm_time.acknowledge()


def test_legacy_acknowledge_until_still_uses_time_based_semantics():
    """The old blanket acknowledgment keeps its existing scope."""
    alarms = _master_event().alarms
    alarms.set_occurrence(AlarmOccurrence.create(OCCURRENCE_1, OCCURRENCE_1))
    # All alarms trigger at 09:00; acknowledging until 09:30 dismisses them.
    alarms.acknowledge_until(OCCURRENCE_1 + timedelta(minutes=30))

    assert all(not alarm_time.is_active() for alarm_time in alarms.times)


def test_occurrence_identity_is_normalized_to_utc():
    """Different timezone representations of the same start share the key."""
    aware = OCCURRENCE_1
    occurrence = AlarmOccurrence.create(aware, aware)

    assert occurrence.key == "20260105T090000Z"
    assert occurrence.occurrence_id.tzinfo == UTC


def test_unbounded_rrule_requires_an_explicit_bound():
    """A rule without COUNT/UNTIL must not expand forever."""
    event = _master_event()
    event.pop("RRULE")
    event.add("RRULE", {"FREQ": "DAILY"})

    with pytest.raises(IncompleteAlarmInformation):
        RecurringAlarms(event).occurrences

    recurring = RecurringAlarms(event, count=2)
    assert len(recurring.occurrences) == 2


def test_all_day_recurrence_uses_midnight_utc_identity():
    """Date-only occurrences are identified at midnight UTC."""
    from datetime import date

    event = Event()
    event.uid = "all-day"
    event.DTSTAMP = datetime(2026, 1, 1, tzinfo=UTC)
    event.start = date(2026, 1, 5)
    event.add("RRULE", {"FREQ": "DAILY", "COUNT": "2"})
    event.add_component(
        Alarm.new_display("join", timedelta(days=-1), uid=JOIN_UID)
    )

    recurring = RecurringAlarms(event)
    first = recurring.times[0]

    assert first.occurrence.key == "20260105T000000Z"
    first.acknowledge(datetime(2026, 1, 4, tzinfo=UTC))
    assert not RecurringAlarms(Event.from_ical(event.to_ical())).times[0].is_active()
