from typing import Any, Dict, List

from pygdbmi.gdbmiparser import parse_response
from pygdbmi.mi_context import MiTraceRecorder


def _feed(
    recorder: MiTraceRecorder, commands: str, lines: List[str]
) -> List[Any]:
    recorder.observe_command(commands)
    events = []
    for line in lines:
        events.append(recorder.observe_response(parse_response(line)))
    return events


def _attach(recorder: MiTraceRecorder, pid: int) -> None:
    _feed(
        recorder,
        "-target-attach %d" % pid,
        [
            '=thread-group-added,id="i1"',
            '=thread-group-started,id="i1",pid="%d"' % pid,
            '=thread-created,id="1",group-id="i1"',
            '*running,thread-id="1"',
            '*stopped,frame={addr="0x1",func="spin",file="parent_child.c",'
            'fullname="/src/parent_child.c",line="42"},thread-id="1",'
            'stopped-threads="all"',
            "^done",
        ],
    )


def _detach(recorder: MiTraceRecorder) -> None:
    _feed(
        recorder,
        "-target-detach",
        [
            '=thread-exited,id="1",group-id="i1"',
            '=thread-group-exited,id="i1"',
            "^done",
        ],
    )


def test_attach_detach_reattach_reuses_thread_number_without_losing_context() -> None:
    recorder = MiTraceRecorder()
    _attach(recorder, 111)
    first_stop = recorder.events[-2]
    assert first_stop["stop_location"]["func"] == "spin"

    _detach(recorder)
    assert recorder.contexts[0].attached is False
    assert recorder.contexts[0].status == "detached"
    assert recorder.contexts[0].process_exited is False

    _attach(recorder, 222)
    assert [context.context_id for context in recorder.contexts] == [1, 2]
    assert [context.pid for context in recorder.contexts] == [111, 222]

    latest = recorder.get_thread_context("1")
    assert latest is not None
    assert latest.context_id == 2
    assert latest.pid == 222
    assert latest.attached is True

    old = recorder.get_thread_context("1", context_id=1)
    assert old is not None
    assert old.context_id == 1
    assert old.exited is True
    assert old.attached is False

    # A saved single record remains self-contained after another attach.
    replayed = first_stop.to_dict()
    resolved = recorder.resolve(replayed)
    assert resolved is not None
    assert resolved.context_id == 1
    assert resolved.pid == 111
    assert resolved.stop is not None
    assert resolved.stop.location == "/src/parent_child.c:42"


def test_failed_attach_does_not_allocate_endless_contexts() -> None:
    recorder = MiTraceRecorder()
    for pid in range(9000, 9050):
        _feed(
            recorder,
            "-target-attach %d" % pid,
            ['^error,msg="Can\'t attach to process %d"' % pid],
        )
    assert recorder.contexts == []
    assert recorder._next_context_id == 0
    assert recorder.last_attach_failure is not None
    assert recorder.last_attach_failure["target_pid"] == 9049
    failure_event = recorder.events[-1]
    assert failure_event.context_id is None
    assert failure_event.attached is False
    assert "attach-failed" in failure_event.notes

    _attach(recorder, 123)
    assert [context.context_id for context in recorder.contexts] == [1]
    thread = recorder.get_thread_context("1")
    assert thread is not None
    assert thread.context_id == 1
    assert thread.pid == 123
    assert thread.attached is True

    _feed(
        recorder,
        "-target-attach 9050",
        ['^error,msg="Can\'t attach to process 9050"'],
    )
    assert recorder.contexts[0].attached is True
    assert recorder.contexts[0].status != "failed"
    assert recorder.events[-1].context_id is None
    assert recorder.events[-1].attached is False


def test_parent_attach_then_child_attach_resolves_before_and_after_switch() -> None:
    recorder = MiTraceRecorder()
    _attach(recorder, 111)
    parent_stop = recorder.events[-2]

    _feed(
        recorder,
        "-add-inferior",
        ['=thread-group-added,id="i2"', '^done,inferior="i2"'],
    )
    _feed(
        recorder,
        '-interpreter-exec console "inferior 2"',
        ['~"[Switching to inferior 2]\\n"', "^done"],
    )
    _feed(
        recorder,
        "-target-attach 222",
        [
            '=thread-group-started,id="i2",pid="222"',
            '=thread-created,id="1",group-id="i2"',
            '*stopped,frame={addr="0x2",func="child_spin",file="parent_child.c",'
            'line="51"},thread-id="1",stopped-threads="all"',
            "^done",
        ],
    )

    child_stop = recorder.events[-2]
    assert parent_stop.context_id == 1
    assert parent_stop.inferior_id == "i1"
    assert parent_stop.pid == 111
    assert child_stop.context_id == 2
    assert child_stop.inferior_id == "i2"
    assert child_stop.pid == 222

    _feed(
        recorder,
        '-interpreter-exec console "inferior 1"',
        [
            '~"[Switching to inferior 1]\\n"',
            '=thread-selected,id="1",frame={addr="0x1",func="parent_spin",'
            'file="parent_child.c",line="42"}',
            "^done",
        ],
    )
    parent_thread = recorder.get_thread_context("1")
    assert parent_thread is not None
    assert parent_thread.context_id == 1
    assert parent_thread.attached is True

    saved_child = child_stop.to_dict()
    resolved = recorder.resolve(saved_child)
    assert resolved is not None
    assert resolved.context_id == 2
    assert resolved.pid == 222

    _feed(
        recorder,
        '-interpreter-exec console "detach inferior 2"',
        [
            '=thread-exited,id="1",group-id="i2"',
            '=thread-group-exited,id="i2"',
            "^done",
        ],
    )
    assert recorder.contexts[0].attached is True
    assert recorder.contexts[1].attached is False


def test_thread_exit_then_process_detach_keeps_the_same_owner() -> None:
    recorder = MiTraceRecorder()
    _feed(
        recorder,
        "-target-attach 333",
        [
            '=thread-group-added,id="i1"',
            '=thread-group-started,id="i1",pid="333"',
            '=thread-created,id="1",group-id="i1"',
            '=thread-created,id="2",group-id="i1"',
            '^done',
        ],
    )
    _feed(
        recorder,
        "-target-detach",
        [
            '=thread-exited,id="2",group-id="i1"',
            '=thread-group-exited,id="i1"',
            "^done",
        ],
    )
    thread_exit_event = next(
        event for event in recorder.events if event.message == "thread-exited"
    )
    group_exit_event = next(
        event for event in recorder.events if event.message == "thread-group-exited"
    )
    assert thread_exit_event.context_id == group_exit_event.context_id == 1
    assert thread_exit_event.pid == group_exit_event.pid == 333
    assert thread_exit_event.inferior_id == group_exit_event.inferior_id == "i1"
    thread = recorder.get_thread_context("2", context_id=1)
    assert thread is not None
    assert thread.exited is True
    assert thread.context_id == 1


def test_stale_group_exit_does_not_end_a_reattached_inferior() -> None:
    recorder = MiTraceRecorder()
    _attach(recorder, 111)
    _detach(recorder)
    _attach(recorder, 222)

    # The old detached target may finish later.  GDB normally emits no event
    # for it, but if a delayed group-exit with the reused i1 id is observed,
    # it belongs to epoch 1 and must not detach the active epoch 2.
    _feed(recorder, [], ['=thread-group-exited,id="i1"'])
    assert recorder.contexts[1].attached is True
    assert recorder.contexts[1].status == "stopped"
    stale_event = recorder.events[-1]
    assert stale_event.context_id == 1
    assert stale_event.status == "detached"
    assert "stale-detached-group-exit" in stale_event.notes


def test_latest_window_retention_releases_old_thread_and_process_history() -> None:
    recorder = MiTraceRecorder(max_windows=1)
    _attach(recorder, 111)
    _detach(recorder)
    _attach(recorder, 222)

    assert len(recorder.contexts) == 1
    assert recorder.contexts[0].context_id == 2
    assert recorder.get_context(1) is None
    assert recorder.get_thread_context("1", context_id=1) is None
    thread = recorder.get_thread_context("1")
    assert thread is not None
    assert thread.context_id == 2
    assert recorder.report().get_context(1) is None


def test_natural_process_exit_is_not_confused_with_detach() -> None:
    recorder = MiTraceRecorder()
    _feed(
        recorder,
        "-target-attach 555",
        [
            '=thread-group-added,id="i1"',
            '=thread-group-started,id="i1",pid="555"',
            '=thread-created,id="1",group-id="i1"',
            '^done',
        ],
    )
    _feed(
        recorder,
        "",
        [
            '*stopped,reason="exited-normally"',
            '=thread-exited,id="1",group-id="i1"',
            '=thread-group-exited,id="i1",exit-code="0"',
        ],
    )
    exited_event = next(
        event for event in recorder.events if event.message == "thread-group-exited"
    )
    assert recorder.contexts[0].process_exited is True
    assert recorder.contexts[0].status == "exited"
    assert exited_event.process_exited is True
    assert exited_event.is_exit is True
    assert exited_event.attached is False


def test_event_dict_aliases_are_available_without_changing_raw_mi() -> None:
    recorder = MiTraceRecorder()
    _attach(recorder, 777)
    stop = recorder.events[-2]
    raw_response: Dict[str, Any] = stop.response

    assert raw_response["message"] == "stopped"
    assert set(raw_response) == {"type", "message", "payload", "token"}
    assert stop["attachment_id"] == stop.context_id == 1
    assert stop["process_id"] == 777
    assert stop["still_attached"] is True
    assert stop["type"] == "notify"
    assert stop["record_id"] == stop.event_id
