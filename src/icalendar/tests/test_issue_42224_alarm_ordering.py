"""Alarm occurrences can be read in one stable chronological order."""

from datetime import datetime, timedelta, timezone

import pytest

import icalendar.config as cfg
from icalendar import Alarm, Event
from icalendar.alarms import Alarms
from icalendar.error import ComponentEndMissing, LocalTimezoneMissing

UTC = timezone.utc


def _alarm(trigger, related: str | None = None) -> Alarm:
    alarm = Alarm()
    alarm.ACTION = "DISPLAY"
    alarm.add(
        "TRIGGER",
        trigger,
        parameters={"RELATED": related} if related is not None else None,
    )
    return alarm


def test_alarm_sources_and_repeats_are_merged_in_stable_order():
    start = datetime(2025, 4, 7, 9, tzinfo=UTC)
    end = datetime(2025, 4, 7, 10, tzinfo=UTC)
    alarms = Alarms()
    alarms.set_start(start)
    alarms.set_end(end)

    start_alarm = _alarm(-timedelta(minutes=10), "START")
    start_alarm.DURATION = timedelta(minutes=10)
    start_alarm.REPEAT = 1
    absolute_alarm = _alarm(start)
    end_alarm = _alarm(timedelta(0), "END")
    end_alarm.DURATION = timedelta(minutes=15)
    end_alarm.REPEAT = 1
    for alarm in (start_alarm, absolute_alarm, end_alarm):
        alarms.add_alarm(alarm)

    occurrences = alarms.times

    assert [item.trigger for item in occurrences] == [
        start - timedelta(minutes=10),
        start,
        start,
        end,
        end + timedelta(minutes=15),
    ]
    assert [(item.source, item.repeat_index) for item in occurrences] == [
        ("START", 0),
        ("START", 1),
        ("ABSOLUTE", 0),
        ("END", 0),
        ("END", 1),
    ]
    assert occurrences[1].alarm is start_alarm
    assert occurrences[2].alarm is absolute_alarm


def test_dst_transition_is_ordered_by_actual_instant():
    event = Event()
    event.uid = "dst-ordering"
    event.DTSTART = datetime(2025, 3, 29, 9, tzinfo=tz("Europe/Berlin"))
    event.DTEND = datetime(2025, 3, 30, 12, tzinfo=tz("Europe/Berlin"))
    event.add_component(_alarm(-timedelta(minutes=10), "START"))
    event.add_component(_alarm(datetime(2025, 3, 30, 8, 30, tzinfo=UTC)))
    event.add_component(_alarm(timedelta(0), "END"))

    occurrences = event.alarms.times

    assert [item.trigger.astimezone(UTC) for item in occurrences] == [
        datetime(2025, 3, 29, 7, 50, tzinfo=UTC),
        datetime(2025, 3, 30, 8, 30, tzinfo=UTC),
        datetime(2025, 3, 30, 10, 0, tzinfo=UTC),
    ]


def test_floating_alarm_requires_an_explicit_basis_before_mixing():
    alarms = Alarms()
    alarms.set_start(datetime(2025, 3, 30, 12, tzinfo=tz("Europe/Berlin")))
    alarms.add_alarm(_alarm(datetime(2025, 3, 30, 10)))
    alarms.add_alarm(_alarm(datetime(2025, 3, 30, 9, tzinfo=UTC)))

    with pytest.raises(LocalTimezoneMissing, match="set_local_timezone"):
        next(alarms.iter_times())

    alarms.set_local_timezone("Europe/Berlin")
    assert [item.trigger.astimezone(UTC) for item in alarms.iter_times()] == [
        datetime(2025, 3, 30, 8, 0, tzinfo=UTC),
        datetime(2025, 3, 30, 9, 0, tzinfo=UTC),
    ]


def test_next_and_window_do_not_expand_all_repeats(monkeypatch):
    monkeypatch.setattr(cfg, "MAX_ALARM_REPEAT", 1_000_000)
    start = datetime(2025, 4, 7, 9, tzinfo=UTC)
    alarm = _alarm(start)
    alarm.DURATION = timedelta(minutes=1)
    alarm.REPEAT = 1_000_000
    alarms = Alarms(alarm)
    calls = 0
    original = alarms._repeat_trigger

    def count_repeat_trigger(*args):
        nonlocal calls
        calls += 1
        return original(*args)

    monkeypatch.setattr(alarms, "_repeat_trigger", count_repeat_trigger)

    assert next(alarms.iter_times()).trigger == start
    assert calls == 0

    window_start = start + timedelta(minutes=900_000)
    occurrence = next(alarms.iter_times(start=window_start))

    assert occurrence.trigger >= window_start
    assert occurrence.repeat_index >= 900_000
    assert calls < 10


def test_missing_end_names_parent_and_can_skip_only_that_source():
    event = Event()
    event.uid = "missing-end-event"
    event.DTSTART = datetime(2025, 4, 7, 9, tzinfo=UTC)
    alarms = Alarms()
    alarms.set_parent(event)
    alarms.set_start(event.start)
    alarms.add_alarm(_alarm(-timedelta(minutes=10), "START"))
    alarms.add_alarm(_alarm(datetime(2025, 4, 7, 9, 30, tzinfo=UTC)))
    end_alarm = _alarm(timedelta(0), "END")
    alarms.add_alarm(end_alarm)

    with pytest.raises(ComponentEndMissing) as caught:
        next(alarms.iter_times())

    assert caught.value.parent is event
    assert caught.value.alarm is end_alarm
    assert "missing-end-event" in str(caught.value)

    skipped = list(alarms.iter_times(on_error="skip"))
    assert [item.trigger for item in skipped] == [
        datetime(2025, 4, 7, 8, 50, tzinfo=UTC),
        datetime(2025, 4, 7, 9, 30, tzinfo=UTC),
    ]


def tz(name: str):
    from zoneinfo import ZoneInfo

    return ZoneInfo(name)
