"""Complete missing VTIMEZONE components from actual calendar references.

The completion collects the real TZID references from the calendar model
(events, recurrence exceptions and TZID bearing date properties), keeps
supplier provided definitions, generates each resolvable missing timezone
exactly once and leaves unresolvable identifiers untouched with diagnostics
that trace every reference back to its component and property.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from icalendar import (
    Calendar,
    Event,
    Timezone,
    UnresolvableTimezoneError,
)

SHARED_CALENDAR = b"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//test//shared//EN
BEGIN:VEVENT
UID:master@test
SUMMARY:Recurring in Berlin
DTSTART;TZID=Europe/Berlin:20260115T100000
DTEND;TZID=Europe/Berlin:20260115T110000
RRULE:FREQ=WEEKLY
EXDATE;TZID=Europe/Berlin:20260215T100000,20260222T100000
END:VEVENT
BEGIN:VEVENT
UID:master@test
SUMMARY:Moved instance
RECURRENCE-ID;TZID=Europe/Berlin:20260315T100000
DTSTART;TZID=UnknownZone:20260315T120000
DTEND;TZID=UnknownZone:20260315T130000
END:VEVENT
BEGIN:VEVENT
UID:floating@test
SUMMARY:Floating and UTC
DTSTART:20260601T120000
DTEND:20260601T130000Z
DTSTAMP:20260101T000000Z
END:VEVENT
END:VCALENDAR
"""


@pytest.fixture
def calendar() -> Calendar:
    """A calendar referencing Berlin, UnknownZone, floating and UTC values."""
    return Calendar.from_ical(SHARED_CALENDAR)


def test_references_are_collected_from_the_calendar_model(calendar: Calendar):
    """Every TZID bearing property is found, floating and UTC are ignored."""
    references = calendar.get_timezone_references()
    assert references.tzids == ("Europe/Berlin", "UnknownZone")
    assert calendar.get_used_tzids() == {"Europe/Berlin", "UnknownZone"}
    # Berlin appears on a normal event and on an exception, in several props.
    assert references.locations_of("Europe/Berlin") == (
        "VEVENT[master@test].DTSTART",
        "VEVENT[master@test].DTEND",
        "VEVENT[master@test].EXDATE",
        "VEVENT[master@test].EXDATE[1]",
        "VEVENT[master@test].RECURRENCE-ID",
    )
    # UnknownZone is referenced repeatedly but grouped under one TZID.
    assert references.locations_of("UnknownZone") == (
        "VEVENT[master@test].DTSTART",
        "VEVENT[master@test].DTEND",
    )


def test_floating_and_utc_do_not_create_references(calendar: Calendar):
    """Floating dates and UTC datetimes never require a VTIMEZONE."""
    references = calendar.get_timezone_references()
    assert len(references) == 7
    assert "UTC" not in references.tzids
    floating_event = next(
        event for event in calendar.events if event.uid == "floating@test"
    )
    assert floating_event["DTSTART"].params.get("TZID") is None
    assert floating_event["DTEND"].dt.utcoffset() is not None


def test_completion_generates_each_missing_timezone_once(calendar: Calendar):
    """Berlin is added once; UnknownZone stays untouched and is diagnosed."""
    result = calendar.add_missing_timezones()
    assert result.added_tzids == ("Europe/Berlin",)
    assert result.existing_tzids == ()
    assert result.unresolvable_tzids == ("UnknownZone",)
    assert [timezone.tz_name for timezone in calendar.timezones] == [
        "Europe/Berlin"
    ]
    assert calendar.get_missing_tzids() == {"UnknownZone"}


def test_generated_timezone_covers_the_full_referenced_year(calendar: Calendar):
    """The generated VTIMEZONE spans the whole year of every reference."""
    references = calendar.get_timezone_references()
    earliest, latest = references.date_range_of("Europe/Berlin")
    assert (earliest.year, latest.year) == (2026, 2026)
    calendar.add_missing_timezones()
    comment = str(calendar.timezones[0]["COMMENT"])
    assert "from 2026-01-01 to 2026-12-31" in comment


def test_diagnostics_trace_unresolvable_references(calendar: Calendar):
    """UnknownZone only appears in the diagnostics and each reference is listed."""
    result = calendar.add_missing_timezones()
    unknown_references = result.references_of("UnknownZone")
    assert {reference.property_name for reference in unknown_references} == {
        "DTSTART",
        "DTEND",
    }
    assert {
        reference.component.uid for reference in unknown_references
    } == {"master@test"}
    assert result.locations_of("UnknownZone") == (
        "VEVENT[master@test].DTSTART",
        "VEVENT[master@test].DTEND",
    )
    # The unknown properties themselves remain in place.
    exception = next(
        event
        for event in calendar.events
        if event.get("RECURRENCE-ID") is not None
    )
    assert exception["DTSTART"].params["TZID"] == "UnknownZone"


def test_second_run_does_not_duplicate_or_rewrite(calendar: Calendar):
    """Re-running the completion is idempotent."""
    calendar.add_missing_timezones()
    generated = calendar.timezones[0].to_ical()
    result = calendar.add_missing_timezones()
    assert result.added_tzids == ()
    assert len(calendar.timezones) == 1
    assert calendar.timezones[0].to_ical() == generated


def test_supplier_timezone_is_kept_and_not_rewritten(calendar: Calendar):
    """A VTIMEZONE already in the file wins by its literal TZID."""
    supplier = Timezone.from_tzid("Europe/Berlin")
    supplier.add("COMMENT", "supplier provided content")
    supplier_ical = supplier.to_ical()
    calendar.subcomponents.insert(0, supplier)

    result = calendar.add_missing_timezones()
    assert result.existing_tzids == ("Europe/Berlin",)
    assert result.added_tzids == ()
    assert result.unresolvable_tzids == ("UnknownZone",)
    assert len(calendar.timezones) == 1
    assert calendar.timezones[0].to_ical() == supplier_ical

    # A second run still does not duplicate or rewrite the supplier content.
    calendar.add_missing_timezones()
    assert len(calendar.timezones) == 1
    assert calendar.timezones[0].to_ical() == supplier_ical


def test_strict_mode_blocks_the_whole_completion(calendar: Calendar):
    """One unknown TZID aborts everything and leaves the calendar untouched."""
    with pytest.raises(UnresolvableTimezoneError) as exc_info:
        calendar.add_missing_timezones(strict=True)
    assert exc_info.value.tzids == ("UnknownZone",)
    assert exc_info.value.references.locations_of("UnknownZone") == (
        "VEVENT[master@test].DTSTART",
        "VEVENT[master@test].DTEND",
    )
    assert calendar.timezones == []


def test_strict_mode_succeeds_after_removing_the_unknown_reference(
    calendar: Calendar,
):
    """After the unknown TZID is gone, strict completion and parsing work."""
    with pytest.raises(UnresolvableTimezoneError):
        calendar.add_missing_timezones(strict=True)

    for event in calendar.events:
        for name in ("DTSTART", "DTEND"):
            if name in event and event[name].params.get("TZID") == "UnknownZone":
                event.pop(name)

    result = calendar.add_missing_timezones(strict=True)
    assert result.unresolvable_tzids == ()
    assert result.added_tzids == ("Europe/Berlin",)
    assert calendar.get_missing_tzids() == set()

    reparsed = Calendar.from_ical(calendar.to_ical())
    assert [timezone.tz_name for timezone in reparsed.timezones] == [
        "Europe/Berlin"
    ]
    assert reparsed.get_missing_tzids() == set()
    assert reparsed.events[0].start.tzinfo is not None


def test_return_result_false_keeps_the_legacy_none_return(calendar: Calendar):
    """Old callers that ignore the return value keep working."""
    assert calendar.add_missing_timezones(return_result=False) is None
    assert calendar.get_missing_tzids() == {"UnknownZone"}


def test_explicit_dates_override_the_referenced_year(calendar: Calendar):
    """Callers can still pin a custom generation range."""
    calendar.add_missing_timezones(
        first_date=datetime(2020, 1, 1).date(),
        last_date=datetime(2030, 12, 31).date(),
    )
    comment = str(calendar.timezones[0]["COMMENT"])
    assert "from 2020-01-01 to 2030-12-31" in comment


def test_result_lists_dependencies_per_timezone(calendar: Calendar):
    """The result names the events and properties that depend on each TZID."""
    result = calendar.add_missing_timezones()
    berlin_components = result.references.components_of("Europe/Berlin")
    assert {component.uid for component in berlin_components} == {"master@test"}
    assert set(result.references.properties_of("Europe/Berlin")) == {
        "DTSTART",
        "DTEND",
        "EXDATE",
        "RECURRENCE-ID",
    }
    assert result.is_resolved("Europe/Berlin")
    assert not result.is_resolved("UnknownZone")
