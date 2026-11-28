"""Tests for consolidating overlapping FREEBUSY periods."""

from datetime import datetime, timedelta, timezone

from icalendar import FBTYPE, FreeBusy, vPeriod


def utc(hour: int, minute: int = 0) -> datetime:
    return datetime(2025, 4, 7, hour, minute, tzinfo=timezone.utc)


def add_period(
    free_busy: FreeBusy,
    start: datetime,
    end: datetime,
    fbtype: FBTYPE = FBTYPE.BUSY,
    source: str | None = None,
) -> None:
    parameters = {"FBTYPE": fbtype}
    if source is not None:
        parameters["X-SOURCE"] = source
    free_busy.add("FREEBUSY", (start, end), parameters=parameters)


def test_consolidation_removes_lower_priority_overlap_and_keeps_original_export():
    free_busy = FreeBusy()
    add_period(free_busy, utc(9), utc(11), FBTYPE.BUSY_TENTATIVE)
    add_period(free_busy, utc(10), utc(12), FBTYPE.BUSY)

    original = free_busy.to_ical()
    slots = free_busy.consolidated_periods(utc(9), utc(12))

    assert [(slot.start, slot.end, slot.fbtype) for slot in slots] == [
        (utc(9), utc(10), FBTYPE.BUSY_TENTATIVE),
        (utc(10), utc(12), FBTYPE.BUSY),
    ]
    assert free_busy.to_ical() == original
    assert free_busy.to_ical(consolidate=True, start=utc(9), end=utc(12)) != original


def test_consolidation_uses_actual_instants_and_keeps_tied_sources():
    plus_one = timezone(timedelta(hours=1))
    free_busy = FreeBusy()
    add_period(free_busy, utc(9), utc(11), FBTYPE.BUSY_TENTATIVE, "tentative")
    add_period(free_busy, utc(10), utc(11, 30), FBTYPE.BUSY, "A")
    add_period(
        free_busy,
        utc(11).astimezone(plus_one),
        utc(12, 30).astimezone(plus_one),
        FBTYPE.BUSY,
        "B",
    )

    slots = free_busy.consolidated_periods(utc(9, 30), utc(12))

    assert [(slot.start, slot.end) for slot in slots] == [
        (utc(9, 30), utc(10)),
        (utc(10), utc(11)),
        (utc(11), utc(11, 30)),
        (utc(11, 30), utc(12)),
    ]
    assert [slot.source_ids for slot in slots] == [
        ("tentative",),
        ("A",),
        ("A", "B"),
        ("B",),
    ]

    exported = FreeBusy.from_ical(
        free_busy.to_ical(consolidate=True, start=utc(9, 30), end=utc(12))
    )
    assert [period.FBTYPE for period in exported.periods] == [
        FBTYPE.BUSY_TENTATIVE,
        FBTYPE.BUSY,
        FBTYPE.BUSY,
        FBTYPE.BUSY,
    ]
    assert exported.periods[2].params["X-SOURCES"] == "A,B"


def test_consolidation_is_independent_of_input_order():
    plus_one = timezone(timedelta(hours=1))
    periods = [
        (utc(9), utc(11), FBTYPE.BUSY_TENTATIVE, "tentative"),
        (utc(10), utc(11, 30), FBTYPE.BUSY, "A"),
        (
            utc(11).astimezone(plus_one),
            utc(12, 30).astimezone(plus_one),
            FBTYPE.BUSY,
            "B",
        ),
    ]

    def result(items):
        free_busy = FreeBusy()
        for start, end, fbtype, source in items:
            add_period(free_busy, start, end, fbtype, source)
        return [
            (slot.start, slot.end, slot.fbtype, slot.source_ids)
            for slot in free_busy.consolidated_periods(utc(9, 30), utc(12))
        ]

    assert result(periods) == result(list(reversed(periods)))


def test_overlapping_periods_from_one_source_do_not_split_or_duplicate_it():
    free_busy = FreeBusy()
    add_period(free_busy, utc(10), utc(11), FBTYPE.BUSY, "S")
    add_period(free_busy, utc(10, 30), utc(11, 30), FBTYPE.BUSY, "S")

    slots = free_busy.consolidated_periods(utc(9), utc(12))

    assert len(slots) == 1
    assert (slots[0].start, slots[0].end) == (utc(10), utc(11, 30))
    assert slots[0].source_ids == ("S",)


def test_adjacent_slots_merge_only_when_level_and_sources_match():
    free_busy = FreeBusy()
    add_period(free_busy, utc(9), utc(10), FBTYPE.BUSY, "S")
    add_period(free_busy, utc(10), utc(11), FBTYPE.BUSY, "S")
    add_period(free_busy, utc(11), utc(12), FBTYPE.BUSY_TENTATIVE, "S")

    slots = free_busy.consolidated_periods(utc(8), utc(13))

    assert [(slot.start, slot.end, slot.fbtype) for slot in slots] == [
        (utc(9), utc(11), FBTYPE.BUSY),
        (utc(11), utc(12), FBTYPE.BUSY_TENTATIVE),
    ]


def test_consolidation_does_not_fill_gaps_or_include_the_exclusive_end():
    free_busy = FreeBusy()
    add_period(free_busy, utc(9), utc(10), FBTYPE.BUSY, "S")
    add_period(free_busy, utc(11), utc(12), FBTYPE.BUSY, "S")

    slots = free_busy.consolidated_periods(utc(8), utc(12))

    assert [(slot.start, slot.end) for slot in slots] == [
        (utc(9), utc(10)),
        (utc(11), utc(12)),
    ]


def test_period_clip_uses_half_open_bounds_and_preserves_parameters():
    period = vPeriod(
        (utc(9), utc(11)),
        {"FBTYPE": "BUSY", "X-SOURCE": "A"},
    )

    clipped = period.clip(utc(10), utc(12))
    assert clipped is not None
    assert (clipped.start, clipped.end) == (utc(10), utc(11))
    assert clipped.params["FBTYPE"] == "BUSY"
    assert clipped.params["X-SOURCE"] == "A"
    assert period.clip(utc(11), utc(12)) is None
    assert (period.start, period.end) == (utc(9), utc(11))
