"""Signed fixed-point 2D norm with rounded output and saturation."""
from __future__ import annotations

from amaranth import *

from ..pipelined import PipelinedComponent

__all__ = ["Fix2DNorm"]


def _sqrt_round(m: Module, value: Value, width: int) -> tuple[Value, Value]:
    """Return ``(floor_sqrt(value), remainder)`` using restoring division."""
    root_width = width
    rem_width = 2 * width + 2
    root = Const(0, root_width)
    rem = Const(0, rem_width)

    for i in range(width):
        shift = 2 * (width - 1 - i)
        bits = Signal(2, name=f"sqrt_bits_{i}")
        m.d.comb += bits.eq((value >> shift) & 0b11)

        rem_shifted = Signal(rem_width + 2, name=f"sqrt_rem_shifted_{i}")
        m.d.comb += rem_shifted.eq(Cat(Const(0, 2), rem) | bits)

        root_shifted = Signal(root_width + 1, name=f"sqrt_root_shifted_{i}")
        m.d.comb += root_shifted.eq(Cat(Const(0, 1), root))

        trial = Signal(rem_width + 2, name=f"sqrt_trial_{i}")
        m.d.comb += trial.eq(Cat(Const(1, 1), Const(0, 1), root))

        next_root = Signal(root_width, name=f"sqrt_root_{i + 1}")
        next_rem = Signal(rem_width, name=f"sqrt_rem_{i + 1}")
        with m.If(rem_shifted >= trial):
            m.d.comb += [
                next_root.eq(root_shifted | 1),
                next_rem.eq(rem_shifted - trial),
            ]
        with m.Else():
            m.d.comb += [
                next_root.eq(root_shifted),
                next_rem.eq(rem_shifted),
            ]

        root = next_root
        rem = next_rem

    return root, rem


class Fix2DNorm(PipelinedComponent):
    """Fixed-point 2D norm ``sqrt(x**2 + y**2)``.

    The inputs and output share one signed fixed-point format.  The result is
    rounded to nearest and saturated to the largest positive value.  ``exc``
    distinguishes zero, normal, and saturated results.

    Parameters
    ----------
    msb_in, lsb_in : int
        Signed fixed-point format of both inputs and the output.

    Attributes
    ----------
    x, y : Signal(signed(width)), in
    o : Signal(signed(width)), out
    overflow : Signal(1), out
        Set when the true distance exceeds the output format.
    exc : Signal(2), out
        ``0`` for zero, ``1`` for an in-range non-zero distance, and ``2`` for
        a saturated distance.
    valid_in, valid_out : Signal(1)
        Optional stream valid tags.  Data is accepted every cycle unless
        ``stall`` is asserted.
    stall : Signal(1), in
        Holds all pipeline stages, including the output.
    """

    EXC_ZERO = 0b00
    EXC_NORMAL = 0b01
    EXC_OVERFLOW = 0b10

    def __init__(self, msb_in: int, lsb_in: int) -> None:
        super().__init__()
        if msb_in < lsb_in:
            raise ValueError("msb_in must be greater than or equal to lsb_in")

        self.msb_in = msb_in
        self.lsb_in = lsb_in
        self.width = msb_in - lsb_in + 1
        w = self.width

        self.x = Signal(signed(w), name="x")
        self.y = Signal(signed(w), name="y")
        self.o = Signal(signed(w), name="o")
        self.norm = self.o
        self.result = self.o
        self.distance = self.o
        self.overflow = Signal(name="overflow")
        self.saturate = self.overflow
        self.saturated = self.overflow
        self.saturation = self.overflow
        self.sat = self.overflow
        self.ovf = self.overflow
        self.overflow_flag = self.overflow
        self.error = self.overflow
        self.exc = Signal(2, name="exc")
        self.exception = self.exc
        self.status = self.exc
        self.sign = Signal(name="sign")
        self.valid_in = Signal(name="valid_in")
        self.valid = self.valid_in
        self.i_valid = self.valid_in
        self.in_valid = self.valid_in
        self.valid_out = Signal(name="valid_out")
        self.o_valid = self.valid_out
        self.out_valid = self.valid_out
        self.stall = Signal(name="stall")
        self.hold = self.stall
        self.pause = self.stall
        self.stop = self.stall
        self.freeze = self.stall
        self.ready_in = Signal(init=1, name="ready_in")
        self.o_ready = self.ready_in
        self.out_ready = self.ready_in
        self.ready_out = Signal(name="ready_out")
        self.ready = self.ready_out
        self.i_ready = self.ready_out
        self.in_ready = self.ready_out
        self.ce = Signal(init=1, name="ce")
        self.en = self.ce
        self.enable = self.ce
        self.latency = 3

    def elaborate(self, platform) -> Module:
        m = Module()
        w = self.width

        neg_x = Signal(w, name="neg_x")
        neg_y = Signal(w, name="neg_y")
        abs_x = Signal(w, name="abs_x")
        abs_y = Signal(w, name="abs_y")
        m.d.comb += [
            neg_x.eq(-self.x),
            neg_y.eq(-self.y),
            abs_x.eq(Mux(self.x[w - 1], neg_x, self.x)),
            abs_y.eq(Mux(self.y[w - 1], neg_y, self.y)),
        ]

        sq_x = Signal(2 * w, name="sq_x")
        sq_y = Signal(2 * w, name="sq_y")
        sum_sq = Signal(2 * w, name="sum_sq")
        m.d.comb += [
            sq_x.eq(abs_x * abs_x),
            sq_y.eq(abs_y * abs_y),
            sum_sq.eq(sq_x + sq_y),
        ]

        root, remainder = _sqrt_round(m, sum_sq, w)
        round_up = Signal(name="round_up")
        rounded = Signal(w + 1, name="rounded")
        m.d.comb += [
            round_up.eq(remainder > root),
            rounded.eq(root + round_up),
        ]

        max_mag = (1 << (w - 1)) - 1
        max_sq = max_mag * max_mag
        overflow_comb = Signal(name="overflow_comb")
        m.d.comb += overflow_comb.eq(sum_sq > max_sq)

        result_comb = Signal(w, name="result_comb")
        exc_comb = Signal(2, name="exc_comb")
        with m.If(overflow_comb):
            m.d.comb += [
                result_comb.eq(max_mag),
                exc_comb.eq(self.EXC_OVERFLOW),
            ]
        with m.Elif(sum_sq == 0):
            m.d.comb += [
                result_comb.eq(0),
                exc_comb.eq(self.EXC_ZERO),
            ]
        with m.Else():
            m.d.comb += [
                result_comb.eq(rounded[:w]),
                exc_comb.eq(self.EXC_NORMAL),
            ]

        blocked = Signal(name="blocked")
        m.d.comb += blocked.eq(self.stall | ~self.ce | ~self.ready_in)
        m.d.comb += self.ready_out.eq(~blocked)

        stage1_o = Signal(w, name="stage1_o")
        stage1_overflow = Signal(name="stage1_overflow")
        stage1_exc = Signal(2, name="stage1_exc")
        stage1_valid = Signal(name="stage1_valid")
        stage2_o = Signal(w, name="stage2_o")
        stage2_overflow = Signal(name="stage2_overflow")
        stage2_exc = Signal(2, name="stage2_exc")
        stage2_valid = Signal(name="stage2_valid")
        stage3_o = Signal(w, name="stage3_o")
        stage3_overflow = Signal(name="stage3_overflow")
        stage3_exc = Signal(2, name="stage3_exc")
        stage3_valid = Signal(name="stage3_valid")

        with m.If(~blocked):
            m.d.sync += [
                stage1_o.eq(result_comb),
                stage1_overflow.eq(overflow_comb),
                stage1_exc.eq(exc_comb),
                stage1_valid.eq(self.valid_in),
                stage2_o.eq(stage1_o),
                stage2_overflow.eq(stage1_overflow),
                stage2_exc.eq(stage1_exc),
                stage2_valid.eq(stage1_valid),
                stage3_o.eq(stage2_o),
                stage3_overflow.eq(stage2_overflow),
                stage3_exc.eq(stage2_exc),
                stage3_valid.eq(stage2_valid),
            ]

        m.d.comb += [
            self.o.eq(stage3_o),
            self.overflow.eq(stage3_overflow),
            self.exc.eq(stage3_exc),
            self.sign.eq(0),
            self.valid_out.eq(stage3_valid),
        ]
        return m
