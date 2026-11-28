"""Deferring events until the active state no longer retains them."""

import pytest
from statemachine.event import BoundEvent
from statemachine.event_data import TriggerData
from statemachine.exceptions import InvalidDefinition
from statemachine.exceptions import TransitionNotAllowed
from statemachine.io import load
from statemachine.io.native import native_dict_to_definition

from statemachine import State
from statemachine import StateChart
from statemachine import StateMachine


class MaterialReview(StateChart):
    awaiting_registration = State(initial=True, defer=["confirm"])
    pending_confirmation = State()
    confirmed = State(final=True)

    register = awaiting_registration.to(pending_confirmation)
    confirm = pending_confirmation.to(confirmed)

    def __init__(self, *args, **kwargs):
        self.confirmed_ids = []
        self.confirmed_payloads = []
        super().__init__(*args, **kwargs)

    def on_confirm(self, event_data, send_id, payload=None):
        assert event_data.send_id == send_id
        self.confirmed_ids.append(send_id)
        self.confirmed_payloads.append(payload)


class RepeatableReview(StateChart):
    awaiting_registration = State(initial=True, defer=["confirm"])
    pending_confirmation = State()
    confirmed = State()

    register = awaiting_registration.to(pending_confirmation)
    confirm = pending_confirmation.to(confirmed)
    reopen = confirmed.to(awaiting_registration)

    def __init__(self, *args, **kwargs):
        self.confirmed_ids = []
        super().__init__(*args, **kwargs)

    def on_confirm(self, event_data):
        self.confirmed_ids.append(event_data.trigger_data.send_id)


class StrictMaterialReview(StateMachine):
    awaiting_registration = State(initial=True, defer=["confirm"])
    pending_confirmation = State()
    confirmed = State(final=True)

    register = awaiting_registration.to(pending_confirmation)
    confirm = pending_confirmation.to(confirmed)


class ImmediateConfirmation(StateChart):
    active = State(initial=True, defer=["confirm"])
    confirmed = State(final=True)

    confirm = active.to(confirmed)


async def test_a_confirm_waits_for_registration_and_keeps_its_id(sm_runner):
    sm = await sm_runner.start(MaterialReview)

    assert await sm_runner.send(sm, "confirm", send_id="R7", payload="materials") is None
    assert sm.awaiting_registration.is_active
    assert sm.deferred_event_ids == ["confirm"]
    assert sm.is_deferred("confirm")
    assert sm.is_event_deferred("confirm")
    assert sm.state_defers("confirm")
    assert sm.has_deferred_events
    assert sm.deferred == sm.deferred_events
    assert sm.deferred_triggers[0] is sm.deferred_events[0].trigger_data

    pending = sm.deferred_events[0]
    assert pending.id == "confirm"
    assert pending == "confirm"
    assert pending == pending.trigger_data
    assert pending == sm.deferred_events[0]
    assert pending.name == "Confirm"
    assert pending.send_id == "R7"
    assert pending.args == ()
    assert pending.kwargs == {"payload": "materials"}
    assert pending.machine is sm
    assert str(pending) == "confirm"
    assert repr(pending) == "DeferredEvent('confirm', send_id='R7')"
    assert {pending} == {sm.deferred_events[0]}
    assert pending.sequence >= 0

    await sm_runner.send(sm, "register")

    assert sm.confirmed.is_active
    assert sm.confirmed_ids == ["R7"]
    assert sm.confirmed_payloads == ["materials"]
    assert sm.deferred_events == []
    assert not sm.is_deferred("confirm")


async def test_the_same_send_id_is_not_confirmed_twice(sm_runner):
    sm = await sm_runner.start(RepeatableReview)

    await sm_runner.send(sm, "confirm", send_id="R7")
    await sm_runner.send(sm, "register")
    await sm_runner.send(sm, "reopen")
    await sm_runner.send(sm, "confirm", send_id="R7")

    assert sm.awaiting_registration.is_active
    assert sm.confirmed_ids == ["R7"]
    assert sm.deferred_events == []

    await sm_runner.send(sm, "confirm", send_id="R8")
    assert sm.deferred_event_ids == ["confirm"]
    assert sm.deferred_events[0].send_id == "R8"


async def test_an_expired_confirm_is_not_recalled_by_a_later_registration(sm_runner):
    sm = await sm_runner.start(MaterialReview)

    await sm_runner.send(sm, "confirm", send_id="R7")
    sm.cancel_event("R7")

    assert sm.deferred_events == []
    assert not sm.has_deferred_events

    await sm_runner.send(sm, "register")

    assert sm.pending_confirmation.is_active
    assert sm.confirmed_ids == []


async def test_cancelling_one_send_id_keeps_the_other(sm_runner):
    sm = await sm_runner.start(MaterialReview)

    await sm_runner.send(sm, "confirm", send_id="R7")
    await sm_runner.send(sm, "confirm", send_id="R8")
    sm.cancel_event("R7")

    assert [event.send_id for event in sm.deferred_events] == ["R8"]

    await sm_runner.send(sm, "register")
    assert sm.confirmed_ids == ["R8"]


async def test_a_deferred_event_without_a_send_id_is_still_recalled(sm_runner):
    sm = await sm_runner.start(MaterialReview)

    await sm_runner.send(sm, "confirm")
    assert sm.deferred_events[0].send_id is None

    await sm_runner.send(sm, "register")
    assert sm.confirmed_ids == [None]


async def test_a_deferrable_event_with_a_transition_runs_immediately(sm_runner):
    sm = await sm_runner.start(ImmediateConfirmation)

    await sm_runner.send(sm, "confirm")

    assert sm.confirmed.is_active
    assert sm.deferred_events == []


def test_an_undeclared_event_keeps_the_existing_ignore_behavior():
    sm = MaterialReview()

    assert sm.send("unknown") is None

    assert sm.awaiting_registration.is_active
    assert sm.deferred_events == []


def test_an_undeclared_event_keeps_the_existing_rejection_behavior():
    sm = StrictMaterialReview()

    with pytest.raises(TransitionNotAllowed):
        sm.send("unknown")

    assert sm.awaiting_registration.is_active
    assert sm.deferred_events == []


def test_a_state_machine_does_not_reject_a_declared_deferral():
    sm = StrictMaterialReview()

    sm.send("confirm", send_id="R7")

    assert sm.deferred_event_ids == ["confirm"]

    sm.send("register")

    assert sm.confirmed.is_active


def test_clearing_the_engine_drops_deferred_events():
    sm = MaterialReview()
    sm.send("confirm", send_id="R7")

    sm._engine.clear()

    assert sm.deferred_events == []


def test_state_defer_accepts_one_id_or_many():
    class Deferring(StateChart):
        a = State(initial=True, defer="confirm cancel")
        b = State(final=True)
        go = a.to(b)

    assert Deferring.a.defer == ["confirm", "cancel"]
    assert Deferring.a.defers("confirm")
    assert Deferring.a.defers("cancel")
    assert not Deferring.a.defers(None)
    assert not Deferring.a.defers("other")


class _Future:
    def __init__(self):
        self.result = None

    def done(self):
        return False

    def set_result(self, value):
        self.result = value


def test_deferred_queue_treats_cancelled_and_keyless_triggers():
    sm = MaterialReview()
    queue = sm._engine.deferred_queue
    cancelled = TriggerData(sm, BoundEvent(id="confirm", _sm=sm), send_id="R7")
    cancelled.cancelled = True

    assert not queue.add(cancelled)

    keyless = TriggerData(sm, BoundEvent(id="confirm", _sm=sm))
    assert queue.add(keyless)
    assert queue.pop_ready(lambda trigger: False) == [keyless]
    assert queue.is_empty()

    skipped = TriggerData(sm, BoundEvent(id="confirm", _sm=sm))
    assert queue.add(skipped)
    skipped.cancelled = True
    assert queue.pop_ready(lambda trigger: False) == []

    expired = TriggerData(sm, BoundEvent(id="confirm", _sm=sm), send_id="R9")
    expired.future = _Future()
    assert queue.add(expired)
    queue.cancel("R9")
    assert expired.future.result is None

    no_send_id = TriggerData(sm, BoundEvent(id="confirm", _sm=sm))
    assert queue.add(no_send_id)
    queue.cancel(None)  # type: ignore[arg-type]
    assert queue.is_empty()


async def test_native_statecharts_can_defer_events(sm_runner):
    doc = """
    states:
      awaiting_registration:
        initial: true
        defer: [confirm]
        transitions:
          - {event: register, target: pending_confirmation}
      pending_confirmation:
        transitions:
          - {event: confirm, target: confirmed}
      confirmed: {final: true}
    """
    sm = await sm_runner.start(load(doc, format="yaml", validate=True))

    await sm_runner.send(sm, "confirm", send_id="R7")
    assert sm.deferred_event_ids == ["confirm"]

    await sm_runner.send(sm, "register")
    assert sm.confirmed.is_active


def test_native_defer_accepts_a_single_string():
    definition = native_dict_to_definition(
        {"states": {"a": {"initial": True, "defer": "confirm cancel"}}}
    )

    assert definition.states["a"].defer == ["confirm", "cancel"]


def test_native_defer_rejects_other_types():
    with pytest.raises(InvalidDefinition, match="'defer' must be"):
        native_dict_to_definition({"states": {"a": {"initial": True, "defer": 1}}})
