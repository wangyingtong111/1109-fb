"""Combinational (fully unrolled) unsigned integer square root.

Computes ``q = floor(sqrt(n))`` and the remainder ``r = n - q*q`` using the
classic digit-recurrence (subtract-and-shift) algorithm.  Every iteration is
unrolled into pure combinational logic, so the result is available in the same
cycle.  Registering the inputs/outputs lets a parent component build a
pipelined sqrt with a chosen latency.

The recurrence keeps two running values, ``x`` (the residual) and ``q`` (the
root built so far).  At each iteration it folds in the next two bits of the
radicand and tests whether the next partial root can be set::

    trial = (q << 2) + 1
    if (x << 2) + two_bits >= trial:
        x = (x << 2) + two_bits - trial
        q = (q << 1) + 1
    else:
        x = (x << 2) + two_bits
        q = (q << 1)

Both the residual and the root stay within the declared widths for an input of
``width`` bits, so no overflow handling is required.
"""
from __future__ import annotations

from amaranth import *

__all__ = ["IntegerSquareRoot"]


class IntegerSquareRoot(Elaboratable):
    """Fully unrolled combinational integer square root.

    Parameters
    ----------
    width : int
        Bit width of the input ``n``.  The root is ``ceil(width / 2)`` bits.

    Attributes
    ----------
    n : Signal(unsigned(width)), in
        Unsigned radicand.
    q : Signal(unsigned(ceil(width / 2))), out
        ``floor(sqrt(n))``.
    remainder : Signal(unsigned(ceil(width / 2) + 1)), out
        ``n - q*q``.
    """

    def __init__(self, width: int) -> None:
        if width < 1:
            raise ValueError(f"width must be >= 1, got {width}")
        self.width = width
        self.root_width = (width + 1) // 2

        self.n = Signal(unsigned(width), name="isqrt_n")
        self.q = Signal(unsigned(self.root_width), name="isqrt_q")
        self.remainder = Signal(unsigned(self.root_width + 1), name="isqrt_rem")

    def elaborate(self, platform) -> Module:
        m = Module()
        width = self.width
        rw = self.root_width

        x = Signal(unsigned(rw + 2), name="isqrt_x0")
        q = Signal(unsigned(rw + 1), name="isqrt_q0")

        if width % 2 == 1:
            # Odd width: consume the single most-significant bit first.
            top = self.n[width - 1].as_unsigned()
            x1 = Signal(unsigned(rw + 2), name="isqrt_x_init")
            q1 = Signal(unsigned(rw + 1), name="isqrt_q_init")
            # A single bit is 0 or 1; taking it leaves residual 0 and sets
            # the top root bit when it is 1.
            m.d.comb += [x1.eq(0), q1.eq(top)]
            prev_x, prev_q = x1, q1
            start = width - 3  # next pair's high index
        else:
            m.d.comb += [x.eq(0), q.eq(0)]
            prev_x, prev_q = x, q
            start = width - 2

        # Consume the remaining bit pairs from the most-significant end.
        while start >= 0:
            pair = self.n[start:start + 2].as_unsigned()

            shifted_x = Signal(unsigned(rw + 2), name=f"isqrt_xs_{start}")
            trial = Signal(unsigned(rw + 2), name=f"isqrt_trial_{start}")
            next_x = Signal(unsigned(rw + 2), name=f"isqrt_xn_{start}")
            next_q = Signal(unsigned(rw + 1), name=f"isqrt_qn_{start}")

            m.d.comb += [
                shifted_x.eq((prev_x << 2) | pair),
                trial.eq((prev_q << 2) + 1),
            ]
            with m.If(shifted_x >= trial):
                m.d.comb += [
                    next_x.eq(shifted_x - trial),
                    next_q.eq((prev_q << 1) | 1),
                ]
            with m.Else():
                m.d.comb += [
                    next_x.eq(shifted_x),
                    next_q.eq(prev_q << 1),
                ]
            prev_x, prev_q = next_x, next_q
            start -= 2

        m.d.comb += [
            self.q.eq(prev_q[:rw]),
            self.remainder.eq(prev_x[: len(self.remainder)]),
        ]
        return m
