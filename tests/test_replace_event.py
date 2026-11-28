"""Replacing one pending delayed event without cancelling its ``send_id`` group.

A ``send_id`` names a business request. Several reminders may be scheduled for the same
request, so cancelling the whole group is too broad when only one reminder is rescheduled.
``replace_event()`` swaps one trigger for a new one; ``cancel_event()`` keeps its meaning.
"""

from types import SimpleNamespace

import pytest
from statemachine.event import BoundEvent
from statemachine.event_data import TriggerData

from statemachine import ReplaceResult
from statemachine import ReplaceStatus
from statemachine import State
from statemachine import StateChart


class Reminders(StateChart):
    idle = State(initial=True)

    remind = idle.to.itself(on="record")
    notify = idle.to.itself(on="record")

    def __init__(self, *args, **kwargs):
        self.sent = []
        super().__init__(*args, **kwargs)

    def record(self, label):
        self.sent.append(label)


def reminder(sm, label, due, send_id="app"):
    """Queue one reminder due in ``due`` ms, without running the processing loop."""
    event = BoundEvent(id="remind", name="Remind", delay=due, _sm=sm)
    return event.put(label, send_id=send_id)


def notification(sm, label, due, send_id="app"):
    """Queue a notification event, distinct from ``Reminders.remind``."""
    event = BoundEvent(id="notify", name="Notify", delay=due, _sm=sm)
    return event.put(label, send_id=send_id)


def test_replace_status_is_a_string_comparable_enum_member():
    assert ReplaceStatus.REPLACED == "replaced"
    assert str(ReplaceStatus.REPLACED) == "replaced"
    assert ReplaceStatus.OK is ReplaceStatus.REPLACED
    assert ReplaceStatus.ALREADY_SENT is ReplaceStatus.FINISHED
    assert ReplaceStatus.MISSING is ReplaceStatus.NOT_FOUND


def test_replace_result_reports_its_status_and_new_trigger():
    sm = Reminders()
    old_a = reminder(sm, "A", 10)
    result = sm.replace_event(old_a, delay=20)

    assert result == ReplaceStatus.REPLACED
    assert result == "replaced"
    assert result
    assert result == True  # noqa: E712
    assert result.replaced
    assert not result.finished
    assert not result.not_found
    assert result.value == "replaced"
    assert result.name == "REPLACED"
    assert result.old_trigger is old_a
    assert result.new_trigger is result.trigger is not old_a
    assert str(result) == "replaced"
    assert "ReplaceResult" in repr(result)


@pytest.mark.parametrize("status", [ReplaceStatus.FINISHED, ReplaceStatus.NOT_FOUND])
def test_a_result_without_a_replacement_is_falsy(status):
    result = ReplaceResult(status)

    assert not result
    assert result == False  # noqa: E712
    assert result == status
    assert result.trigger is None
    assert result.new_trigger is None


def test_missing_trigger_attributes_raise_attribute_error():
    result = ReplaceResult(ReplaceStatus.NOT_FOUND)

    with pytest.raises(AttributeError):
        result.execution_time  # noqa: B018


def test_results_compare_by_identity_of_their_triggers():
    sm = Reminders()
    old_a = reminder(sm, "A", 10)
    first = sm.replace_event(old_a, delay=20)
    other = ReplaceResult(first.status, first.old_trigger, first.trigger)
    different = ReplaceResult(first.status)

    assert first == other
    assert first != different
    assert first != object()
    assert hash(first) == hash(first.status)


def test_replacing_a_trigger_exposes_the_new_trigger_attributes():
    sm = Reminders()
    old_a = reminder(sm, "A", 10)
    result = sm.replace_event(old_a, delay=20)

    assert result.send_id == "app"
    assert result.args == ("A",)


@pytest.mark.timeout(10)
async def test_replacing_one_reminder_keeps_the_other_of_the_same_request(sm_runner, clock):
    sm = await sm_runner.start(Reminders)
    old_a = reminder(sm, "A", 10)
    b = reminder(sm, "B", 30)

    result = sm.replace_event(old_a, delay=15)

    assert result == ReplaceStatus.REPLACED
    assert (old_a.cancelled, b.cancelled) == (True, False)
    clock.now += 1.0
    await sm_runner.processing_loop(sm)

    assert sm.sent == ["A", "B"]


@pytest.mark.timeout(10)
async def test_replacing_by_send_id_and_event_keeps_the_other_reminder(sm_runner, clock):
    sm = await sm_runner.start(Reminders)
    old_a = reminder(sm, "A", 10)
    b = reminder(sm, "B", 30)

    result = sm.replace_event("remind", send_id="app", delay=15)

    assert result == ReplaceStatus.REPLACED
    assert (old_a.cancelled, b.cancelled) == (True, False)
    clock.now += 1.0
    await sm_runner.processing_loop(sm)

    assert sm.sent == ["A", "B"]


@pytest.mark.timeout(10)
async def test_a_send_id_alone_replaces_the_oldest_trigger_of_the_group(sm_runner, clock):
    sm = await sm_runner.start(Reminders)
    old_a = reminder(sm, "A", 10)
    b = reminder(sm, "B", 30)

    result = sm.replace_event("app", delay=15)

    assert result == ReplaceStatus.REPLACED
    assert (old_a.cancelled, b.cancelled) == (True, False)
    clock.now += 1.0
    await sm_runner.processing_loop(sm)

    assert sm.sent == ["A", "B"]


@pytest.mark.timeout(10)
async def test_the_new_trigger_has_its_own_identity_and_planned_time(sm_runner, clock):
    sm = await sm_runner.start(Reminders)
    old_a = reminder(sm, "A", 10)

    result = sm.replace_event(old_a, delay=15)

    assert result.trigger is not old_a
    assert result.trigger.sequence > old_a.sequence
    assert result.trigger.execution_time == pytest.approx(1000.015)


@pytest.mark.timeout(10)
async def test_a_processed_trigger_cannot_be_replaced_into_a_second_run(sm_runner, clock):
    sm = await sm_runner.start(Reminders)
    old_a = reminder(sm, "A", 10)
    reminder(sm, "B", 20)

    clock.now += 1.0
    await sm_runner.processing_loop(sm)
    assert sm.sent == ["A", "B"]

    result = sm.replace_event(old_a, delay=5)

    assert result == ReplaceStatus.FINISHED
    assert result == "finished"
    assert result.trigger is None
    clock.now += 1.0
    await sm_runner.processing_loop(sm)
    assert sm.sent == ["A", "B"]


@pytest.mark.timeout(10)
async def test_an_already_processed_event_id_and_send_id_report_finished(sm_runner, clock):
    sm = await sm_runner.start(Reminders)
    reminder(sm, "A", 10)

    clock.now += 1.0
    await sm_runner.processing_loop(sm)

    result = sm.replace_event("remind", send_id="app", delay=5)

    assert result == ReplaceStatus.FINISHED
    assert sm.sent == ["A"]


def test_a_receipt_that_was_never_queued_is_not_found():
    sm = Reminders()
    ghost = sm.remind.build_trigger("A", machine=sm, send_id="app")

    result = sm.replace_event(ghost, delay=10)

    assert result == ReplaceStatus.NOT_FOUND
    assert result == "not_found"
    assert result.trigger is None
    assert sm._engine.external_queue.is_empty()


def test_an_unknown_send_id_and_event_is_not_found():
    sm = Reminders()

    result = sm.replace_event("remind", send_id="never", delay=10)

    assert result == ReplaceStatus.NOT_FOUND


def test_cancel_event_still_cancels_the_whole_send_id_group(clock):
    sm = Reminders()
    reminder(sm, "A", 10)
    reminder(sm, "B", 20)

    sm.cancel_event("app")
    clock.now += 1.0
    sm._processing_loop()

    assert sm.sent == []


def test_cancel_event_after_replacement_cancels_the_new_and_other_reminders(clock):
    sm = Reminders()
    old_a = reminder(sm, "A", 10)
    reminder(sm, "B", 20)

    sm.replace_event(old_a, delay=15)
    sm.cancel_event("app")
    clock.now += 1.0
    sm._processing_loop()

    assert sm.sent == []


@pytest.mark.timeout(10)
async def test_the_old_awaiting_caller_gets_none_and_the_new_reminder_runs(sm_runner, clock):
    sm = await sm_runner.start(Reminders)
    old_a = reminder(sm, "A", 10)
    reminder(sm, "B", 30)

    result = sm.replace_event(old_a, delay=15)
    clock.now += 1.0
    await sm_runner.processing_loop(sm)

    if result.trigger.future is not None:
        assert result.trigger.future.result() is None
    if old_a.future is not None:
        assert old_a.future.result() is None
    assert sm.sent == ["A", "B"]


def test_put_and_trigger_replace_accept_new_payloads(clock):
    sm = Reminders()
    old_a = reminder(sm, "A", 10)
    b = reminder(sm, "B", 30)

    result = sm.remind.put("A2", send_id="app", replace=old_a, delay=15)
    clock.now += 1.0
    sm._processing_loop()

    assert result == ReplaceStatus.REPLACED
    assert result.trigger.args == ("A2",)
    assert b.cancelled is False
    assert sm.sent == ["A2", "B"]


def test_trigger_replace_delegates_to_the_machine():
    sm = Reminders()
    old_a = reminder(sm, "A", 10)

    result = old_a.replace("A2", delay=15)

    assert result == ReplaceStatus.REPLACED
    assert result.trigger.args == ("A2",)
    assert old_a.cancelled is True


def test_reschedule_event_is_an_alias():
    sm = Reminders()
    old_a = reminder(sm, "A", 10)

    result = sm.reschedule_event(old_a, delay=15)

    assert result == ReplaceStatus.REPLACED


def test_trigger_reschedule_is_an_alias():
    sm = Reminders()
    old_a = reminder(sm, "A", 10)

    result = old_a.reschedule(delay=15)

    assert result == ReplaceStatus.REPLACED


def test_replacing_by_event_object_is_supported():
    sm = Reminders()
    old_a = reminder(sm, "A", 10)

    result = sm.replace_event(sm.remind, delay=15)

    assert result == ReplaceStatus.REPLACED
    assert old_a.cancelled is True


def test_replacing_by_send_id_with_an_explicit_event():
    sm = Reminders()
    old_a = reminder(sm, "A", 10)
    b = reminder(sm, "B", 30)

    result = sm.replace_event("app", event="remind", delay=15)

    assert result == ReplaceStatus.REPLACED
    assert (old_a.cancelled, b.cancelled) == (True, False)


def test_an_event_id_is_recognized_in_the_declared_events():
    sm = Reminders()
    old_a = reminder(sm, "A", 10)

    result = sm.replace_event("remind", send_id="app", delay=15)

    assert result == ReplaceStatus.REPLACED
    assert old_a.cancelled is True


def test_replace_requires_a_target():
    sm = Reminders()

    with pytest.raises(ValueError, match="needs a TriggerData"):
        sm.replace_event()


def test_replace_rejects_other_trigger_types():
    sm = Reminders()

    with pytest.raises(TypeError, match="expects a TriggerData"):
        sm.replace_event(42)


def test_replace_keeps_the_group_of_an_exact_trigger():
    sm = Reminders()
    old_a = reminder(sm, "A", 10)

    with pytest.raises(ValueError, match="keeps the send_id"):
        sm.replace_event(old_a, send_id="other", delay=15)


def test_old_must_be_a_trigger():
    sm = Reminders()

    with pytest.raises(TypeError, match="'old' must be a TriggerData"):
        sm.replace_event(old="not-a-trigger", delay=15)


def test_replacing_a_trigger_of_another_machine_is_rejected():
    sm = Reminders()
    other = Reminders()
    trigger = reminder(other, "A", 10)

    with pytest.raises(ValueError, match="another machine"):
        sm.replace_event(trigger, delay=15)


def test_event_put_replace_true_targets_the_oldest_of_the_event_and_group():
    sm = Reminders()
    old_a = reminder(sm, "A", 10)
    b = reminder(sm, "B", 30)

    result = sm.remind.put("A2", send_id="app", replace=True, delay=15)

    assert result == ReplaceStatus.REPLACED
    assert (old_a.cancelled, b.cancelled) == (True, False)
    assert result.trigger.args == ("A2",)


def test_a_cancelled_exact_trigger_is_not_found():
    sm = Reminders()
    old_a = reminder(sm, "A", 10)
    sm.cancel_event("app")

    result = sm.replace_event(old_a, delay=15)

    assert result == ReplaceStatus.NOT_FOUND
    assert result.trigger is None


def test_finished_history_is_bounded(clock):
    sm = Reminders()
    sm._engine.external_queue._FINISHED_LIMIT = 1
    first = reminder(sm, "A", 10, send_id="first")
    second = reminder(sm, "B", 20, send_id="second")

    clock.now += 1.0
    sm._processing_loop()

    assert first.dispatched
    assert second.dispatched
    assert sm.replace_event("remind", send_id="first", delay=5) == ReplaceStatus.NOT_FOUND
    assert sm.replace_event("remind", send_id="second", delay=5) == ReplaceStatus.FINISHED


def test_send_with_replace_returns_the_result_without_running_the_loop():
    sm = Reminders()
    old_a = reminder(sm, "A", 10)

    result = sm.send("remind", "A2", delay=15, send_id="app", replace=old_a)

    assert result == ReplaceStatus.REPLACED
    assert result.trigger.args == ("A2",)
    assert old_a.cancelled is True
    assert sm.sent == []


def test_send_with_replace_honours_an_explicit_zero_delay(clock):
    sm = Reminders()
    old_a = reminder(sm, "A", 10)

    result = sm.send("remind", "A2", delay=0, send_id="app", replace=old_a)

    assert result == ReplaceStatus.REPLACED
    assert result.trigger.execution_time == pytest.approx(1000.0)


def test_send_with_replace_true_targets_by_event_and_send_id():
    sm = Reminders()
    old_a = reminder(sm, "A", 10)

    result = sm.send("remind", "A2", delay=15, send_id="app", replace=True)

    assert result == ReplaceStatus.REPLACED
    assert result.trigger.args == ("A2",)
    assert old_a.cancelled is True


def test_a_direct_bound_event_call_with_replace_returns_the_result():
    sm = Reminders()
    old_a = reminder(sm, "A", 10)

    result = sm.remind("A2", delay=15, send_id="app", replace=old_a)

    assert result == ReplaceStatus.REPLACED
    assert result.trigger.args == ("A2",)
    assert old_a.cancelled is True


def test_a_non_sentinel_replace_value_stays_an_event_argument():
    sm = Reminders()

    trigger = sm.remind.put("A", send_id="app", replace="kept")

    assert trigger.kwargs == {"replace": "kept"}


def test_put_replace_uses_a_declared_delay_when_no_delay_is_given(clock):
    sm = Reminders()
    old_a = reminder(sm, "A", 10)
    declared = BoundEvent(id="remind", name="Remind", delay=25, _sm=sm)

    result = declared.put("A2", send_id="app", replace=old_a)

    assert result == ReplaceStatus.REPLACED
    assert result.trigger.execution_time == pytest.approx(1000.025)


def test_an_exact_trigger_not_at_the_head_is_found():
    sm = Reminders()
    first = reminder(sm, "A", 10)
    second = reminder(sm, "B", 20)

    result = sm.replace_event(second, delay=5)

    assert result == ReplaceStatus.REPLACED
    assert (first.cancelled, second.cancelled) == (False, True)


def test_key_replacement_skips_cancelled_triggers():
    sm = Reminders()
    reminder(sm, "A", 10)
    reminder(sm, "B", 20)
    sm.cancel_event("app")
    live = reminder(sm, "C", 30)

    result = sm.replace_event("remind", send_id="app", delay=5)

    assert result == ReplaceStatus.REPLACED
    assert result.old_trigger is live
    assert live.cancelled is True


def test_key_replacement_skips_another_send_id():
    sm = Reminders()
    other = reminder(sm, "X", 10, send_id="other")
    wanted = reminder(sm, "A", 20, send_id="app")

    result = sm.replace_event("remind", send_id="app", delay=5)

    assert result == ReplaceStatus.REPLACED
    assert result.old_trigger is wanted
    assert other.cancelled is False


def test_key_replacement_skips_another_event():
    sm = Reminders()
    other = notification(sm, "N", 10, send_id="app")
    wanted = reminder(sm, "A", 20, send_id="app")

    result = sm.replace_event("remind", send_id="app", delay=5)

    assert result == ReplaceStatus.REPLACED
    assert result.old_trigger is wanted
    assert other.cancelled is False


def test_a_trigger_with_no_event_can_be_replaced_when_an_event_is_given(clock):
    sm = Reminders()
    null = TriggerData(machine=sm, event=None, send_id="null")
    sm._engine.external_queue.put(null)

    result = sm.replace_event(null, event="remind")

    assert result == ReplaceStatus.REPLACED
    assert null.cancelled is True
    assert result.trigger.event == "remind"
    assert result.trigger.execution_time == pytest.approx(1000.0)
    assert sm._engine.external_queue._event_id(null) is None


def test_a_trigger_with_no_event_cannot_be_replaced_without_one():
    sm = Reminders()
    null = TriggerData(machine=sm, event=None, send_id="null")
    sm._engine.external_queue.put(null)

    with pytest.raises(ValueError, match="no event"):
        sm.replace_event(null)


def test_drain_marks_live_triggers_as_finished():
    sm = Reminders()
    first = reminder(sm, "A", 10)
    second = reminder(sm, "B", 20)

    drained = sm._engine.external_queue.drain()

    assert drained == [first, second]
    assert first.dispatched
    assert second.dispatched
    assert sm.replace_event("remind", send_id="app", delay=5) == ReplaceStatus.FINISHED


def test_internal_queue_pop_marks_the_trigger_dispatched():
    sm = Reminders()
    trigger = sm.remind.build_trigger("A", machine=sm)
    sm._engine.internal_queue.put(trigger)

    assert sm._engine.internal_queue.pop() is trigger
    assert trigger.dispatched is True


def test_event_only_lookup_after_finish_reports_finished(clock):
    sm = Reminders()
    reminder(sm, "A", 10)

    clock.now += 1.0
    sm._processing_loop()

    assert sm.replace_event("remind", delay=5) == ReplaceStatus.FINISHED


def test_an_unknown_name_with_a_send_id_still_targets_the_group():
    sm = Reminders()
    old_a = reminder(sm, "A", 10)

    result = sm.replace_event("not-an-event", send_id="app", delay=5)

    assert result == ReplaceStatus.REPLACED
    assert old_a.cancelled is True


def test_replace_inherits_the_declared_delay_when_none_is_given(clock):
    sm = Reminders()
    old_a = BoundEvent(id="remind", name="Remind", delay=40, _sm=sm).put("A", send_id="app")

    result = sm.replace_event(old_a)

    assert result == ReplaceStatus.REPLACED
    assert result.trigger.execution_time == pytest.approx(1000.04)


def test_event_like_object_with_an_id_can_select_the_event():
    sm = Reminders()
    old_a = reminder(sm, "A", 10)

    result = sm.replace_event(SimpleNamespace(id="remind"), delay=5)

    assert result == ReplaceStatus.REPLACED
    assert old_a.cancelled is True


def test_an_explicit_event_name_that_is_not_declared_is_not_found():
    sm = Reminders()
    reminder(sm, "A", 10)

    result = sm.replace_event(send_id="app", event="not-an-event", delay=5)

    assert result == ReplaceStatus.NOT_FOUND


def test_a_replace_result_can_be_the_next_target_or_old_trigger():
    sm = Reminders()
    old_a = reminder(sm, "A", 10)

    first = sm.replace_event(old_a, delay=20)
    second = sm.replace_event(first, delay=30)
    third = sm.replace_event(old=second, delay=40)

    assert first.status is second.status is third.status is ReplaceStatus.REPLACED
    assert old_a.cancelled
    assert first.trigger.cancelled
    assert second.trigger.cancelled
