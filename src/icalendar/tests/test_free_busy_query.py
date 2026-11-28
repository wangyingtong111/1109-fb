"""Test free/busy queries over published availability.

The scenario follows two publications of room A, a third publication of
room B with the same organizer, and queries that must distinguish known
free, known busy, and unpublished time.
"""

from datetime import datetime, timedelta, timezone

import pytest

from icalendar import (
    Availability,
    Calendar,
    FreeBusy,
    FreeBusyQueryResult,
    FreeBusySlot,
    FreeBusyStatus,
    LazyCalendar,
    vCalAddress,
)
from icalendar.cal.free_busy_query import query_free_busy

UTC = timezone.utc

ORGANIZER = "mailto:organizer@example.com"
ROOM_A = "mailto:room-a@example.com"
ROOM_B = "mailto:room-b@example.com"


def _dt(hour: int, minute: int = 0) -> datetime:
    """A datetime on the test day in UTC."""
    return datetime(2026, 1, 1, hour, minute, tzinfo=UTC)


def _publication_a_1() -> FreeBusy:
    """The first publication of room A: 09:00-11:00 without busy time."""
    free_busy = FreeBusy.new(
        organizer=ORGANIZER,
        attendees=[ROOM_A],
        start=_dt(9),
        end=_dt(11),
    )
    return free_busy


def _publication_a_2() -> FreeBusy:
    """The second publication of room A: 10:00-12:00, busy 10:30-11:30."""
    free_busy = FreeBusy.new(
        organizer=ORGANIZER,
        attendees=[ROOM_A],
        start=_dt(10),
        end=_dt(12),
    )
    free_busy.add("FREEBUSY", (_dt(10, 30), _dt(11, 30)))
    return free_busy


def _publication_b() -> FreeBusy:
    """An all-day busy publication of room B with the same organizer."""
    start = datetime(2026, 1, 1, tzinfo=UTC)
    end = start + timedelta(days=1)
    free_busy = FreeBusy.new(
        organizer=ORGANIZER,
        attendees=[ROOM_B],
        start=start,
        end=end,
    )
    free_busy.add("FREEBUSY", (start, end))
    return free_busy


@pytest.fixture
def calendar() -> Calendar:
    """A calendar with both room A publications and room B's publication."""
    calendar = Calendar.new()
    calendar.add_component(_publication_a_1())
    calendar.add_component(_publication_a_2())
    calendar.add_component(_publication_b())
    return calendar


@pytest.fixture(params=[Calendar, LazyCalendar])
def calendar_class(request):
    """The query works on both the eager and the lazy calendar."""
    return request.param


def _periods(slots):
    """Render slots as start/end strings for readable assertions."""
    return [(slot.start.strftime("%H:%M"), slot.end.strftime("%H:%M")) for slot in slots]


def test_query_distinguishes_free_busy_and_unknown(calendar, calendar_class):
    """The window around the publications covers both unknown ends."""
    parsed = calendar_class.from_ical(calendar.to_ical())

    result = parsed.query_free_busy(ROOM_A, _dt(8, 30), _dt(12, 30))

    assert isinstance(result, FreeBusyQueryResult)
    assert _periods(result.unknown) == [
        ("08:30", "09:00"),
        ("12:00", "12:30"),
    ]
    assert _periods(result.free) == [
        ("09:00", "10:30"),
        ("11:30", "12:00"),
    ]
    assert _periods(result.busy) == [("10:30", "11:30")]


def test_slots_partition_the_queried_window(calendar):
    """All slots together are disjoint and cover the whole window."""
    result = calendar.query_free_busy(ROOM_A, _dt(8, 30), _dt(12, 30))

    assert len(result) == 5
    assert [slot.start for slot in result][0] == _dt(8, 30)
    assert [slot.end for slot in result][-1] == _dt(12, 30)
    for earlier, later in zip(list(result.slots), list(result.slots)[1:]):
        assert earlier.end == later.start
        assert isinstance(earlier, FreeBusySlot)


def test_busy_of_one_publication_covers_free_of_the_other(calendar):
    """10:30-11:30 stays busy even though the first publication is free."""
    result = calendar.query_free_busy(ROOM_A, _dt(9), _dt(12))

    busy = result.busy
    assert _periods(busy) == [("10:30", "11:30")]
    assert all(slot.is_busy for slot in busy)


def test_result_is_independent_of_publication_order(calendar):
    """Swapping the order of room A's publications gives the same result."""
    reordered = Calendar.new()
    reordered.add_component(_publication_b())
    reordered.add_component(_publication_a_2())
    reordered.add_component(_publication_a_1())

    expected = calendar.query_free_busy(ROOM_A, _dt(8, 30), _dt(12, 30))
    actual = reordered.query_free_busy(ROOM_A, _dt(8, 30), _dt(12, 30))

    assert actual.slots == expected.slots


def test_other_resource_with_same_organizer_is_not_included(calendar):
    """Room B's all-day busy time never counts towards room A."""
    result_a = calendar.query_free_busy(ROOM_A, _dt(8, 30), _dt(12, 30))
    result_b = calendar.query_free_busy(ROOM_B, _dt(8, 30), _dt(12, 30))

    assert _periods(result_a.busy) == [("10:30", "11:30")]
    assert result_a.free
    assert _periods(result_b.busy) == [("08:30", "12:30")]
    assert result_b.free == ()
    assert result_b.unknown == ()


def test_original_component_entry_still_returns_everything(calendar):
    """The component shortcut is not filtered by the new query."""
    assert len(calendar.freebusy) == 3
    attendees = {
        component.attendees[0].email for component in calendar.freebusy
    }
    assert attendees == {"room-a@example.com", "room-b@example.com"}


def test_windows_and_busy_periods_are_half_open(calendar):
    """Starts are inclusive and ends are exclusive."""
    at_busy_end = calendar.query_free_busy(ROOM_A, _dt(11, 30), _dt(12))
    assert [slot.status for slot in at_busy_end] == [FreeBusyStatus.FREE]

    at_window_start = calendar.query_free_busy(ROOM_A, _dt(9), _dt(9, 30))
    assert [slot.status for slot in at_window_start] == [FreeBusyStatus.FREE]

    at_window_end = calendar.query_free_busy(ROOM_A, _dt(12), _dt(12, 30))
    assert [slot.status for slot in at_window_end] == [FreeBusyStatus.UNKNOWN]


def test_unpublished_resource_is_fully_unknown(calendar):
    """A resource without any publication has only unknown time."""
    result = calendar.query_free_busy(
        "mailto:room-c@example.com", _dt(9), _dt(10)
    )

    assert len(result) == 1
    assert result.slots[0].status == FreeBusyStatus.UNKNOWN
    assert result.slots[0].is_unknown
    assert result.free == ()
    assert result.busy == ()


def test_resource_matches_case_insensitively_and_without_mailto(calendar):
    """Calendar address comparison follows vCalAddress equality."""
    result = calendar.query_free_busy("ROOM-A@example.com", _dt(9), _dt(10))

    assert result.slots[0].status == FreeBusyStatus.FREE


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (datetime(2026, 1, 1, 9), _dt(10)),
        (_dt(9), datetime(2026, 1, 1, 10)),
    ],
)
def test_naive_datetimes_are_rejected(calendar, start, end):
    """Both window ends must be timezone-aware datetimes."""
    with pytest.raises(ValueError, match="timezone-aware"):
        calendar.query_free_busy(ROOM_A, start, end)


def test_empty_window_is_rejected(calendar):
    """An empty or reversed window cannot be queried."""
    with pytest.raises(ValueError, match="start before it ends"):
        calendar.query_free_busy(ROOM_A, _dt(10), _dt(10))


def test_query_function_entry_point(calendar):
    """The module-level function gives the same answer as the method."""
    result = query_free_busy(calendar, ROOM_A, _dt(8, 30), _dt(12, 30))

    assert _periods(result.busy) == [("10:30", "11:30")]
    assert result.resource == ROOM_A
    assert result.start == _dt(8, 30)
    assert result.end == _dt(12, 30)


def test_vavailability_with_freebusy_property_is_used():
    """VAVAILABILITY publications contribute windows and busy periods."""
    availability = Availability.new(
        organizer=ROOM_A,
        start=_dt(9),
        end=_dt(11),
    )
    availability.add("FREEBUSY", (_dt(9, 30), _dt(10)))
    calendar = Calendar.new()
    calendar.add_component(availability)

    result = calendar.query_free_busy(ROOM_A, _dt(8), _dt(12))

    assert _periods(result.unknown) == [
        ("08:00", "09:00"),
        ("11:00", "12:00"),
    ]
    assert _periods(result.free) == [
        ("09:00", "09:30"),
        ("10:00", "11:00"),
    ]
    assert _periods(result.busy) == [("09:30", "10:00")]
    assert len(calendar.availabilities) == 1


def test_vavailability_with_nested_vfreebusy_is_used():
    """Busy periods nested in a VFREEBUSY subcomponent are recognized."""
    nested = FreeBusy.new(start=_dt(9), end=_dt(11))
    nested.add("FREEBUSY", (_dt(9, 30), _dt(10)))
    availability = Availability.new(
        organizer=ROOM_A,
        start=_dt(9),
        end=_dt(11),
        subcomponents=[nested],
    )
    calendar = Calendar.new()
    calendar.add_component(availability)

    result = calendar.query_free_busy(ROOM_A, _dt(9), _dt(11))

    assert _periods(result.busy) == [("09:30", "10:00")]
    assert _periods(result.free) == [
        ("09:00", "09:30"),
        ("10:00", "11:00"),
    ]


def test_publication_with_multiple_attendees_matches_each_resource():
    """One VFREEBUSY can publish the busy time of several resources."""
    free_busy = FreeBusy.new(
        organizer=ORGANIZER,
        attendees=[ROOM_A, ROOM_B],
        start=_dt(9),
        end=_dt(11),
    )
    free_busy.add("FREEBUSY", (_dt(10), _dt(10, 30)))
    calendar = Calendar.new()
    calendar.add_component(free_busy)

    for resource in (ROOM_A, vCalAddress(ROOM_B)):
        result = calendar.query_free_busy(resource, _dt(9), _dt(11))
        assert _periods(result.free) == [
            ("09:00", "10:00"),
            ("10:30", "11:00"),
        ]
        assert _periods(result.busy) == [("10:00", "10:30")]


def test_query_window_clips_publications(calendar):
    """Only the overlap with the queried window is returned."""
    result = calendar.query_free_busy(ROOM_A, _dt(10, 45), _dt(11, 15))

    assert _periods(result.busy) == [("10:45", "11:15")]
    assert result.free == ()
    assert result.unknown == ()
