import pytest

import pyrtl
from pyrtl.rtllib.wrap_reminder import (
    ReminderState,
    ScheduleStatus,
    build_wrap_reminder,
    forward_distance,
    schedule_status_value,
    target_after_ticks,
)


def _inputs(ports, cycles):
    return {
        ports.timestamp.name: [cycle["time"] for cycle in cycles],
        ports.schedule.name: [cycle.get("schedule", 0) for cycle in cycles],
        ports.schedule_target.name: [cycle.get("target", 0) for cycle in cycles],
        ports.acknowledge.name: [cycle.get("ack", 0) for cycle in cycles],
    }


def _run(cycles, width=8, event_id_width=4):
    pyrtl.reset_working_block()
    ports = build_wrap_reminder(width=width, event_id_width=event_id_width)
    sim = pyrtl.Simulation()
    sim.step_multiple(_inputs(ports, cycles))
    return ports, sim, sim.tracer.trace


def _cycle(time, schedule=0, target=0, ack=0):
    return {"time": time, "schedule": schedule, "target": target, "ack": ack}


@pytest.mark.parametrize("width", [2, 3, 4, 5, 8])
def test_modular_distance_and_half_turn_status(width):
    modulus = 1 << width
    half_turn = 1 << (width - 1)

    for now in range(modulus):
        for distance in (0, 1, half_turn - 1, half_turn, min(half_turn + 1, modulus - 1), modulus - 1):
            target = (now + distance) % modulus
            assert forward_distance(now, target, width) == distance
            status = schedule_status_value(now, target, width)
            if distance == 0:
                assert status is ScheduleStatus.ACCEPTED_IMMEDIATE
            elif distance < half_turn:
                assert status is ScheduleStatus.ACCEPTED_FUTURE
            elif distance == half_turn:
                assert status is ScheduleStatus.REJECT_AT_HALF_TURN
            else:
                assert status is ScheduleStatus.REJECT_BEYOND_HALF_TURN


def test_board_case_250_plus_three_uses_modulo_256_target_253():
    assert target_after_ticks(250, 3, 8) == 253
    assert target_after_ticks(255, 1, 8) == 0
    assert target_after_ticks(250, 127, 8) == 121
    assert target_after_ticks(250, 128, 8) == 122


def test_board_reminder_fires_at_253_in_same_cycle_as_comparison():
    cycles = [_cycle(time % 256) for time in range(248, 258)]
    cycles[2] = _cycle(250, schedule=1, target=253)

    ports, _sim, trace = _run(cycles)

    assert trace[ports.schedule_status.name][2] == ScheduleStatus.ACCEPTED_FUTURE
    assert trace[ports.schedule_distance.name][2] == 3
    assert trace[ports.due.name] == [0, 0, 0, 0, 0, 1, 0, 0, 0, 0]
    assert trace[ports.notify.name][5:] == [1, 1, 1, 1, 1]
    assert trace[ports.state.name][5] == ReminderState.ARMED
    assert trace[ports.state.name][6] == ReminderState.NOTIFIED
    assert trace[ports.new_event_id.name][5] == 1
    assert sum(trace[ports.due.name]) == 1


def test_acknowledgement_clears_latched_notification_after_due():
    cycles = [_cycle(time % 256) for time in range(248, 257)]
    cycles[2] = _cycle(250, schedule=1, target=253)
    cycles[6] = _cycle(254, ack=1)

    ports, _sim, trace = _run(cycles)

    assert trace[ports.due.name][5] == 1
    assert trace[ports.acknowledge_accepted.name][6] == 1
    assert trace[ports.acknowledged_event_id.name][6] == 1
    assert trace[ports.notify.name][6] == 1
    assert trace[ports.state.name][6] == ReminderState.NOTIFIED
    assert trace[ports.state.name][7] == ReminderState.EMPTY
    assert trace[ports.notify.name][7:] == [0, 0]


def test_unacked_reminder_does_not_retrigger_after_full_wrap():
    cycles = [_cycle((250 + index) % 256) for index in range(260)]
    cycles[0] = _cycle(250, schedule=1, target=253)

    ports, _sim, trace = _run(cycles)

    assert trace[ports.due.name][3] == 1
    assert trace[ports.due.name][259] == 0
    assert sum(trace[ports.due.name]) == 1
    assert all(value == 1 for value in trace[ports.notify.name][3:])
    assert all(value == ReminderState.NOTIFIED for value in trace[ports.state.name][4:])
    assert all(value == 1 for value in trace[ports.event_id.name][4:])


@pytest.mark.parametrize("width", [4, 8])
def test_maximum_allowed_distance_fires_without_extra_cycle(width):
    half_turn = 1 << (width - 1)
    target = half_turn - 1
    cycles = [_cycle(time) for time in range(half_turn)]
    cycles[0] = _cycle(0, schedule=1, target=target)

    ports, _sim, trace = _run(cycles, width=width)

    assert trace[ports.schedule_status.name][0] == ScheduleStatus.ACCEPTED_FUTURE
    assert trace[ports.schedule_distance.name][0] == target
    assert trace[ports.due.name][-1] == 1
    assert sum(trace[ports.due.name]) == 1


@pytest.mark.parametrize("width", [4, 8])
def test_exact_half_turn_is_rejected_and_cannot_fire(width):
    half_turn = 1 << (width - 1)
    cycles = [_cycle(time) for time in range(half_turn + 1)]
    cycles[0] = _cycle(0, schedule=1, target=half_turn)

    ports, _sim, trace = _run(cycles, width=width)

    assert trace[ports.schedule_status.name][0] == ScheduleStatus.REJECT_AT_HALF_TURN
    assert trace[ports.schedule_accepted.name][0] == 0
    assert trace[ports.schedule_rejected.name][0] == 1
    assert sum(trace[ports.due.name]) == 0
    assert all(state == ReminderState.EMPTY for state in trace[ports.state.name])


@pytest.mark.parametrize("width", [4, 8])
def test_ack_and_immediate_new_due_same_cycle_keep_new_item(width):
    cycles = [_cycle(time) for time in range(9)]
    cycles[0] = _cycle(0, schedule=1, target=3)
    cycles[5] = _cycle(5, schedule=1, target=5, ack=1)
    cycles[7] = _cycle(7, ack=1)

    ports, _sim, trace = _run(cycles, width=width)

    assert trace[ports.due.name][3] == 1
    assert trace[ports.new_event_id.name][3] == 1

    race = 5
    assert trace[ports.state.name][race] == ReminderState.NOTIFIED
    assert trace[ports.acknowledge_accepted.name][race] == 1
    assert trace[ports.acknowledged_event_id.name][race] == 1
    assert trace[ports.schedule_status.name][race] == (
        ScheduleStatus.ACCEPTED_IMMEDIATE
    )
    assert trace[ports.due.name][race] == 1
    assert trace[ports.new_event_id.name][race] == 2
    assert trace[ports.event_id.name][race] == 1

    assert trace[ports.state.name][race + 1] == ReminderState.NOTIFIED
    assert trace[ports.notify.name][race + 1] == 1
    assert trace[ports.event_id.name][race + 1] == 2

    assert trace[ports.acknowledge_accepted.name][7] == 1
    assert trace[ports.acknowledged_event_id.name][7] == 2
    assert trace[ports.state.name][8] == ReminderState.EMPTY
    assert trace[ports.notify.name][8] == 0


def test_ack_on_due_beat_does_not_acknowledge_the_new_item():
    cycles = [_cycle(time) for time in range(7)]
    cycles[0] = _cycle(0, schedule=1, target=3)
    cycles[3] = _cycle(3, ack=1)
    cycles[5] = _cycle(5, ack=1)

    ports, _sim, trace = _run(cycles)

    assert trace[ports.due.name][3] == 1
    assert trace[ports.state.name][3] == ReminderState.ARMED
    assert trace[ports.acknowledge_accepted.name][3] == 0
    assert trace[ports.acknowledged_event_id.name][3] == 0
    assert trace[ports.notify.name][3] == 1

    assert trace[ports.state.name][4] == ReminderState.NOTIFIED
    assert trace[ports.event_id.name][4] == 1
    assert trace[ports.acknowledge_accepted.name][5] == 1
    assert trace[ports.acknowledged_event_id.name][5] == 1
    assert trace[ports.state.name][6] == ReminderState.EMPTY
    assert trace[ports.notify.name][6] == 0


def test_consecutive_scheduled_reminders_and_acks():
    cycles = [_cycle(time) for time in range(10, 20)]
    cycles[0] = _cycle(10, schedule=1, target=12)
    cycles[3] = _cycle(13, ack=1, schedule=1, target=15)
    cycles[6] = _cycle(16, ack=1, schedule=1, target=17)
    cycles[8] = _cycle(18, ack=1)

    ports, _sim, trace = _run(cycles)

    assert trace[ports.due.name] == [0, 0, 1, 0, 0, 1, 0, 1, 0, 0]
    assert [trace[ports.new_event_id.name][index] for index in (2, 5, 7)] == [1, 2, 3]
    assert [trace[ports.acknowledge_accepted.name][index] for index in (3, 6, 8)] == [
        1,
        1,
        1,
    ]
    assert [trace[ports.acknowledged_event_id.name][index] for index in (3, 6, 8)] == [
        1,
        2,
        3,
    ]
    assert trace[ports.state.name][9] == ReminderState.EMPTY
    assert trace[ports.notify.name][9] == 0
    assert sum(trace[ports.due.name]) == 3


def test_invalid_width_rejected_by_python_helper():
    with pytest.raises(ValueError, match="width"):
        build_wrap_reminder(width=0)
    with pytest.raises(ValueError, match="ticks"):
        target_after_ticks(0, -1, 8)
