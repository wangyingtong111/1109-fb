import queue
import re
import threading
import time
from typing import Any, Dict, List, Optional, Sequence

import pytest

from pygdbmi import (
    MIEventCapacityError,
    MIRequestCapacityError,
    MIDispatcher,
    MIRouter,
)
from pygdbmi.mi_router import MIRouter as MiRouterAlias
from pygdbmi.multiplexer import MIEvent, MIRequest


def record(
    message: Optional[str],
    record_type: str = "notify",
    token: Optional[int] = None,
    payload: Any = None,
    stream: str = "stdout",
) -> Dict[str, Any]:
    return {
        "type": record_type,
        "message": message,
        "payload": payload,
        "token": token,
        "stream": stream,
    }


def running_record(thread_id: str = "all") -> Dict[str, Any]:
    return record("running", payload={"thread-id": thread_id})


def stopped_record(
    thread_id: str = "1", reason: str = "breakpoint-hit"
) -> Dict[str, Any]:
    return record(
        "stopped",
        payload={
            "reason": reason,
            "thread-id": thread_id,
            "stopped-threads": "all",
            "frame": {"addr": "0x1000", "func": "worker"},
        },
    )


def register_result(token: int, value: str = "0x1234") -> Dict[str, Any]:
    return record(
        "done",
        record_type="result",
        token=token,
        payload={"register-values": [{"number": "0", "value": value}]},
    )


def label(event: MIEvent) -> str:
    return str(event.message or event.kind)


def test_router_aliases_and_event_dict_compatibility() -> None:
    assert MiRouterAlias is MIRouter
    event = MIEvent(register_result(7), sequence=3, round_id=2)
    assert event["token"] == 7
    assert event["message"] == "done"
    assert dict(event) == register_result(7)
    assert event.sequence == 3
    assert event.round_id == 2


@pytest.mark.parametrize("order", ["result-first", "notification-first"])
def test_both_result_and_notification_orders_are_routed_in_observed_order(
    order: str,
) -> None:
    router = MIRouter()
    continue_request = router.submit("-exec-continue", token=1)
    register_request = router.submit(
        "-data-list-register-values x 0", token=2
    )

    router.route_record(
        record("running", record_type="result", token=1, payload=None)
    )
    router.route_record(running_record())

    register_event_record = register_result(2, value="0xdeadbeef")
    stopped = stopped_record(thread_id="2")
    console = record(
        None,
        record_type="console",
        payload="Thread 2 hit worker breakpoint\n",
    )

    if order == "result-first":
        batch = [register_event_record, console, stopped]
        expected_events = ["console", "stopped"]
        expected_journal = ["running", "running", "done", "console", "stopped"]
    else:
        batch = [stopped, console, register_event_record]
        expected_events = ["stopped", "console"]
        expected_journal = ["running", "running", "stopped", "console", "done"]

    routed = router.route_batch(batch)
    assert len(routed) == 3

    assert continue_request.wait(timeout=0) is not None
    assert continue_request.response is not None
    assert continue_request.response.token == 1

    register_response = register_request.wait(timeout=0)
    assert register_response is not None
    assert register_response.token == 2
    assert (
        register_response.payload["register-values"][0]["value"]
        == "0xdeadbeef"
    )
    assert register_request.status == "completed"

    events = router.drain_events()
    assert [label(event) for event in events] == ["running", *expected_events]

    assert [label(event) for event in router.journal] == expected_journal
    register_journal_event = next(
        event
        for event in router.journal
        if event.token == 2 and event.kind == "result"
    )
    assert register_response.sequence == register_journal_event.sequence
    stopped_event = next(
        event for event in events if event.message == "stopped"
    )
    assert (
        stopped_event.round_id
        == router.get_round(stopped_event.round_id).round_id
    )


def test_repeated_target_cycles_cover_both_orders_without_cross_routing() -> None:
    router = MIRouter(max_pending_requests=64, max_pending_events=4096)

    for iteration in range(16):
        result_first = iteration % 2 == 0
        thread_id = str(1 + iteration % 2)
        continue_request = router.submit("-exec-continue")
        register_request = router.submit("-data-list-register-values x 0")

        router.route_record(
            record(
                "running",
                record_type="result",
                token=continue_request.token,
            )
        )
        router.route_record(running_record(thread_id="all"))

        stopped = stopped_record(thread_id=thread_id)
        console = record(
            None, record_type="console", payload=f"cycle {iteration}\n"
        )
        value = f"0x{0x1000 + iteration:016x}"
        register = register_result(register_request.token, value=value)

        if result_first:
            router.route_batch([register, console, stopped])
        else:
            router.route_batch([stopped, console, register])

        response = register_request.wait(timeout=1)
        assert response is not None
        assert (
            response["payload"]["register-values"][0]["value"] == value
        )
        continue_response = continue_request.wait(timeout=1)
        assert continue_response is not None
        assert continue_response.message == "running"

        events = router.drain_events()
        messages = [label(event) for event in events]
        assert messages[0] == "running"
        assert "stopped" in messages
        assert any(event.kind == "console" for event in events)

        stopped_event = next(
            event for event in events if event.message == "stopped"
        )
        running_event = next(
            event for event in events if event.message == "running"
        )
        assert stopped_event.round_id == running_event.round_id
        assert stopped_event.payload["thread-id"] == thread_id

    assert router.pending_request_count == 0
    assert router.pending_event_count == 0
    assert len(router.rounds) == 16


def test_late_terminal_record_is_marked_and_never_routed_to_next_request() -> None:
    router = MIRouter()
    slow_request = router.submit("-slow-query", token=101)
    assert (
        slow_request.wait(timeout=0.001, raise_on_timeout=False) is None
    )
    assert slow_request.status == "timed_out"
    assert router.pending_request_count == 1

    next_request = router.submit("-next-query", token=102)
    next_event = router.route_record(
        register_result(102, value="0xnext")
    )
    assert next_request.wait(timeout=0) is next_event
    assert next_request.response.token == 102
    assert next_request.response.late is False

    late_event = router.route_record(register_result(101, value="0xlate"))
    assert late_event.late is True
    assert slow_request.response is late_event
    assert slow_request.status == "late"
    assert slow_request.late is True

    late_queue = router.drain_late_responses()
    assert [event.token for event in late_queue] == [101]
    assert (
        router.get_late_response(
            timeout=0.01, raise_on_timeout=False
        )
        is None
    )

    assert (
        next_request.response["payload"]["register-values"][0]["value"]
        == "0xnext"
    )
    assert (
        slow_request.response["payload"]["register-values"][0]["value"]
        == "0xlate"
    )
    assert router.journal[-1].token == 101
    assert router.journal[-2].token == 102
    assert router.pending_request_count == 0


def test_worker_exit_and_stop_keep_observed_order() -> None:
    router = MIRouter()
    records = [
        running_record("all"),
        record(
            "thread-exited",
            payload={"id": "2", "group-id": "i1", "exit-code": "0"},
        ),
        record(None, record_type="console", payload="[Worker 2 exited]\n"),
        stopped_record(thread_id="1"),
    ]
    router.route_batch(records)

    events = router.drain_events()
    assert [label(event) for event in events] == [
        "running",
        "thread-exited",
        "console",
        "stopped",
    ]
    assert events[1].message == "thread-exited"
    assert events[1].payload["id"] == "2"
    assert [event.sequence for event in events] == [1, 2, 3, 4]
    assert events[0].round_id == events[1].round_id == events[3].round_id


@pytest.mark.parametrize("order", ["result-first", "notification-first"])
def test_running_result_and_notification_share_the_observed_round(
    order: str,
) -> None:
    router = MIRouter()
    rounds = []

    for iteration in range(2):
        continue_request = router.submit("-exec-continue")
        result_record = record(
            "running",
            record_type="result",
            token=continue_request.token,
        )
        notification = running_record("all")

        if order == "result-first":
            router.route_record(result_record)
            running_event = router.route_record(notification)
        else:
            running_event = router.route_record(notification)
            router.route_record(result_record)

        result_event = continue_request.wait(timeout=0)
        assert result_event is not None
        assert running_event.round_id == result_event.round_id
        round_info = router.get_round(running_event.round_id)
        assert round_info is not None
        assert continue_request.token in round_info.command_tokens
        assert running_event in round_info.running_events

        stopped = router.route_record(stopped_record(thread_id="1"))
        assert stopped.round_id == running_event.round_id
        assert round_info.stopped_event is stopped
        assert round_info.closed is True
        rounds.append(round_info.round_id)

    # Both running notifications were consumed only after the second
    # stop/resume cycle, and still identify their original rounds.
    events = router.drain_events()
    running_events = [
        event for event in events if event.message == "running"
    ]
    assert [event.round_id for event in running_events] == rounds


def test_late_consumed_running_notification_keeps_round_identity() -> None:
    router = MIRouter()

    router.route_record(
        stopped_record(thread_id="1", reason="breakpoint-hit")
    )

    router.submit("-exec-continue", token=1)
    router.route_record(record("running", record_type="result", token=1))
    running_first = router.route_record(running_record("all"))
    stopped_first = router.route_record(stopped_record(thread_id="1"))

    router.submit("-exec-continue", token=2)
    router.route_record(record("running", record_type="result", token=2))
    running_second = router.route_record(running_record("all"))
    stopped_second = router.route_record(stopped_record(thread_id="2"))

    # Consume only after both quick stop/resume cycles were routed.
    events = router.drain_events()
    running_events = [
        event for event in events if event.message == "running"
    ]
    assert [event.round_id for event in running_events] == [2, 3]
    assert running_second.round_id == 3
    assert stopped_second.round_id == 3

    second_round = router.get_round(3)
    assert second_round is not None
    assert second_round.running_events[-1] is running_second
    assert second_round.stopped_event is stopped_second
    assert second_round.closed is True

    first_round = router.get_round(2)
    assert first_round is not None
    assert first_round.stopped_event is stopped_first
    assert running_first.round_id == 2


def test_request_and_event_capacities_are_explicit_and_answers_remain_available() -> None:
    router = MIRouter(max_pending_requests=2, max_pending_events=2)

    first = router.submit("-first", token=1)
    second = router.submit("-second", token=2)
    with pytest.raises(MIRequestCapacityError) as exc_info:
        router.submit("-overflow", token=3)
    assert exc_info.value.limit == 2
    assert exc_info.value.pending == 2
    assert "capacity exceeded" in str(exc_info.value)

    first_event = router.route_record(register_result(1, "0xfirst"))
    assert first.wait(timeout=0) is first_event
    assert router.pending_request_count == 1

    assert first.response is not None
    assert (
        first.response["payload"]["register-values"][0]["value"]
        == "0xfirst"
    )

    router.route_record(record("thread-created", payload={"id": "3"}))
    router.route_record(record("thread-created", payload={"id": "4"}))
    with pytest.raises(MIEventCapacityError) as event_exc:
        router.route_record(
            record("thread-created", payload={"id": "5"}),
            block_events=False,
        )
    assert event_exc.value.limit == 2
    assert event_exc.value.pending == 2

    second_event = router.route_record(register_result(2, "0xsecond"))
    assert second.wait(timeout=0) is second_event
    assert (
        second.response["payload"]["register-values"][0]["value"]
        == "0xsecond"
    )

    events = router.drain_events()
    assert [event.payload["id"] for event in events] == ["3", "4"]
    assert router.pending_request_count == 0

    third = router.submit("-third", token=3)
    assert third.token == 3
    router.route_record(register_result(3, "0xthird"))
    assert third.wait(timeout=0).token == 3


def test_blocking_event_publish_applies_backpressure_without_dropping() -> None:
    router = MIRouter(max_pending_events=1)
    router.route_record(record("thread-created", payload={"id": "1"}))

    def publish_second() -> None:
        time.sleep(0.02)
        router.route_record(
            record("thread-created", payload={"id": "2"}),
            block_events=True,
            event_timeout=1.0,
        )

    publisher = threading.Thread(target=publish_second)
    publisher.start()
    first = router.get_event(timeout=1.0)
    assert first is not None and first.payload["id"] == "1"
    second = router.get_event(timeout=1.0)
    assert second is not None and second.payload["id"] == "2"
    publisher.join(timeout=2.0)
    assert not publisher.is_alive()


class ScriptedMIChannel:
    """Deterministic transport used to exercise the background dispatcher."""

    REGISTER_NAMES = [
        "rax",
        "rbx",
        "rcx",
        "rdx",
        "rsi",
        "rdi",
        "rbp",
        "rsp",
        "r8",
        "r9",
        "r10",
        "r11",
        "r12",
        "r13",
        "r14",
        "r15",
        "rip",
    ]

    def __init__(self) -> None:
        self.written: List[str] = []
        self._batches: "queue.Queue[List[Dict[str, Any]]]" = queue.Queue()
        self.current_thread = "1"

    def write_line(self, line: str) -> None:
        self.written.append(line)
        match = re.match(r"^(\d+)(.*)$", line)
        assert match is not None
        token = int(match.group(1))
        command = match.group(2)

        if command == "-data-list-register-names":
            self._batches.put(
                [
                    record(
                        "done",
                        record_type="result",
                        token=token,
                        payload={"register-names": self.REGISTER_NAMES},
                    )
                ]
            )
        elif command.startswith("-thread-select"):
            self.current_thread = command.split()[-1]
            self._batches.put(
                [
                    record(
                        "done",
                        record_type="result",
                        token=token,
                        payload={"new-thread-id": self.current_thread},
                    )
                ]
            )
        elif command.startswith("-data-list-register-values"):
            indices = [int(part) for part in command.split()[2:]]
            values = [
                {
                    "number": str(index),
                    "value": (
                        f"0x{int(self.current_thread) * 0x1000 + index:x}"
                    ),
                }
                for index in indices
            ]
            self._batches.put(
                [
                    record(
                        "done",
                        record_type="result",
                        token=token,
                        payload={"register-values": values},
                    )
                ]
            )
        else:
            self._batches.put([register_result(token, "0xok")])

    def read_records(self, timeout: float) -> List[Dict[str, Any]]:
        try:
            return self._batches.get(timeout=min(timeout, 0.05))
        except queue.Empty:
            return []

    def enqueue_events(self, events: Sequence[Dict[str, Any]]) -> None:
        self._batches.put(list(events))


def test_dispatcher_pins_register_thread_and_runs_background_events() -> None:
    channel = ScriptedMIChannel()
    dispatcher = MIDispatcher(
        reader=channel.read_records,
        writer=channel.write_line,
        poll_interval=0.005,
        max_pending_events=16,
    )
    try:
        channel.enqueue_events(
            [running_record("all"), stopped_record(thread_id="2")]
        )
        deadline = time.monotonic() + 2.0
        while (
            dispatcher.pending_event_count < 2
            and time.monotonic() < deadline
        ):
            time.sleep(0.01)
        events = dispatcher.drain_events()
        assert [event.message for event in events] == ["running", "stopped"]
        assert events[1].payload["thread-id"] == "2"

        values_thread_one = dispatcher.read_register_values(
            thread_id="1",
            registers=["rax", "rbx", "rsp", "rip"],
            timeout=2.0,
        )
        assert values_thread_one == {
            "rax": "0x1000",
            "rbx": "0x1001",
            "rsp": "0x1007",
            "rip": "0x1010",
        }

        values_thread_two = dispatcher.read_register_values(
            thread_id="2",
            registers=["rax", "rbx", "rsp", "rip"],
            timeout=2.0,
        )
        assert values_thread_two == {
            "rax": "0x2000",
            "rbx": "0x2001",
            "rsp": "0x2007",
            "rip": "0x2010",
        }

        select_lines = [
            line for line in channel.written if "thread-select" in line
        ]
        assert select_lines == [
            "2-thread-select 1",
            "4-thread-select 2",
        ]
        query_lines = [
            line
            for line in channel.written
            if "data-list-register-values" in line
        ]
        assert query_lines == [
            "3-data-list-register-values x 0 1 7 16",
            "5-data-list-register-values x 0 1 7 16",
        ]
    finally:
        dispatcher.close(timeout=2.0)


def test_dispatcher_context_manager_closes_reader() -> None:
    channel = ScriptedMIChannel()
    with MIDispatcher(
        reader=channel.read_records,
        writer=channel.write_line,
        poll_interval=0.005,
    ) as dispatcher:
        response = dispatcher.execute("-list-features", timeout=2.0)
        assert response is not None
        assert response.token == 1
        assert dispatcher.is_running
    assert not dispatcher.is_running


def test_request_handle_aliases_expose_the_single_request_style() -> None:
    router = MIRouter()
    request: MIRequest = router.submit("-list-features", token=11)
    router.route_record(register_result(11, "0xok"))
    assert request.get(timeout=0).token == 11
    assert request.result(timeout=0).token == 11

    request = router.submit("-list-features", token=12)
    router.route_record(register_result(12, "0xok"))
    response = request.get(timeout=0)
    assert response is not None
    assert response.token == 12
