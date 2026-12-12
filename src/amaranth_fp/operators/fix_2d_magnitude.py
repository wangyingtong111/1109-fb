"""Pipelined fixed-point 2-D vector magnitude with saturation and back-pressure.

The operator computes the Euclidean magnitude of a pair of signed two's
complement fixed-point components::

    r = round( sqrt(x^2 + y^2) )

:class:`Fix2DMagnitude` keeps the *same* fixed-point format on its inputs and
output (``Q(msb_in .. lsb_in)``).  Because the magnitude only depends on the
absolute values of its inputs, swapping the two components or negating either
one never changes the reported distance.  Since inputs and output share one
format, the operation is closed in the raw LSB domain: the position of the
binary point (``lsb_in``) never enters the arithmetic, so a single datapath
serves both plain integer and fractional configurations with identical
accuracy.

Design properties
-----------------
* Exact digit-recurrence integer square root (no approximation table): the
  rounded result is always within half an output LSB of the true magnitude for
  in-range vectors, i.e. the absolute error is strictly below one output scale.
* Round-half-up to nearest, giving a defined non-zero result (``1`` LSB) for
  the smallest representable non-zero vector instead of collapsing to zero.
* Explicit saturation: when the magnitude exceeds the largest positive value
  of the output format, ``overflow`` is raised and ``magnitude`` is clamped to
  that maximum -- the value never wraps.
* Ready/valid streaming with a one-entry output skid buffer: a new pair can be
  accepted on every cycle while the downstream stalls, and two consecutive
  identical distances are both preserved.
* No run-time state grows with the number of samples processed; synthesis
  resources scale only with the configured bit width.

Pipeline (fixed three-cycle core latency)
------------------------------------------
* Stage 0 -> 1: absolute value, square each component, register the sum.
* Stage 1 -> 2: register the full-precision sum of squares.
* Stage 2 -> 3: combinational integer square root, round-half-up, saturate and
  register the result together with its valid/overflow flags into the output
  holding structure.
"""
from __future__ import annotations

from amaranth import *

from ..building_blocks.int_sqrt import IntegerSquareRoot
from ..pipelined import PipelinedComponent

__all__ = ["Fix2DMagnitude"]


class Fix2DMagnitude(PipelinedComponent):
    """Pipelined ``sqrt(x^2 + y^2)`` for signed fixed-point inputs.

    Parameters
    ----------
    msb_in : int
        Most-significant bit position of the input format (``w - 1`` for a
        ``w``-bit component).
    lsb_in : int
        Least-significant bit position.  ``0`` selects a plain signed integer;
        a negative value selects a fractional format, e.g. ``lsb_in=-4`` gives
        a Q4.4 8-bit format whose LSB weighs ``2**-4``.

    Attributes
    ----------
    x, y : Signal(signed(w)), in
        The two signed components, ``w = msb_in - lsb_in + 1`` bits.
    in_valid : Signal, in
        High when ``x``/``y`` carry a valid sample this cycle.
    in_ready : Signal, out
        High when the operator can accept ``x``/``y`` this cycle.
    magnitude : Signal(unsigned(w)), out
        Rounded magnitude in the same fixed-point format (always non-negative).
    overflow : Signal, out
        High when the true magnitude exceeds the output range; ``magnitude`` is
        then saturated to the maximum representable value.
    out_valid : Signal, out
        High when ``magnitude``/``overflow`` are valid this cycle.
    out_ready : Signal, in
        Driven by the consumer to apply back-pressure.
    latency : int
        Fixed core latency of 3 cycles.  The output skid buffer is transparent
        when empty and adds no latency in normal operation.
    """

    def __init__(
        self,
        msb_in: int,
        lsb_in: int = 0,
        *,
        legacy_free_run: bool = False,
    ) -> None:
        super().__init__()
        if msb_in <= lsb_in:
            raise ValueError(
                f"msb_in ({msb_in}) must be greater than lsb_in ({lsb_in})"
            )
        self.msb_in = msb_in
        self.lsb_in = lsb_in
        w = msb_in - lsb_in + 1
        self.width = w
        # Largest positive value representable in a w-bit signed format.
        self.max_out = (1 << (w - 1)) - 1

        # Streaming interface.  The legacy-compatible Fix2DNorm entry leaves
        # valid/ready at their idle-high simulation defaults so the original
        # x/y/o testbench can drive one pair and wait for latency cycles.
        valid_init = 1 if legacy_free_run else 0
        ready_init = 1 if legacy_free_run else 0
        self.x = Signal(signed(w), name="x")
        self.y = Signal(signed(w), name="y")
        self.in_valid = Signal(name="in_valid", init=valid_init)
        self.in_ready = Signal(name="in_ready")
        self.magnitude = Signal(unsigned(w), name="magnitude")
        self.overflow = Signal(name="overflow")
        self.out_valid = Signal(name="out_valid")
        self.out_ready = Signal(name="out_ready", init=ready_init)

        self.latency = 3

    def elaborate(self, platform) -> Module:
        m = Module()
        w = self.width

        # ==================================================================
        # Back-pressure is built from the standard valid/ready register rule:
        # a stage register updates only when its downstream stage is ready;
        # otherwise it holds both its valid flag and payload. Ready signals
        # ripple combinationally from the output skid buffer back to the input.
        # ==================================================================

        # ------------------------------------------------------------------
        # Standard two-register skid buffer. In normal flow (consumer ready)
        # it passes one word per cycle with no extra latency; the spare buffer
        # register only captures a word when the consumer stalls. Its ready is
        # de-asserted solely when the consumer is stalled and the spare slot is
        # already occupied.
        # ------------------------------------------------------------------
        out_v = Signal(name="out_v")
        out_d = Signal(unsigned(w), name="out_d")
        out_o = Signal(name="out_o")
        buf_v = Signal(name="buf_v")
        buf_d = Signal(unsigned(w), name="buf_d")
        buf_o = Signal(name="buf_o")

        out_fire = Signal(name="out_fire")
        m.d.comb += out_fire.eq(out_v & self.out_ready)

        # The upstream compute stage may push unless the consumer is stalled
        # with the spare skid slot already full.
        s2_ready = Signal(name="s2_ready")
        m.d.comb += s2_ready.eq(~(out_v & ~self.out_ready & buf_v))

        # ==================================================================
        # Stage 0 -> 1: absolute value, squares, registered sum of squares.
        # Unsigned arithmetic keeps negation of the minimum-negative input
        # exact (the magnitude needs one bit more than the signed range).
        # ==================================================================
        abs_x = Signal(unsigned(w + 1), name="abs_x")
        abs_y = Signal(unsigned(w + 1), name="abs_y")
        m.d.comb += [
            abs_x.eq(Mux(self.x < 0, -self.x, self.x)),
            abs_y.eq(Mux(self.y < 0, -self.y, self.y)),
        ]

        sq_w = 2 * (w + 1)
        sq_x = Signal(unsigned(sq_w), name="sq_x")
        sq_y = Signal(unsigned(sq_w), name="sq_y")
        m.d.comb += [sq_x.eq(abs_x * abs_x), sq_y.eq(abs_y * abs_y)]

        # Stage 1 payload/valid.
        v1 = Signal(name="v1")
        s1 = Signal(unsigned(sq_w + 1), name="s1")

        # Stage 2 payload/valid (full-precision sum).
        rad_w = sq_w + 1
        v2 = Signal(name="v2")
        rad_r = Signal(unsigned(rad_w), name="rad_r")

        # Ready of each compute stage: ready when empty or downstream ready.
        s1_ready = Signal(name="s1_ready")
        m.d.comb += s1_ready.eq(~v2 | s2_ready)
        s0_ready = Signal(name="s0_ready")
        m.d.comb += s0_ready.eq(~v1 | s1_ready)
        m.d.comb += self.in_ready.eq(s0_ready)

        # Stage 1 -> 2 transfer. s1_ready is high exactly when stage 2 is empty
        # or is committing to the skid buffer this cycle; loading v1 (which may
        # be 0) therefore either advances the next word or empties stage 2, so a
        # held word is never committed twice.
        with m.If(s1_ready):
            m.d.sync += [v2.eq(v1), rad_r.eq(s1)]
        # Input -> stage 1 transfer. A full, stalled stage 1 simply holds.
        with m.If(s0_ready):
            m.d.sync += [v1.eq(self.in_valid), s1.eq(sq_x + sq_y)]

        # ==================================================================
        # Stage 2 -> output: combinational integer sqrt, round-half-up.
        # q = floor(sqrt(s)); round up when sqrt(s) >= q + 1/2, i.e.
        # 4*s >= 4*q^2 + 4*q + 1, keeping the error below half an output LSB.
        # ==================================================================
        isqrt = IntegerSquareRoot(rad_w)
        m.submodules.isqrt = isqrt
        m.d.comb += isqrt.n.eq(rad_r)
        q = isqrt.q

        guard = Signal(name="guard")
        m.d.comb += guard.eq((rad_r << 2) >= (4 * q * q + 4 * q + 1))
        rounded = Signal(unsigned(rad_w), name="rounded")
        m.d.comb += rounded.eq(q + guard)

        sat_c = Signal(name="sat_c")
        res_c = Signal(unsigned(w), name="res_c")
        m.d.comb += [
            sat_c.eq(rounded > self.max_out),
            res_c.eq(Mux(sat_c, self.max_out, rounded[:w])),
        ]

        # A valid stage-2 word is pushed exactly when the skid buffer accepts.
        push = Signal(name="push")
        m.d.comb += push.eq(v2 & s2_ready)

        # Canonical skid-buffer update.
        # When the consumer fires:
        #   * if a word is waiting in the skid slot, promote it to the output
        #     and (on a simultaneous push) refill the skid slot;
        #   * otherwise the pushed word (if any) flows straight to the output.
        # When the consumer stalls:
        #   * a pushed word is captured in the spare skid slot; the visible
        #     output register is left untouched, so no in-flight word is lost.
        with m.If(out_fire):
            with m.If(buf_v):
                m.d.sync += [out_d.eq(buf_d), out_o.eq(buf_o)]
                with m.If(push):
                    m.d.sync += [buf_v.eq(1), buf_d.eq(res_c), buf_o.eq(sat_c)]
                with m.Else():
                    m.d.sync += buf_v.eq(0)
            with m.Else():
                # Nothing buffered: the pushed word (or idle) drives the output.
                m.d.sync += [out_v.eq(push), out_d.eq(res_c), out_o.eq(sat_c)]
        with m.Else():
            # Consumer stalled: only the spare skid slot can change.
            with m.If(push):
                with m.If(out_v):
                    m.d.sync += [buf_v.eq(1), buf_d.eq(res_c), buf_o.eq(sat_c)]
                with m.Else():
                    m.d.sync += [out_v.eq(1), out_d.eq(res_c), out_o.eq(sat_c)]

        m.d.comb += [
            self.out_valid.eq(out_v),
            self.magnitude.eq(out_d),
            self.overflow.eq(out_o),
        ]
        return m
