import uuid
from datetime import datetime, timedelta, timezone
from unittest import mock

import pytest

import sentry_sdk
import sentry_sdk.sessions as sessions_module
from sentry_sdk.session import Session
from sentry_sdk.sessions import SessionFlusher, track_session


def sorted_aggregates(item):
    aggregates = item["aggregates"]
    aggregates.sort(key=lambda item: (item["started"], item.get("did", "")))
    return aggregates


def make_session(
    sid,
    *,
    errors=0,
    started=None,
    session_mode="application",
):
    return Session(
        sid=uuid.uuid5(uuid.NAMESPACE_DNS, sid),
        release="fun-release",
        status="exited",
        errors=errors,
        started=started,
        session_mode=session_mode,
    )


def expected_sid(sid):
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, sid))


def session_sids(envelope):
    return [item.payload.json["sid"] for item in envelope.items]


def test_basic(sentry_init, capture_envelopes):
    sentry_init(release="fun-release", environment="not-fun-env")
    envelopes = capture_envelopes()

    sentry_sdk.get_isolation_scope().start_session()

    try:
        scope = sentry_sdk.get_current_scope()
        scope.set_user({"id": "42"})
        raise Exception("all is wrong")
    except Exception:
        sentry_sdk.capture_exception()

    sentry_sdk.get_isolation_scope().end_session()
    sentry_sdk.flush()

    assert len(envelopes) == 2
    assert envelopes[0].get_event() is not None

    sess = envelopes[1]
    assert len(sess.items) == 1
    sess_event = sess.items[0].payload.json

    assert sess_event["attrs"] == {
        "release": "fun-release",
        "environment": "not-fun-env",
    }
    assert sess_event["did"] == "42"
    assert sess_event["init"]
    assert sess_event["status"] == "exited"
    assert sess_event["errors"] == 1


def test_aggregates(sentry_init, capture_envelopes):
    sentry_init(
        release="fun-release",
        environment="not-fun-env",
    )
    envelopes = capture_envelopes()

    with sentry_sdk.isolation_scope() as scope:
        with track_session(scope, session_mode="request"):
            try:
                scope.set_user({"id": "42"})
                raise Exception("all is wrong")
            except Exception:
                sentry_sdk.capture_exception()

    with sentry_sdk.isolation_scope() as scope:
        with track_session(scope, session_mode="request"):
            pass

    sentry_sdk.get_isolation_scope().start_session(session_mode="request")
    sentry_sdk.get_isolation_scope().end_session()
    sentry_sdk.flush()

    assert len(envelopes) == 2
    assert envelopes[0].get_event() is not None

    sess = envelopes[1]
    assert len(sess.items) == 1
    sess_event = sess.items[0].payload.json
    assert sess_event["attrs"] == {
        "release": "fun-release",
        "environment": "not-fun-env",
    }

    aggregates = sorted_aggregates(sess_event)
    assert len(aggregates) == 1
    assert aggregates[0]["exited"] == 2
    assert aggregates[0]["errored"] == 1


def test_aggregates_explicitly_disabled_session_tracking_request_mode(
    sentry_init, capture_envelopes
):
    sentry_init(
        release="fun-release", environment="not-fun-env", auto_session_tracking=False
    )
    envelopes = capture_envelopes()

    with sentry_sdk.isolation_scope() as scope:
        with track_session(scope, session_mode="request"):
            try:
                raise Exception("all is wrong")
            except Exception:
                sentry_sdk.capture_exception()

    with sentry_sdk.isolation_scope() as scope:
        with track_session(scope, session_mode="request"):
            pass

    sentry_sdk.get_isolation_scope().start_session(session_mode="request")
    sentry_sdk.get_isolation_scope().end_session()
    sentry_sdk.flush()

    sess = envelopes[1]
    assert len(sess.items) == 1
    sess_event = sess.items[0].payload.json

    aggregates = sorted_aggregates(sess_event)
    assert len(aggregates) == 1
    assert aggregates[0]["exited"] == 1
    assert "errored" not in aggregates[0]


def test_no_thread_on_shutdown_no_errors(sentry_init):
    sentry_init(
        release="fun-release",
        environment="not-fun-env",
    )

    # make it seem like the interpreter is shutting down
    with mock.patch(
        "threading.Thread.start",
        side_effect=RuntimeError("can't create new thread at interpreter shutdown"),
    ):
        with sentry_sdk.isolation_scope() as scope:
            with track_session(scope, session_mode="request"):
                try:
                    raise Exception("all is wrong")
                except Exception:
                    sentry_sdk.capture_exception()

        with sentry_sdk.isolation_scope() as scope:
            with track_session(scope, session_mode="request"):
                pass

        sentry_sdk.get_isolation_scope().start_session(session_mode="request")
        sentry_sdk.get_isolation_scope().end_session()
        sentry_sdk.flush()

    # If we reach this point without error, the test is successful.


def test_top_level_start_session_basic(sentry_init, capture_envelopes):
    """Test that top-level start_session starts a session on the isolation scope."""
    sentry_init(release="test-release", environment="test-env")
    envelopes = capture_envelopes()

    # Start a session using the top-level API
    sentry_sdk.start_session()

    # End the session
    sentry_sdk.end_session()
    sentry_sdk.flush()

    # Check that we got a session envelope
    assert len(envelopes) == 1
    sess = envelopes[0]
    assert len(sess.items) == 1
    sess_event = sess.items[0].payload.json

    assert sess_event["attrs"] == {
        "release": "test-release",
        "environment": "test-env",
    }
    assert sess_event["status"] == "exited"


def test_top_level_start_session_with_mode(sentry_init, capture_envelopes):
    """Test that top-level start_session accepts session_mode parameter."""
    sentry_init(release="test-release", environment="test-env")
    envelopes = capture_envelopes()

    # Start a session with request mode
    sentry_sdk.start_session(session_mode="request")
    sentry_sdk.end_session()
    sentry_sdk.flush()

    # Request mode sessions are aggregated
    assert len(envelopes) == 1
    sess = envelopes[0]
    assert len(sess.items) == 1
    sess_event = sess.items[0].payload.json

    assert sess_event["attrs"] == {
        "release": "test-release",
        "environment": "test-env",
    }
    # Request sessions show up as aggregates
    assert "aggregates" in sess_event


def test_flush_requeues_sessions_from_failed_envelope(monkeypatch):
    monkeypatch.setattr(sessions_module, "MAX_ENVELOPE_ITEMS", 2)

    attempted = []
    transmitted = []

    def capture(envelope):
        attempted.append(envelope)
        if len(attempted) == 2:
            raise RuntimeError("transport rejected envelope")
        transmitted.append(envelope)

    flusher = SessionFlusher(capture_func=capture, flush_interval=60)
    try:
        flusher.add_session(make_session("session-a"))
        flusher.add_session(make_session("session-b"))
        flusher.add_session(make_session("session-c"))

        with pytest.raises(RuntimeError, match="transport rejected envelope"):
            flusher.flush()

        assert len(attempted) == 2
        assert len(transmitted) == 1
        assert session_sids(transmitted[0]) == [
            expected_sid("session-a"),
            expected_sid("session-b"),
        ]
        assert [session["sid"] for session in flusher.pending_sessions] == [
            expected_sid("session-c")
        ]

        flusher.add_session(make_session("session-d"))
        flusher.flush()

        assert len(attempted) == 3
        assert len(transmitted) == 2
        assert session_sids(transmitted[1]) == [
            expected_sid("session-c"),
            expected_sid("session-d"),
        ]

        delivered_sids = [
            sid for envelope in transmitted for sid in session_sids(envelope)
        ]
        assert sorted(delivered_sids) == sorted(
            [
                expected_sid("session-a"),
                expected_sid("session-b"),
                expected_sid("session-c"),
                expected_sid("session-d"),
            ]
        )
        assert len(delivered_sids) == 4
    finally:
        flusher.kill()


def test_flush_merges_requeued_aggregates_in_their_time_windows(monkeypatch):
    monkeypatch.setattr(sessions_module, "MAX_ENVELOPE_ITEMS", 1)

    attempted = []
    transmitted = []

    def capture(envelope):
        attempted.append(envelope)
        if len(attempted) == 2:
            raise RuntimeError("transport rejected envelope")
        transmitted.append(envelope)

    first_window = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
    second_window = first_window + timedelta(minutes=1)

    flusher = SessionFlusher(capture_func=capture, flush_interval=60)
    try:
        flusher.add_session(make_session("application-session"))
        flusher.add_session(
            make_session(
                "request-with-error",
                errors=1,
                started=first_window,
                session_mode="request",
            )
        )
        flusher.add_session(
            make_session(
                "request-exited",
                started=first_window,
                session_mode="request",
            )
        )

        with pytest.raises(RuntimeError, match="transport rejected envelope"):
            flusher.flush()

        assert len(transmitted) == 1
        assert session_sids(transmitted[0]) == [expected_sid("application-session")]
        assert list(flusher.pending_aggregates.values()) == [
            {
                first_window: {
                    "started": "2026-01-01T12:00:00.000000Z",
                    "errored": 1,
                    "exited": 1,
                }
            }
        ]

        flusher.add_session(
            make_session(
                "new-request-exited",
                started=first_window,
                session_mode="request",
            )
        )
        flusher.add_session(
            make_session(
                "later-request-exited",
                started=second_window,
                session_mode="request",
            )
        )
        flusher.flush()

        assert len(transmitted) == 2
        aggregate_envelope = transmitted[1]
        assert len(aggregate_envelope.items) == 1
        aggregates = sorted_aggregates(aggregate_envelope.items[0].payload.json)
        assert len(aggregates) == 2
        assert aggregates[0]["errored"] == 1
        assert aggregates[0]["exited"] == 2
        assert aggregates[1]["exited"] == 1
    finally:
        flusher.kill()
