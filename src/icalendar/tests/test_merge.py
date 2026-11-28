"""Tests for merging offline incremental calendar updates.

The scenario under test is a collaborative calendar whose master event and
exception instances share one UID. Updates arrive incrementally, possibly
offline and out of order, and must be folded into one readable calendar.
"""

from datetime import date, datetime, timezone as dt_timezone

import pytest

from icalendar import (
    Calendar,
    ConflictPolicy,
    Event,
    IncrementalMerger,
    MergeAction,
    MergeMode,
    STATUS,
    Timezone,
    Todo,
    component_key,
    import_calendars,
    make_component_key,
    merge_calendars,
)

UID = "series@example.com"
SEVENTH = datetime(2026, 11, 7, 10, tzinfo=dt_timezone.utc)


def _calendar(*components) -> Calendar:
    calendar = Calendar()
    calendar["VERSION"] = "2.0"
    for component in components:
        calendar.add_component(component)
    return calendar


def _event(
    sequence,
    recurrence_id=None,
    status=None,
    stamp="20261101T000000Z",
    summary="Daily",
    uid=UID,
):
    lines = [
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{stamp}",
        "DTSTART:20261101T100000Z",
        "SUMMARY:" + summary,
        f"SEQUENCE:{sequence}",
    ]
    if recurrence_id is None:
        lines.insert(3, "RRULE:FREQ=DAILY")
        lines.insert(3, "DTEND:20261101T110000Z")
    else:
        lines.insert(3, f"RECURRENCE-ID:{recurrence_id}")
        lines.insert(4, f"DTSTART:{recurrence_id}")
    if status is not None:
        lines.append(f"STATUS:{status}")
    lines.append("END:VEVENT")
    return Calendar.from_ical("\r\n".join(lines)).walk("VEVENT")[0]


def _master():
    return _event(2, summary="Daily master")


def _exception_v3():
    return _event(
        3,
        recurrence_id="20261107T100000Z",
        stamp="20261102T000000Z",
        summary="Moved",
    )


def _exception_v4_cancelled():
    return _event(
        4,
        recurrence_id="20261107T100000Z",
        stamp="20261103T000000Z",
        status="CANCELLED",
        summary="Moved",
    )


def _exception_v3_redelivered():
    return _event(
        3,
        recurrence_id="20261107T100000Z",
        stamp="20261104T000000Z",
        summary="Moved old",
    )


def _merge_scenario() -> IncrementalMerger:
    merger = IncrementalMerger()
    merger.add_calendar(_calendar(_master()))
    merger.add_component(_exception_v3())
    merger.add_component(_exception_v4_cancelled())
    merger.add_component(_exception_v3_redelivered())
    return merger


def test_master_and_exception_share_uid_but_are_distinct():
    merger = IncrementalMerger()
    merger.add_component(_master())
    merger.add_component(_exception_v3())

    assert len(merger.result) == 2
    master = merger.result.get(UID)
    exception = merger.result.get(UID, SEVENTH)
    assert master.get("RECURRENCE-ID") is None
    assert exception.get("RECURRENCE-ID").dt == SEVENTH


def test_higher_sequence_replaces_lower_sequence():
    merger = IncrementalMerger()
    merger.add_component(_event(1, stamp="20261101T000000Z", summary="old"))
    merger.add_component(_event(2, stamp="20261102T000000Z", summary="new"))

    winner = merger.result.get(UID)
    assert winner.sequence == 2
    assert str(winner.summary) == "new"
    assert merger.result.records[-1].action == MergeAction.REPLACED


def test_lower_sequence_is_ignored_as_superseded():
    merger = IncrementalMerger()
    merger.add_component(_event(2, summary="new"))
    merger.add_component(_event(1, summary="old redelivery"))

    winner = merger.result.get(UID)
    assert winner.sequence == 2
    assert str(winner.summary) == "new"
    assert merger.result.records[-1].action == MergeAction.SUPERSEDED


def test_exception_cancellation_survives_older_redelivery():
    result = _merge_scenario().result

    master = result.get(UID)
    exception = result.get(UID, SEVENTH)
    assert master.sequence == 2
    assert master.get("RECURRENCE-ID") is None
    assert exception.sequence == 4
    assert exception.status == STATUS.CANCELLED
    assert result.active() == (master,)
    assert result.cancelled() == (exception,)


def test_other_dates_and_master_remain_readable():
    calendar = _merge_scenario().to_calendar(_calendar())

    events = calendar.walk("VEVENT")
    assert len(events) == 2
    master = next(event for event in events if event.get("RECURRENCE-ID") is None)
    exception = next(event for event in events if event.get("RECURRENCE-ID"))
    assert "RRULE" in master
    assert exception.status == STATUS.CANCELLED


def test_cancelled_same_sequence_beats_active_component():
    merger = IncrementalMerger()
    merger.add_component(
        _event(5, stamp="20261101T000000Z", status="CONFIRMED", summary="on")
    )
    merger.add_component(
        _event(5, stamp="20261102T000000Z", status="CANCELLED", summary="off")
    )

    winner = merger.result.get(UID)
    assert winner.status == STATUS.CANCELLED


def test_recomputing_merge_gives_same_winner():
    first = _merge_scenario().result
    second = _merge_scenario().result

    assert [component.to_ical() for component in first] == [
        component.to_ical() for component in second
    ]


@pytest.mark.parametrize(
    "policy",
    [ConflictPolicy.CANONICAL, ConflictPolicy.LATEST_DTSTAMP],
)
def test_content_policies_are_order_independent(policy):
    first = _event(1, stamp="20261101T000000Z", summary="A")
    second = _event(1, stamp="20261102T000000Z", summary="B")

    one = IncrementalMerger(conflict_policy=policy)
    one.add_component(first)
    one.add_component(second)
    other = IncrementalMerger(conflict_policy=policy)
    other.add_component(second)
    other.add_component(first)

    assert list(one.result)[0].to_ical() == list(other.result)[0].to_ical()


def test_keep_existing_and_keep_incoming_follow_arrival_order():
    first = _event(1, stamp="20261101T000000Z", summary="A")
    second = _event(1, stamp="20261102T000000Z", summary="B")

    keep_existing = IncrementalMerger(
        conflict_policy=ConflictPolicy.KEEP_EXISTING
    )
    keep_existing.add_component(first)
    keep_existing.add_component(second)
    assert str(list(keep_existing.result)[0].summary) == "A"

    keep_incoming = IncrementalMerger(
        conflict_policy=ConflictPolicy.KEEP_INCOMING
    )
    keep_incoming.add_component(first)
    keep_incoming.add_component(second)
    assert str(list(keep_incoming.result)[0].summary) == "B"


def test_latest_dtstamp_falls_back_to_canonical():
    first = _event(1, stamp="20261101T000000Z", summary="A")
    second = _event(1, stamp="20261101T000000Z", summary="B")

    merger = IncrementalMerger(conflict_policy=ConflictPolicy.LATEST_DTSTAMP)
    merger.add_component(first)
    merger.add_component(second)

    assert merger.result.records[-1].reason == (
        "same sequence, canonical representation"
    )


def test_custom_conflict_resolver_is_used():
    first = _event(1, stamp="20261101T000000Z", summary="A")
    second = _event(1, stamp="20261102T000000Z", summary="B")

    def older_dtstamp(existing, incoming):
        if existing["DTSTAMP"].dt < incoming["DTSTAMP"].dt:
            return existing
        return incoming

    merger = IncrementalMerger(conflict_policy=older_dtstamp)
    merger.add_component(second)
    merger.add_component(first)

    assert str(list(merger.result)[0].summary) == "A"


def test_conflict_resolver_must_return_one_of_the_inputs():
    first = _event(1, summary="A")
    second = _event(1, summary="B")
    foreign = _event(1, uid="other@example.com", summary="X")

    merger = IncrementalMerger(conflict_policy=lambda a, b: foreign)
    merger.add_component(first)
    with pytest.raises(ValueError, match="conflict resolver"):
        merger.add_component(second)


def test_raw_import_keeps_every_component_unmerged():
    components = [
        _event(1, stamp="20261101T000000Z", summary="A"),
        _event(2, stamp="20261102T000000Z", summary="B"),
        _event(1, stamp="20261103T000000Z", summary="A again"),
    ]

    result = import_calendars([_calendar(*components)])

    assert result.mode == MergeMode.RAW
    assert len(result) == 3
    assert [str(component.summary) for component in result] == [
        "A",
        "B",
        "A again",
    ]
    assert all(record.action == MergeAction.KEPT for record in result.records)


def test_components_without_mergeable_identity_pass_through():
    tz_component = Timezone()
    tz_component["TZID"] = "Europe/Berlin"
    event = Event.new(
        start=datetime(2026, 11, 1, 10, tzinfo=dt_timezone.utc),
        uid=UID,
    )

    merger = IncrementalMerger()
    merger.add_component(tz_component)
    merger.add_component(event)

    names = [component.name for component in merger.result]
    assert names == ["VTIMEZONE", "VEVENT"]
    assert merger.result.records[0].action == MergeAction.KEPT


def test_date_valued_recurrence_id_key_matches_manual_key():
    event = Calendar.from_ical(
        "\r\n".join(
            [
                "BEGIN:VCALENDAR",
                "VERSION:2.0",
                "BEGIN:VEVENT",
                "UID:" + UID,
                "DTSTAMP:20261101T000000Z",
                "RECURRENCE-ID;VALUE=DATE:20261107",
                "DTSTART:20261107",
                "END:VEVENT",
                "END:VCALENDAR",
            ]
        )
    ).walk("VEVENT")[0]

    assert component_key(event) == make_component_key(UID, date(2026, 11, 7))


def test_exported_calendar_is_detached_from_merger_state():
    merger = _merge_scenario()
    calendar = merger.to_calendar(_calendar())
    calendar.subcomponents.clear()

    assert len(merger.result) == 2


def test_todos_use_the_same_revision_rules():
    def todo(sequence, status=None):
        component = Todo()
        component["UID"] = "task@example.com"
        component["DTSTAMP"] = "20261101T000000Z"
        component["SEQUENCE"] = sequence
        if status is not None:
            component["STATUS"] = status
        return component

    merger = IncrementalMerger()
    merger.add_component(todo(1))
    merger.add_component(todo(2, STATUS.CANCELLED))
    merger.add_component(todo(1))

    winner = merger.result.get("task@example.com")
    assert winner.sequence == 2
    assert winner.status == STATUS.CANCELLED


def test_merge_calendars_helper_returns_one_component_per_identity():
    result = merge_calendars(
        [
            _calendar(_master(), _exception_v3()),
            _calendar(_exception_v4_cancelled(), _exception_v3_redelivered()),
        ]
    )

    assert len(result) == 2
    assert result.get(UID, SEVENTH).status == STATUS.CANCELLED


def test_get_unknown_identity_raises_key_error():
    with pytest.raises(KeyError):
        IncrementalMerger().result.get("missing@example.com")
