"""Tests for :meth:`icalendar.Calendar.to_ical_canonical`.

The canonical export orders top-level components deterministically so
that the same schedule assembled in different batches can be compared
byte for byte, without modifying the calendar or reordering anything
inside the components.
"""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from icalendar import Alarm, Calendar, Event
from icalendar.cal.timezone import Timezone

BERLIN = ZoneInfo("Europe/Berlin")


def _timezone():
    return Timezone.from_tzid("Europe/Berlin")


def _alarm(description, minutes):
    alarm = Alarm()
    alarm.add("ACTION", "DISPLAY")
    alarm.add("TRIGGER", timedelta(minutes=minutes))
    alarm.add("DESCRIPTION", description)
    return alarm


def _main_event():
    event = Event()
    event.add("UID", "uid-main")
    event.add("DTSTAMP", datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc))
    event.add("DTSTART", datetime(2026, 5, 4, 10, 0, tzinfo=BERLIN))
    event.add("SUMMARY", "Main event")
    event.add_component(_alarm("first alarm", -30))
    event.add_component(_alarm("second alarm", -10))
    return event


def _exception_event():
    event = Event()
    event.add("UID", "uid-main")
    event.add("DTSTAMP", datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc))
    event.add("RECURRENCE-ID", datetime(2026, 5, 11, 10, 0, tzinfo=BERLIN))
    event.add("DTSTART", datetime(2026, 5, 11, 12, 0, tzinfo=BERLIN))
    event.add("SUMMARY", "Moved instance")
    return event


def _other_event():
    event = Event()
    event.add("UID", "uid-other")
    event.add("DTSTAMP", datetime(2026, 1, 1, 8, 0, tzinfo=timezone.utc))
    event.add("DTSTART", datetime(2026, 5, 4, 9, 0, tzinfo=BERLIN))
    event.add("SUMMARY", "Other event")
    return event


def _calendar(components):
    calendar = Calendar()
    calendar.add("VERSION", "2.0")
    calendar.add("PRODID", "canonical-test")
    for component in components:
        calendar.add_component(component)
    return calendar


def test_canonical_export_is_independent_of_assembly_order():
    """Two calendars with the same content but different top-level
    insertion order serialize to identical bytes."""
    calendar_a = _calendar(
        [_timezone(), _main_event(), _exception_event(), _other_event()]
    )
    calendar_b = _calendar(
        [_other_event(), _exception_event(), _timezone(), _main_event()]
    )

    # The regular export keeps the input order, so the bytes differ.
    assert calendar_a.to_ical() != calendar_b.to_ical()
    # The canonical export does not depend on the assembly order.
    assert calendar_a.to_ical_canonical() == calendar_b.to_ical_canonical()


def test_canonical_top_level_order_and_recurrence_link():
    """Timezones come first; events are grouped by UID with the main
    event before its exceptions, and reparsing keeps the link."""
    calendar = _calendar(
        [_other_event(), _exception_event(), _timezone(), _main_event()]
    )
    reparsed = Calendar.from_ical(calendar.to_ical_canonical())

    assert [c.name for c in reparsed.subcomponents] == [
        "VTIMEZONE",
        "VEVENT",
        "VEVENT",
        "VEVENT",
    ]
    events = reparsed.walk("VEVENT")
    # uid-other starts at 09:00, the uid-main group at 10:00
    assert str(events[0]["UID"]) == "uid-other"
    assert str(events[1]["UID"]) == "uid-main"
    assert "RECURRENCE-ID" not in events[1]
    # the exception instance follows its main event and stays linked
    assert str(events[2]["UID"]) == "uid-main"
    assert "RECURRENCE-ID" in events[2]
    assert reparsed.timezones[0].tz_name == "Europe/Berlin"


def test_nested_valarm_order_is_preserved():
    """The canonical export does not reorder subcomponents of an event."""
    calendar = _calendar([_timezone(), _main_event()])
    output = calendar.to_ical_canonical().decode()
    assert output.index("first alarm") < output.index("second alarm")

    reparsed = Calendar.from_ical(calendar.to_ical_canonical())
    alarms = reparsed.walk("VALARM")
    assert [str(alarm["DESCRIPTION"]) for alarm in alarms] == [
        "first alarm",
        "second alarm",
    ]


def test_all_day_floating_and_tzid_events_sort_stably():
    """All-day, floating and timezone-aware starts denoting the same
    moment are comparable and ordered deterministically."""

    def event(uid, start):
        new_event = Event()
        new_event.add("UID", uid)
        new_event.add("DTSTART", start)
        return new_event

    # All three denote 2026-05-04 00:00 in their own representation.
    all_day = event("uid-all-day", date(2026, 5, 4))
    floating = event("uid-floating", datetime(2026, 5, 4, 0, 0))
    aware = event("uid-aware", datetime(2026, 5, 4, 2, 0, tzinfo=BERLIN))  # 00:00 UTC

    calendar = _calendar([aware, floating, all_day])
    shuffled = _calendar([floating, aware, all_day])
    assert calendar.to_ical_canonical() == shuffled.to_ical_canonical()

    reparsed = Calendar.from_ical(calendar.to_ical_canonical())
    uids = [str(e["UID"]) for e in reparsed.walk("VEVENT")]
    # same instant: ordered by representation, date < floating < aware
    assert uids == ["uid-all-day", "uid-floating", "uid-aware"]


def test_extension_components_are_kept_and_reproducible():
    """X- components that the event rules cannot interpret are kept
    as-is, ordered deterministically, and survive a round trip."""
    template = (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "PRODID:canonical-test\r\n"
        "{components}"
        "END:VCALENDAR\r\n"
    )
    x_unknown = "BEGIN:X-WR-UNKNOWN\r\nX-PROP:value-1\r\nEND:X-WR-UNKNOWN\r\n"
    x_custom = "BEGIN:X-CUSTOM\r\nX-PROP:value-2\r\nEND:X-CUSTOM\r\n"
    event = "BEGIN:VEVENT\r\nUID:uid-1\r\nDTSTART:20260504T100000Z\r\nEND:VEVENT\r\n"

    calendar_a = Calendar.from_ical(template.format(components=x_unknown + event + x_custom))
    calendar_b = Calendar.from_ical(template.format(components=x_custom + event + x_unknown))

    assert calendar_a.to_ical_canonical() == calendar_b.to_ical_canonical()

    output = calendar_a.to_ical_canonical()
    assert b"value-1" in output
    assert b"value-2" in output
    reparsed = Calendar.from_ical(output)
    names = [c.name for c in reparsed.subcomponents]
    # events still come before the extension components
    assert names == ["VEVENT", "X-CUSTOM", "X-WR-UNKNOWN"]


def test_exports_do_not_modify_the_calendar():
    """Neither the regular nor the canonical export changes the input
    calendar, and repeated canonical exports are identical."""
    calendar = _calendar(
        [_other_event(), _exception_event(), _timezone(), _main_event()]
    )
    original_order = [id(c) for c in calendar.subcomponents]
    original_bytes = calendar.to_ical()

    first = calendar.to_ical_canonical()
    second = calendar.to_ical_canonical()

    assert first == second
    assert [id(c) for c in calendar.subcomponents] == original_order
    assert calendar.to_ical() == original_bytes
    # the regular export still reflects the input order
    names = [c.name for c in Calendar.from_ical(original_bytes).subcomponents]
    assert names == ["VEVENT", "VEVENT", "VTIMEZONE", "VEVENT"]
