"""Merge iTIP-style attendee replies without replacing organizer metadata."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from icalendar import (
    Calendar,
    Event,
    vCalAddress,
)
from icalendar.attendee_reply import (
    AttendeeReplyMergeResult,
    apply_attendee_replies,
    calendar_address_key,
    merge_attendee_replies,
)

MEETING_UID = "meeting@example.test"
EXCEPTION_START = datetime(2026, 12, 8, 9, tzinfo=timezone.utc)
ORGANIZER_CN = (
    "Sam Chair, planning and operations, a deliberately long common name "
    "that needs content-line folding when serialized"
)


def attendee(email: str, **parameters: object) -> vCalAddress:
    """Create an attendee with the given parameters."""
    return vCalAddress.new(email, **parameters)


def reply_event(
    *attendees: vCalAddress,
    uid: str = MEETING_UID,
    recurrence_id: date | datetime | None = EXCEPTION_START,
) -> Event:
    """Create a reply event for an invitation instance."""
    return Event.new(uid=uid, recurrence_id=recurrence_id, attendees=attendees)


@pytest.fixture
def invitation() -> tuple[Calendar, Event, Event]:
    """A recurring meeting with a normal instance and an exception."""
    calendar = Calendar.new(method="REQUEST")
    normal = Event.new(
        uid=MEETING_UID,
        start=datetime(2026, 12, 1, 9, tzinfo=timezone.utc),
        attendees=[
            attendee("mailto:Sam@example.test", role="REQ-PARTICIPANT", rsvp=True),
            attendee("other@example.test", role="REQ-PARTICIPANT", rsvp=True),
        ],
    )
    exception = Event.new(
        uid=MEETING_UID,
        start=EXCEPTION_START,
        recurrence_id=EXCEPTION_START,
        organizer=attendee(
            "mailto:Sam@example.test",
            cn=ORGANIZER_CN,
            sent_by="assistant@example.test",
        ),
        attendees=[
            attendee("mailto:Sam@example.test", role="CHAIR", rsvp=True, cn="Sam"),
            attendee("other@example.test", role="REQ-PARTICIPANT", rsvp=True),
        ],
    )
    calendar.add_component(normal)
    calendar.add_component(exception)
    return calendar, normal, exception


def test_address_equivalence_rule_is_explicit_and_preserves_spelling(
    invitation: tuple[Calendar, Event, Event],
) -> None:
    """mailto is optional for matching, case is ignored and output is unchanged."""
    calendar, _normal, exception = invitation
    reply = reply_event(attendee("mailto:sam@example.test", partstat="ACCEPTED"))

    calendar.merge_attendee_replies(reply)

    chair = exception.attendees[0]
    assert str(chair) == "mailto:Sam@example.test"
    assert chair.ROLE == "CHAIR"
    assert chair.RSVP is True
    assert chair.CN == "Sam"
    assert chair.PARTSTAT == "ACCEPTED"
    assert str(exception.attendees[1]) == "mailto:other@example.test"
    assert "PARTSTAT" not in exception.attendees[1].params

    assert calendar_address_key("mailto:Sam@example.test") == "sam@example.test"
    assert calendar_address_key(" MAILTO:SAM@EXAMPLE.TEST ") == "sam@example.test"
    assert calendar_address_key("sam@example.test") == "sam@example.test"


def test_reply_updates_only_the_matching_uid_and_recurrence_instance(
    invitation: tuple[Calendar, Event, Event],
) -> None:
    """An exception reply must not update the normal instance."""
    calendar, normal, exception = invitation
    normal_attendees = [str(value) for value in normal.attendees]
    exception_attendees = [str(value) for value in exception.attendees]
    chair = exception.attendees[0]
    other = exception.attendees[1]
    organizer_before = str(exception["ORGANIZER"])
    organizer_params_before = dict(exception["ORGANIZER"].params)

    report = calendar.merge_attendee_replies(
        reply_event(attendee("sam@example.test", partstat="ACCEPTED"))
    )

    assert isinstance(report, AttendeeReplyMergeResult)
    assert report.ok
    assert len(report.applied) == 1
    assert report[0].uid == MEETING_UID
    assert report[0].recurrence_id == EXCEPTION_START
    assert report[0].attendee_index == 0
    assert report[0].source_index == 0
    assert report[0].source_attendee_index == 0

    assert [str(value) for value in normal.attendees] == normal_attendees
    assert all("PARTSTAT" not in value.params for value in normal.attendees)
    assert [str(value) for value in exception.attendees] == exception_attendees
    assert exception.attendees[0] is chair
    assert exception.attendees[1] is other
    assert chair.PARTSTAT == "ACCEPTED"
    assert "PARTSTAT" not in other.params
    assert str(exception["ORGANIZER"]) == organizer_before
    assert dict(exception["ORGANIZER"].params) == organizer_params_before


def test_batch_reports_unknown_ambiguous_and_wrong_instance_without_overwrite(
    invitation: tuple[Calendar, Event, Event],
) -> None:
    """Rejected entries are locatable and cannot change ambiguous attendees."""
    calendar, _normal, exception = invitation
    exception.attendees = [
        attendee("mailto:Sam@example.test", role="CHAIR", rsvp=True),
        attendee("mailto:alex@example.test", role="REQ-PARTICIPANT"),
        attendee("ALEX@example.test", role="REQ-PARTICIPANT"),
        attendee("other@example.test", role="REQ-PARTICIPANT"),
    ]
    replies = Calendar.new(method="REPLY")
    replies.add_component(
        reply_event(attendee("mailto:sam@example.test", partstat="ACCEPTED"))
    )
    replies.add_component(
        reply_event(attendee("nobody@example.test", partstat="DECLINED"))
    )
    replies.add_component(
        reply_event(attendee("alex@example.test", partstat="DECLINED"))
    )
    replies.add_component(
        reply_event(
            attendee("other@example.test", partstat="DECLINED"),
            recurrence_id=datetime(2026, 12, 15, 9, tzinfo=timezone.utc),
        )
    )

    preview = calendar.merge_attendee_replies(replies, confirm=False)

    assert preview.dry_run
    assert [result.status for result in preview] == [
        "would-apply",
        "unmatched-attendee",
        "ambiguous-attendee",
        "unmatched-instance",
    ]
    assert preview[0].ok
    assert not preview[1].ok
    assert preview[2].candidate_indices == (1, 2)
    assert preview[3].uid == MEETING_UID
    assert preview[3].recurrence_id == datetime(2026, 12, 15, 9, tzinfo=timezone.utc)
    assert len(preview.conflicts) == 1
    assert preview[0].location == {
        "source_index": 0,
        "source_attendee_index": 0,
        "uid": MEETING_UID,
        "recurrence_id": EXCEPTION_START.isoformat(),
        "address": "mailto:sam@example.test",
        "attendee_index": 0,
    }
    assert all("PARTSTAT" not in value.params for value in exception.attendees)

    applied = calendar.merge_attendee_replies(replies, confirm=True)

    assert applied.ok is False
    assert [result.status for result in applied] == [
        "applied",
        "unmatched-attendee",
        "ambiguous-attendee",
        "unmatched-instance",
    ]
    assert exception.attendees[0].PARTSTAT == "ACCEPTED"
    assert exception.attendees[0].ROLE == "CHAIR"
    assert all("PARTSTAT" not in value.params for value in exception.attendees[1:])


def test_conflicting_replies_do_not_overwrite_before_confirmation(
    invitation: tuple[Calendar, Event, Event],
) -> None:
    """Two different reply values for one attendee are a conflict."""
    calendar, _normal, exception = invitation
    replies = [
        reply_event(attendee("sam@example.test", partstat="ACCEPTED")),
        reply_event(attendee("SAM@example.test", partstat="DECLINED")),
    ]

    report = calendar.merge_attendee_replies(replies)

    assert {result.status for result in report} == {"conflicting-replies"}
    assert "PARTSTAT" not in exception.attendees[0].params

    atomic = calendar.merge_attendee_replies(
        [
            reply_event(attendee("sam@example.test", partstat="ACCEPTED")),
            reply_event(attendee("nobody@example.test", partstat="DECLINED")),
        ],
        atomic=True,
    )

    assert {result.status for result in atomic} == {"blocked", "unmatched-attendee"}
    assert "PARTSTAT" not in exception.attendees[0].params


def test_successful_round_trip_preserves_organizer_and_attendee_order(
    invitation: tuple[Calendar, Event, Event],
) -> None:
    """Folding and parsing retain the organizer value and attendee list order."""
    calendar, primary, exception = invitation
    reply = reply_event(attendee("mailto:sam@example.test", partstat="ACCEPTED"))

    calendar.merge_attendee_replies(reply)
    encoded = calendar.to_ical(sorted=False)

    assert b"\r\n " in encoded
    reparsed = Calendar.from_ical(encoded)
    assert [str(event["UID"]) for event in reparsed.events] == [
        MEETING_UID,
        MEETING_UID,
    ]
    assert reparsed.events[0].get("RECURRENCE-ID") is None
    assert reparsed.events[1].get("RECURRENCE-ID") is not None
    assert str(reparsed.events[0]["ATTENDEE"][0]) == "mailto:Sam@example.test"
    assert str(reparsed.events[1]["ATTENDEE"][0]) == "mailto:Sam@example.test"
    assert str(reparsed.events[1]["ATTENDEE"][1]) == "mailto:other@example.test"
    assert reparsed.events[1]["ATTENDEE"][0].ROLE == "CHAIR"
    assert reparsed.events[1]["ATTENDEE"][0].RSVP is True
    assert reparsed.events[1]["ATTENDEE"][0].PARTSTAT == "ACCEPTED"
    assert str(reparsed.events[1]["ORGANIZER"]) == str(exception["ORGANIZER"])
    assert reparsed.events[1]["ORGANIZER"].CN == ORGANIZER_CN
    assert reparsed.events[1]["ORGANIZER"].SENT_BY == "mailto:assistant@example.test"
    assert str(primary.get("ORGANIZER", "")) == ""


def test_repeated_delivery_is_idempotent(
    invitation: tuple[Calendar, Event, Event],
) -> None:
    """Re-delivering the same reply updates nothing and adds no attendee."""
    calendar, _normal, exception = invitation
    reply = reply_event(attendee("sam@example.test", partstat="ACCEPTED"))
    original_attendees = list(exception.attendees)

    first = calendar.merge_attendee_replies(reply)
    second = calendar.merge_attendee_replies(reply)

    assert first.changed
    assert second.ok
    assert not second.changed
    assert exception.attendees == original_attendees
    assert len(exception.attendees) == 2
    assert sum(value.PARTSTAT == "ACCEPTED" for value in exception.attendees) == 1


def test_existing_attendee_setter_still_replaces_the_whole_list() -> None:
    """The original whole-list entry remains available and unchanged."""
    event = Event.new(uid=MEETING_UID)
    first = attendee("first@example.test", role="CHAIR")
    second = attendee("second@example.test", partstat="ACCEPTED")

    event.attendees = [first]
    event.attendees = [second]

    assert event.attendees == [second]
    assert "ROLE" not in event.attendees[0].params


def test_top_level_entry_points(
    invitation: tuple[Calendar, Event, Event],
) -> None:
    """The helper is available as a function and a compatibility alias."""
    calendar, _normal, exception = invitation
    reply = reply_event(attendee("sam@example.test", partstat="ACCEPTED"))

    merge_attendee_replies(calendar, reply, dry_run=True)
    assert "PARTSTAT" not in exception.attendees[0].params

    apply_attendee_replies(calendar, reply)
    assert exception.attendees[0].PARTSTAT == "ACCEPTED"


def test_direct_attendee_input_uses_the_target_identity() -> None:
    """A list of attendees can be merged into a single target event."""
    chair = attendee("Sam@example.test", role="CHAIR", rsvp=True)
    event = Event.new(uid=MEETING_UID, attendees=[chair])
    reply = attendee("mailto:sam@example.test", partstat="ACCEPTED")

    report = event.merge_attendee_replies([reply])

    assert report.ok
    assert chair.ROLE == "CHAIR"
    assert chair.PARTSTAT == "ACCEPTED"
