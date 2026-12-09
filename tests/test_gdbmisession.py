import queue
import time
from typing import Any, Dict, List

import pytest

from pygdbmi.constants import GdbSessionCapacityError
from pygdbmi.gdbmiparser import parse_response
from pygdbmi.gdbmisession import GdbMiSession, RequestTimeout


def record(line: str) -> Dict[str, Any]:
    parsed = parse_response(line)
    parsed["stream"] = "stdout"
    return parsed


def wait_until(predicate: Any, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.005)
    raise AssertionError("condition was not met before timeout")


class FakeIoManager:
    def __init__(self) -> None:
        self.written: List[str] = []
        self._batches: "queue.Queue[List[Dict[str, Any]]]" = queue.Queue()

    def write(
        self,
        command: str,
        timeout_sec: float = 1.0,
        raise_error_on_timeout: bool = True,
        read_response: bool = True,
    ) -> List[Dict[str, Any]]:
        self.written.append(command)
        return []

    def get_gdb_response(
        self,
        timeout_sec: float,
        raise_error_on_timeout: bool,
    ) -> List[Dict[str, Any]]:
        try:
            return self._batches.get(timeout=min(max(timeout_sec, 0.001), 0.05))
        except queue.Empty:
            return []

    def enqueue(self, records: List[Dict[str, Any]]) -> None:
        self._batches.put(records)


@pytest.fixture
def session() -> GdbMiSession:
    io_manager = FakeIoManager()
    sess = GdbMiSession(io_manager, poll_interval_sec=0.005)
    yield sess
    sess.close()


def test_tokens_wire_format_and_dictionary_metadata(session: GdbMiSession) -> None:
    handle = session.send("-gdb-echo hello")
    assert handle.token == 1
    assert session.io_manager.written == ["1-gdb-echo hello"]

    session.io_manager.enqueue(
        [
            record('=thread-created,id="9",group-id="i1"'),
            record('1^done,value="42"'),
        ]
    )
    result = session.wait_response(handle, timeout=2.0)
    assert result["type"] == "result"
    assert result["token"] == 1
    assert result["payload"] == {"value": "42"}
    assert result["sequence"] == 1
    assert result["is_late"] is False

    events = session.events()
    assert [event["message"] for event in events] == ["thread-created"]
    assert events[0]["sequence"] == 0
    assert session.events() == []


def test_rejects_manual_tokens_and_batch_commands(session: GdbMiSession) -> None:
    with pytest.raises(ValueError):
        session.send("9-gdb-echo manual")
    with pytest.raises(ValueError):
        session.send(["-one", "-two"])  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "order",
    ["result-first", "notification-first"],
)
def test_two_orders_route_results_and_preserve_events(
    session: GdbMiSession, order: str
) -> None:
    first = session.send("-data-evaluate-expression a")
    second = session.send("-data-evaluate-expression b")
    result_a = record('1^done,value="a"')
    result_b = record('2^done,value="b"')
    event = record('=thread-created,id="9",group-id="i1"')

    if order == "result-first":
        batch = [result_a, result_b, event]
    else:
        batch = [event, result_a, result_b]
    session.io_manager.enqueue(batch)

    answer_a = session.wait_response(first, 2.0)
    answer_b = session.wait_response(second, 2.0)
    assert answer_a["payload"] == {"value": "a"}
    assert answer_b["payload"] == {"value": "b"}

    events = session.events()
    assert [item["message"] for item in events] == ["thread-created"]
    if order == "result-first":
        assert answer_b["sequence"] < events[0]["sequence"]
    else:
        assert events[0]["sequence"] < answer_a["sequence"]


def test_late_terminal_result_is_flagged_and_not_reused(
    session: GdbMiSession,
) -> None:
    slow = session.send("-slow-query")
    with pytest.raises(RequestTimeout):
        session.wait_response(slow, timeout=0.02)
    assert session.pending_tokens() == [1]

    fast = session.send("-list-features")
    session.io_manager.enqueue([record('2^done,token-kind="fast"')])
    fast_result = session.wait_response(fast, 2.0)
    assert fast_result["token"] == 2
    assert fast_result["is_late"] is False

    session.io_manager.enqueue([record('1^done,token-kind="slow"')])
    wait_until(lambda: session.poll_response(slow) is not None)
    late = session.poll_response(slow)
    assert late is not None
    assert late["token"] == 1
    assert late["is_late"] is True
    assert late["payload"] == {"token-kind": "slow"}
    assert session.pending_tokens() == []
    assert session.poll_response(fast)["token"] == 2


def test_observed_order_and_zero_based_round_metadata(session: GdbMiSession) -> None:
    handle = session.send("-exec-continue")
    session.io_manager.enqueue(
        [
            record("1^running"),
            record('*running,thread-id="all"'),
            record('=thread-exited,id="2",group-id="i1"'),
            record(
                '*stopped,reason="breakpoint-hit",thread-id="1",'
                'frame={func="worker"}'
            ),
        ]
    )
    result = session.wait_response(handle, 2.0)
    assert result["round_id"] == 0

    wait_until(lambda: session.pending_event_count == 3)
    events = session.events()
    assert [event["message"] for event in events] == [
        "running",
        "thread-exited",
        "stopped",
    ]
    assert [event["sequence"] for event in events] == [1, 2, 3]
    assert [event["round_id"] for event in events] == [0, 0, 0]


def test_wait_event_timeout_and_arrival(session: GdbMiSession) -> None:
    assert session.wait_event(timeout=0.02) is None
    session.io_manager.enqueue([record('=thread-created,id="1",group-id="i1"')])
    event = session.wait_event(timeout=2.0)
    assert event is not None
    assert event["message"] == "thread-created"
    assert event["payload"]["id"] == "1"


def test_request_capacity_is_explicit(session: GdbMiSession) -> None:
    session.router.max_pending_requests = 2
    first = session.send("-first")
    second = session.send("-second")
    with pytest.raises(GdbSessionCapacityError) as exc_info:
        session.send("-overflow")
    assert "capacity exceeded" in str(exc_info.value)
    assert first.token == 1
    assert second.token == 2

    session.io_manager.enqueue([record("1^done")])
    wait_until(lambda: session.poll_response(first) is not None)
    assert session.poll_response(first)["token"] == 1


def test_event_capacity_is_reported_and_draining_recovers() -> None:
    io_manager = FakeIoManager()
    sess = GdbMiSession(
        io_manager,
        poll_interval_sec=0.005,
        max_pending_requests=4,
        max_events=2,
    )
    try:
        io_manager.enqueue(
            [
                record('=thread-created,id="1",group-id="i1"'),
                record('=thread-created,id="2",group-id="i1"'),
                record('=thread-created,id="3",group-id="i1"'),
            ]
        )
        wait_until(lambda: sess.overflow_count == 1)
        assert sess.pending_event_count == 2

        with pytest.raises(GdbSessionCapacityError):
            sess.send("-too-many-events")

        events = sess.events()
        assert [event["payload"]["id"] for event in events] == ["1", "2"]

        recovered = sess.send("-after-drain")
        assert recovered.token == 1
    finally:
        sess.close()


def test_invalid_capacity_configuration() -> None:
    with pytest.raises(ValueError):
        GdbMiSession(FakeIoManager(), max_pending_requests=0, start_reader=False)
    with pytest.raises(ValueError):
        GdbMiSession(FakeIoManager(), max_events=0, start_reader=False)
