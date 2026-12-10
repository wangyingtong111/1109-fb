"""Slope-limited signed offset correction controller.

Ports (all values are sampled on the rising ``CLK`` edge):

* ``RST_N``: synchronous active-low reset.
* ``TARGET``: signed 16-bit target in the full ``-32768..32767`` range.
* ``TARGET_VALID``: target request; a rising edge or a changed target while high starts a new transaction.
* ``PAUSE``: when high, no target is accepted and no ramp step or arrival is produced.
* ``OFFSET``: registered signed 16-bit output, changing by at most ``MAX_STEP`` LSBs.
* ``ACCEPTED``: one-cycle pulse for a target accepted at the latest clock edge.
* ``ARRIVED``: one-cycle pulse aligned with the final output step reaching the target.
* ``BUSY``: registered active-target state, held through pause and cleared at arrival.

The cycle-accurate Python model uses the same old-state/next-state ordering as
the generated RTL.  When an old target finishes on the same edge that accepts a
new target, the post-edge sample contains both ``ARRIVED`` for the old result
and ``ACCEPTED`` for the new request.  ``MAX_STEP`` is a PyXHDL ``ARGS`` value
(and the ``OffsetCorrectionModel`` constructor parameter), not a state register.
"""

from dataclasses import dataclass

import pyxhdl as X
from pyxhdl import xlib as XL


WIDTH = 16
MAX_STEP = 4


@dataclass(frozen=True)
class OffsetCorrectionSample:
    offset: int
    accepted: bool
    arrived: bool
    busy: bool


def clamp_signed(value, width):
    minimum = -(1 << (width - 1))
    maximum = (1 << (width - 1)) - 1
    return max(minimum, min(maximum, int(value)))


class OffsetCorrectionModel:
    """Cycle-accurate reference for ``OffsetCorrection``."""

    def __init__(self, width=WIDTH, max_step=MAX_STEP):
        if width < 2:
            raise ValueError("width must be at least 2")
        if max_step < 1:
            raise ValueError("max_step must be positive")

        self.width = width
        self.max_step = max_step
        self.offset = 0
        self.goal = 0
        self.busy = False
        self.accepted = False
        self.arrived = False
        self.valid_prev = False

    def sample(self):
        return OffsetCorrectionSample(
            offset=self.offset,
            accepted=self.accepted,
            arrived=self.arrived,
            busy=self.busy,
        )

    def tick(self, target=0, valid=False, pause=False, reset_n=True):
        if not reset_n:
            self.offset = 0
            self.goal = 0
            self.busy = False
            self.accepted = False
            self.arrived = False
            self.valid_prev = False
            return self.sample()

        target_value = clamp_signed(target, self.width)
        valid_high = bool(valid)
        valid_rise = valid_high and not self.valid_prev
        target_changed = target_value != self.goal
        accept = valid_high and not bool(pause) and (valid_rise or target_changed)
        accepted_next = accept
        arrived_next = False
        busy_next = self.busy
        next_offset = self.offset

        if not pause:
            old_goal = self.goal
            remaining = old_goal - self.offset
            within_final_step = (
                -self.max_step <= remaining <= self.max_step
            )
            reachable = self.busy and within_final_step

            if self.busy:
                if within_final_step:
                    next_offset = old_goal
                    arrived_next = True
                elif remaining > self.max_step:
                    next_offset = self.offset + self.max_step
                elif remaining < -self.max_step:
                    next_offset = self.offset - self.max_step

            if accept:
                self.goal = target_value
                busy_next = True
            elif reachable:
                busy_next = False

        self.offset = clamp_signed(next_offset, self.width)
        self.busy = busy_next
        self.accepted = accepted_next
        self.arrived = arrived_next
        self.valid_prev = valid_high
        return self.sample()


class OffsetCorrection(X.Entity):
    PORTS = (
        X.Port("CLK", X.Port.IN, type="bit"),
        X.Port("RST_N", X.Port.IN, type="bit"),
        X.Port("TARGET", X.Port.IN, type=f"s{WIDTH}"),
        X.Port("TARGET_VALID", X.Port.IN, type="bit"),
        X.Port("PAUSE", X.Port.IN, type="bit"),
        X.Port("OFFSET", X.Port.OUT, type=f"s{WIDTH}"),
        X.Port("ARRIVED", X.Port.OUT, type="bit"),
        X.Port("ACCEPTED", X.Port.OUT, type="bit"),
        X.Port("BUSY", X.Port.OUT, type="bit"),
    )

    ARGS = dict(WIDTH=WIDTH, MAX_STEP=MAX_STEP)

    @X.hdl_process(sens="+CLK")
    def run():
        goal = X.mkreg(X.Sint(WIDTH))
        valid_prev = X.mkreg(X.BIT)
        wide_dtype = X.Sint(WIDTH + 1)

        if RST_N != 1:
            OFFSET = 0
            goal = 0
            ARRIVED = 0
            ACCEPTED = 0
            BUSY = 0
            valid_prev = 0
        else:
            valid_rise = (TARGET_VALID == 1) and (valid_prev == 0)
            target_changed = TARGET != goal
            accept = (
                (TARGET_VALID == 1)
                and (PAUSE == 0)
                and (valid_rise or target_changed)
            )
            remaining = XL.cast(goal, wide_dtype) - XL.cast(OFFSET, wide_dtype)
            within_step = (remaining <= MAX_STEP) and (remaining >= -MAX_STEP)
            reach = (BUSY == 1) and within_step

            ARRIVED = (PAUSE == 0) and reach
            ACCEPTED = accept

            if PAUSE == 0:
                if accept:
                    goal = TARGET

                if BUSY == 1:
                    if within_step:
                        OFFSET = goal
                    elif remaining > MAX_STEP:
                        OFFSET = OFFSET + MAX_STEP
                    elif remaining < -MAX_STEP:
                        OFFSET = OFFSET - MAX_STEP

                if accept:
                    BUSY = 1
                elif reach:
                    BUSY = 0

            valid_prev = TARGET_VALID


OffsetCorrectionController = OffsetCorrection
OffsetRampController = OffsetCorrection

