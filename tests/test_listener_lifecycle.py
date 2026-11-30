"""Short-lived runtime listeners: public handles and event-boundary semantics."""

import pytest
from statemachine.exceptions import InvalidDefinition

from statemachine import ListenerHandles
from statemachine import State
from statemachine import StateChart
from statemachine import StateMachine


class ApprovalObserver:
    """Two instances of this class share both their class and method names."""

    def __init__(self, name, log):
        self.name = name
        self.log = log
        self.handle = None
        self.machine = None
        self.remove_on_before = None
        self.queue_after_remove = False
        self.add_on_before = None
        self.fail_phase = None
        self.before_count = 0

    def _record(self, phase, event, event_data):
        self.log.append(
            {
                "listener": self.name,
                "phase": phase,
                "event": str(event),
                "machine": event_data.machine,
                "sender": getattr(event, "_sm", None),
            }
        )

    def before_approve(self, event, event_data):
        self.before_count += 1
        self._record("before", event, event_data)
        if self.before_count != self.remove_on_before:
            return

        self.handle.remove()
        if self.queue_after_remove:
            self.machine.send("approve")
        if self.add_on_before is not None:
            self.machine.add_listener(self.add_on_before)
        if self.fail_phase == "before":
            raise RuntimeError(f"{self.name} failed")

    def on_approve(self, event, event_data):
        self._record("on", event, event_data)
        if self.fail_phase == "on":
            raise RuntimeError(f"{self.name} failed")

    def after_approve(self, event, event_data):
        self._record("after", event, event_data)


class ApprovalFlow(StateChart):
    requested = State(initial=True)
    accepted = State()

    approve = requested.to(accepted) | accepted.to(requested)


class ResidentObserver:
    def __init__(self):
        self.log = []

    def before_approve(self, event, event_data):
        self.log.append(("before", str(event), event_data.machine))

    def on_approve(self, event, event_data):
        self.log.append(("on", str(event), event_data.machine))

    def after_approve(self, event, event_data):
        self.log.append(("after", str(event), event_data.machine))


class ResidentFlow(StateChart):
    listeners = [ResidentObserver]

    requested = State(initial=True)
    accepted = State()

    approve = requested.to(accepted) | accepted.to(requested)


def _phases(log, listener):
    return [(entry["listener"], entry["phase"]) for entry in log if entry["listener"] == listener]


def _assert_events_belong_to(log, machine):
    assert log
    for entry in log:
        assert entry["machine"] is machine
        assert entry["sender"] is machine


def _listeners_without_engine_helper(sm):
    return [
        listener for listener in sm.active_listeners if type(listener).__name__ != "_AsyncListener"
    ]


async def test_removal_waits_for_the_current_event_and_the_queued_event_skips_it(sm_runner):
    sm = await sm_runner.start(ApprovalFlow)
    log = []
    a = ApprovalObserver("A", log)
    b = ApprovalObserver("B", log)
    a.machine = sm
    a.remove_on_before = 2
    a.queue_after_remove = True
    a.handle = sm.add_listener(a)
    b.handle = sm.add_listener(b)

    await sm_runner.send(sm, "approve")

    assert _phases(log, "A") == [("A", "before"), ("A", "on"), ("A", "after")]
    assert _phases(log, "B") == [("B", "before"), ("B", "on"), ("B", "after")]
    _assert_events_belong_to(log, sm)

    log.clear()
    await sm_runner.send(sm, "approve")

    # The second approval finishes with both listeners, including its after phase.
    # The approval queued from the before phase goes only to B.
    assert _phases(log, "A") == [("A", "before"), ("A", "on"), ("A", "after")]
    assert _phases(log, "B") == [
        ("B", "before"),
        ("B", "on"),
        ("B", "after"),
        ("B", "before"),
        ("B", "on"),
        ("B", "after"),
    ]
    assert _listeners_without_engine_helper(sm) == [b]
    assert a.handle.active is False
    _assert_events_belong_to(log, sm)


async def test_reregistering_the_same_object_keeps_the_new_handle(sm_runner):
    sm = await sm_runner.start(ApprovalFlow)
    log = []
    a = ApprovalObserver("A", log)
    old = sm.add_listener(a)
    old.remove()

    new = sm.add_listener(a)
    assert new is not old
    assert old.remove() is False
    old.unregister()

    await sm_runner.send(sm, "approve")

    assert _listeners_without_engine_helper(sm) == [a]
    assert _phases(log, "A") == [("A", "before"), ("A", "on"), ("A", "after")]
    assert new.active is True


async def test_same_listener_object_on_two_machines_is_removed_per_machine(sm_runner):
    sm1 = await sm_runner.start(ApprovalFlow)
    sm2 = await sm_runner.start(ApprovalFlow)
    log = []
    shared = ApprovalObserver("shared", log)
    handle1 = sm1.add_listener(shared)
    handle2 = sm2.add_listener(shared)

    await sm_runner.send(sm1, "approve")
    assert {entry["machine"] for entry in log} == {sm1}

    handle1.remove()
    handle1.remove()
    log.clear()
    await sm_runner.send(sm2, "approve")

    assert shared not in sm1.active_listeners
    assert shared in sm2.active_listeners
    assert _phases(log, "shared") == [
        ("shared", "before"),
        ("shared", "on"),
        ("shared", "after"),
    ]
    _assert_events_belong_to(log, sm2)
    assert handle2.active is True


async def test_class_level_and_other_instances_are_not_affected(sm_runner):
    sm1 = await sm_runner.start(ResidentFlow)
    sm2 = await sm_runner.start(ResidentFlow)
    log = []
    short_lived = ApprovalObserver("short", log)
    handle = sm1.add_listener(short_lived)
    handle.remove()

    await sm_runner.send(sm1, "approve")
    await sm_runner.send(sm2, "approve")

    resident1 = _listeners_without_engine_helper(sm1)[0]
    resident2 = _listeners_without_engine_helper(sm2)[0]
    assert isinstance(resident1, ResidentObserver)
    assert isinstance(resident2, ResidentObserver)
    assert resident1 is not resident2
    assert resident1.log == [
        ("before", "approve", sm1),
        ("on", "approve", sm1),
        ("after", "approve", sm1),
    ]
    assert resident2.log == [
        ("before", "approve", sm2),
        ("on", "approve", sm2),
        ("after", "approve", sm2),
    ]
    assert log == []


async def test_registration_during_an_event_starts_with_the_next_event(sm_runner):
    sm = await sm_runner.start(ApprovalFlow)
    log = []
    a = ApprovalObserver("A", log)
    late = ApprovalObserver("late", log)
    a.machine = sm
    a.remove_on_before = 1
    a.queue_after_remove = True
    a.add_on_before = late
    a.handle = sm.add_listener(a)

    await sm_runner.send(sm, "approve")

    assert _phases(log, "A") == [("A", "before"), ("A", "on"), ("A", "after")]
    assert _phases(log, "late") == [("late", "before"), ("late", "on"), ("late", "after")]
    _assert_events_belong_to(log, sm)


async def test_removal_during_a_failing_callback_keeps_order_and_error_handling(sm_runner):
    sm = await sm_runner.start(ResidentFlow)
    log = []
    a = ApprovalObserver("A", log)
    b = ApprovalObserver("B", log)
    a.machine = sm
    a.remove_on_before = 1
    a.fail_phase = "on"
    a.handle = sm.add_listener(a)
    b.handle = sm.add_listener(b)

    await sm_runner.send(sm, "approve")

    resident = sm.active_listeners[0]
    assert isinstance(resident, ResidentObserver)
    assert [entry[0] for entry in resident.log] == [
        "before",
        "on",
        "after",
    ]
    assert _phases(log, "A") == [("A", "before"), ("A", "on"), ("A", "after")]
    assert _phases(log, "B") == [("B", "before"), ("B", "on"), ("B", "after")]
    assert _listeners_without_engine_helper(sm) == [resident, b]
    _assert_events_belong_to(log, sm)


class StrictApprovalFlow(StateMachine):
    requested = State(initial=True)
    accepted = State()

    approve = requested.to(accepted) | accepted.to(requested)


async def test_unregister_does_not_break_propagating_errors(sm_runner):
    sm = await sm_runner.start(StrictApprovalFlow)
    log = []
    a = ApprovalObserver("A", log)
    a.machine = sm
    a.remove_on_before = 1
    a.fail_phase = "on"
    handle = sm.add_listener(a)
    a.handle = handle

    with pytest.raises(RuntimeError, match="A failed"):
        await sm_runner.send(sm, "approve")

    assert handle.active is False
    assert a not in sm.active_listeners
    assert _phases(log, "A") == [("A", "before"), ("A", "on")]

    # The machine still works normally after the error.
    await sm_runner.send(sm, "approve")
    assert "accepted" in sm.configuration_values


def test_handle_group_and_convenience_removal_forms():
    class PlainFlow(StateChart):
        requested = State(initial=True)
        accepted = State(final=True)
        approve = requested.to(accepted)

    sm = PlainFlow()
    log = []
    a = ApprovalObserver("A", log)
    b = ApprovalObserver("B", log)
    handles = sm.add_listener(a, b)

    assert len(handles) == 2
    assert handles.machine is sm
    assert handles.active is True
    assert handles[0].listener is a
    assert handles[0].registration_id != handles[1].registration_id
    assert str(handles) == str(sm)
    assert repr(handles) == repr(sm)
    assert handles.requested.is_active

    handles[0].remove()
    assert sm.active_listeners == [b]
    sm.remove_listener([handles[0]])
    assert handles.remove() is True
    assert handles.remove() is False
    assert sm.active_listeners == []

    empty = ListenerHandles()
    assert empty.active is False
    assert repr(empty) == "ListenerHandles()"
    assert str(empty) == "ListenerHandles()"
    with pytest.raises(AttributeError):
        _ = empty.requested

    handle = sm.add_listener(a)
    sm.remove_listener(handle.registration_id)
    assert sm.active_listeners == []

    with sm.add_listener(a) as handle:
        assert handle.active is True
    assert handle.active is False

    # Unknown handles and objects are harmless.
    sm.remove_listener("missing")
    sm.remove_listener(ApprovalObserver("unknown", log))
    assert sm.active_listeners == []
    assert sm.add_listener() is sm


def test_listener_handle_forwards_machine_attributes():
    class PlainFlow(StateChart):
        requested = State(initial=True)
        accepted = State(final=True)
        approve = requested.to(accepted)

    sm = PlainFlow()
    handle = sm.add_listener(ApprovalObserver("A", []))

    assert handle.requested.is_active
    assert handle.machine is sm
    assert str(handle) == str(sm)
    assert repr(handle) == repr(sm)


def test_add_failure_rolls_back_the_registration(monkeypatch):
    class PlainFlow(StateChart):
        requested = State(initial=True)
        accepted = State(final=True)
        approve = requested.to(accepted)

    sm = PlainFlow()

    def fail(*_args, **_kwargs):
        raise InvalidDefinition("cannot resolve")

    monkeypatch.setattr(sm, "_add_listener", fail)
    with pytest.raises(InvalidDefinition, match="cannot resolve"):
        sm.add_listener(ApprovalObserver("A", []))

    assert sm.active_listeners == []
    assert sm._listeners == {}


def test_removing_a_listener_object_ignores_class_level_registrations():
    shared = ResidentObserver()

    class SharedFlow(StateChart):
        listeners = [shared]

        requested = State(initial=True)
        accepted = State(final=True)
        approve = requested.to(accepted)

    sm = SharedFlow()
    runtime_handle = sm.add_listener(shared)
    assert len(sm.active_listeners) == 2

    sm.remove_listener(shared)

    assert runtime_handle.active is False
    assert sm.active_listeners == [shared]


def test_remove_listener_ignores_a_handle_from_another_machine():
    class PlainFlow(StateChart):
        requested = State(initial=True)
        accepted = State(final=True)
        approve = requested.to(accepted)

    sm1 = PlainFlow()
    sm2 = PlainFlow()
    listener = ApprovalObserver("A", [])
    handle = sm1.add_listener(listener)

    sm2.remove_listener(handle)

    assert handle.active is True
    assert sm1.active_listeners == [listener]
