"""Wrap-safe, single-slot reminder controller for narrow timestamps.

The board supplies an unsigned ``width``-bit timestamp that wraps from
``2**width - 1`` to zero.  A reminder target is therefore stored in the same
short width.  The modular forward distance is::

    distance = (target - timestamp) mod 2**width

A request is accepted only when ``0 <= distance < 2**(width - 1)``.  The
half-turn distance itself is ambiguous: it is equally far forward and
backward, so requests at or beyond it receive a distinct rejection status.

The controller has three states:

* ``EMPTY``: no reminder is stored.
* ``ARMED``: an accepted target is waiting for ``timestamp == target``.
* ``NOTIFIED``: ``reminder_notify`` is held until a one-cycle ``acknowledge``
  pulse is sampled.

A due comparison is combinational, so a normal forward reminder asserts
``reminder_due`` and ``reminder_notify`` in the same cycle as the timestamp
match.  The state register moves to ``NOTIFIED`` at the next clock edge.  A
new immediate request can occur in the same cycle as an acknowledgement of the
previous item; the due/new-request transition has priority over the old
acknowledgement.  Small event and acknowledgement identifiers make the old and
new items observable in a waveform.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

import pyrtl


class ReminderState(IntEnum):
    """Finite-state machine values for :attr:`WrapReminderPorts.state`."""

    EMPTY = 0
    ARMED = 1
    NOTIFIED = 2


class ScheduleStatus(IntEnum):
    """Distinguishable result of a ``schedule`` request."""

    NO_REQUEST = 0
    ACCEPTED_FUTURE = 1
    ACCEPTED_IMMEDIATE = 2
    REJECT_AT_HALF_TURN = 3
    REJECT_BEYOND_HALF_TURN = 4


@dataclass(frozen=True)
class WrapReminderPorts:
    """Ports and state wires returned by :func:`build_wrap_reminder`."""

    width: int
    event_id_width: int
    timestamp: pyrtl.Input
    schedule: pyrtl.Input
    schedule_target: pyrtl.Input
    acknowledge: pyrtl.Input
    state: pyrtl.Register
    target: pyrtl.Register
    event_id: pyrtl.Register
    state_out: pyrtl.Output
    target_out: pyrtl.Output
    pending: pyrtl.Output
    armed: pyrtl.Output
    notify: pyrtl.Output
    due: pyrtl.Output
    acknowledge_accepted: pyrtl.Output
    schedule_accepted: pyrtl.Output
    schedule_rejected: pyrtl.Output
    schedule_status: pyrtl.Output
    schedule_distance: pyrtl.Output
    target_distance: pyrtl.Output
    new_event_id: pyrtl.Output
    acknowledged_event_id: pyrtl.Output


def validate_width(width: int) -> None:
    """Validate a supported local timestamp width."""
    if not isinstance(width, int) or isinstance(width, bool):
        msg = "width must be an integer"
        raise TypeError(msg)
    if not 1 <= width <= 64:
        msg = "width must be between 1 and 64 bits"
        raise ValueError(msg)


def modulo_mask(width: int) -> int:
    """Return the unsigned mask for a ``width``-bit counter."""
    validate_width(width)
    return (1 << width) - 1


def half_turn_distance(width: int) -> int:
    """Return the first ambiguous modular distance, ``2**(width - 1)``."""
    validate_width(width)
    return 1 << (width - 1)


def forward_distance(now: int, target: int, width: int) -> int:
    """Return the forward modular distance from ``now`` to ``target``."""
    validate_width(width)
    return (int(target) - int(now)) & modulo_mask(width)


def target_after_ticks(now: int, ticks: int, width: int) -> int:
    """Return the absolute timestamp reached ``ticks`` after ``now``."""
    validate_width(width)
    if ticks < 0:
        msg = "ticks must be non-negative"
        raise ValueError(msg)
    return (int(now) + int(ticks)) & modulo_mask(width)


def schedule_status_value(
    now: int, target: int, width: int, request: bool = True
) -> ScheduleStatus:
    """Return the Python-model status for one scheduling request."""
    if not request:
        return ScheduleStatus.NO_REQUEST
    distance = forward_distance(now, target, width)
    half_turn = half_turn_distance(width)
    if distance == 0:
        return ScheduleStatus.ACCEPTED_IMMEDIATE
    if distance < half_turn:
        return ScheduleStatus.ACCEPTED_FUTURE
    if distance == half_turn:
        return ScheduleStatus.REJECT_AT_HALF_TURN
    return ScheduleStatus.REJECT_BEYOND_HALF_TURN


def build_wrap_reminder(
    width: int = 8,
    event_id_width: int = 4,
    prefix: str = "wrap_reminder",
) -> WrapReminderPorts:
    """Build the wrap-safe reminder controller in the active PyRTL block.

    :param width: Timestamp and target width.  The board case uses ``8``.
    :param event_id_width: Width of the small generated-item tag.  It stores
        only a sequence number, not timestamp history.
    :param prefix: Prefix used for generated wire names.
    :return: All inputs, state registers, and observable outputs.
    """
    validate_width(width)
    if not isinstance(event_id_width, int) or isinstance(event_id_width, bool):
        msg = "event_id_width must be an integer"
        raise TypeError(msg)
    if not 1 <= event_id_width <= 16:
        msg = "event_id_width must be between 1 and 16 bits"
        raise ValueError(msg)
    if not prefix:
        msg = "prefix must be non-empty"
        raise ValueError(msg)

    timestamp = pyrtl.Input(width, f"{prefix}_timestamp")
    schedule = pyrtl.Input(1, f"{prefix}_schedule")
    schedule_target = pyrtl.Input(width, f"{prefix}_schedule_target")
    acknowledge = pyrtl.Input(1, f"{prefix}_ack")

    state = pyrtl.Register(2, f"{prefix}_state", reset_value=int(ReminderState.EMPTY))
    target = pyrtl.Register(width, f"{prefix}_target", reset_value=0)
    event_id = pyrtl.Register(
        event_id_width, f"{prefix}_event_id", reset_value=0
    )

    # PyRTL's subtraction result has one carry/borrow bit; the low ``width``
    # bits are exactly the modulo-2**width forward distance.
    schedule_distance_w = (schedule_target - timestamp)[0:width]
    target_distance_w = (target - timestamp)[0:width]

    half_turn = half_turn_distance(width)
    schedule_at_now = schedule_distance_w == 0
    schedule_at_half = schedule_distance_w == half_turn
    schedule_beyond_half = schedule_distance_w > half_turn
    schedule_within_half = schedule_distance_w < half_turn

    schedule_accepted_w = schedule & schedule_within_half
    schedule_immediate_w = schedule_accepted_w & schedule_at_now
    schedule_rejected_w = schedule & ~schedule_within_half

    status_w = pyrtl.select(
        schedule,
        pyrtl.select(
            schedule_at_now,
            int(ScheduleStatus.ACCEPTED_IMMEDIATE),
            pyrtl.select(
                schedule_within_half,
                int(ScheduleStatus.ACCEPTED_FUTURE),
                pyrtl.select(
                    schedule_at_half,
                    int(ScheduleStatus.REJECT_AT_HALF_TURN),
                    int(ScheduleStatus.REJECT_BEYOND_HALF_TURN),
                ),
            ),
        ),
        int(ScheduleStatus.NO_REQUEST),
    )

    target_hit = (timestamp == target) & (state == int(ReminderState.ARMED))
    due_w = target_hit | schedule_immediate_w

    # An acknowledgement only clears an item already waiting for confirmation.
    # If a new due event is present in this same cycle, the next-state priority
    # below keeps the new item in NOTIFIED rather than consuming the ack.
    ack_accepted_w = acknowledge & (state == int(ReminderState.NOTIFIED))

    next_event_id = (event_id + 1)[0:event_id.bitwidth]
    next_state_after_ack = pyrtl.select(
        ack_accepted_w,
        int(ReminderState.EMPTY),
        state,
    )
    next_state_after_schedule = pyrtl.select(
        schedule_accepted_w,
        pyrtl.select(
            schedule_immediate_w,
            int(ReminderState.NOTIFIED),
            int(ReminderState.ARMED),
        ),
        next_state_after_ack,
    )
    next_state_w = pyrtl.select(
        due_w,
        int(ReminderState.NOTIFIED),
        next_state_after_schedule,
    )

    state.next <<= next_state_w
    target.next <<= pyrtl.select(schedule_accepted_w, schedule_target, target)
    event_id.next <<= pyrtl.select(due_w, next_event_id, event_id)

    state_out = pyrtl.Output(2, f"{prefix}_state_out")
    state_out <<= state
    target_out = pyrtl.Output(width, f"{prefix}_target_out")
    target_out <<= target
    pending = pyrtl.Output(1, f"{prefix}_pending")
    pending <<= state != int(ReminderState.EMPTY)
    armed = pyrtl.Output(1, f"{prefix}_armed")
    armed <<= state == int(ReminderState.ARMED)
    notify = pyrtl.Output(1, f"{prefix}_notify")
    notify <<= (state == int(ReminderState.NOTIFIED)) | due_w
    due = pyrtl.Output(1, f"{prefix}_due")
    due <<= due_w
    acknowledge_accepted = pyrtl.Output(1, f"{prefix}_ack_accepted")
    acknowledge_accepted <<= ack_accepted_w
    schedule_accepted_out = pyrtl.Output(1, f"{prefix}_schedule_accepted")
    schedule_accepted_out <<= schedule_accepted_w
    schedule_rejected_out = pyrtl.Output(1, f"{prefix}_schedule_rejected")
    schedule_rejected_out <<= schedule_rejected_w
    schedule_status = pyrtl.Output(3, f"{prefix}_schedule_status")
    schedule_status <<= status_w
    schedule_distance = pyrtl.Output(width, f"{prefix}_schedule_distance")
    schedule_distance <<= schedule_distance_w
    target_distance = pyrtl.Output(width, f"{prefix}_target_distance")
    target_distance <<= target_distance_w
    new_event_id = pyrtl.Output(event_id_width, f"{prefix}_new_event_id")
    new_event_id <<= pyrtl.select(due_w, next_event_id, 0)
    acknowledged_event_id = pyrtl.Output(
        event_id_width, f"{prefix}_ack_event_id"
    )
    acknowledged_event_id <<= pyrtl.select(ack_accepted_w, event_id, 0)

    return WrapReminderPorts(
        width=width,
        event_id_width=event_id_width,
        timestamp=timestamp,
        schedule=schedule,
        schedule_target=schedule_target,
        acknowledge=acknowledge,
        state=state,
        target=target,
        event_id=event_id,
        state_out=state_out,
        target_out=target_out,
        pending=pending,
        armed=armed,
        notify=notify,
        due=due,
        acknowledge_accepted=acknowledge_accepted,
        schedule_accepted=schedule_accepted_out,
        schedule_rejected=schedule_rejected_out,
        schedule_status=schedule_status,
        schedule_distance=schedule_distance,
        target_distance=target_distance,
        new_event_id=new_event_id,
        acknowledged_event_id=acknowledged_event_id,
    )
