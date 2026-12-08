"""Signed ALU with optional saturating output and an elastic result queue.

The ALU accepts a new instruction on the ``i_*`` handshake whenever ``i_ready``
is asserted.  Results leave through the ``o_*`` handshake.  A result, its
saturation flag, and its transaction tag are stored as one queue entry, so a
downstream stall cannot separate them from each other.
"""

from enum import IntEnum

from ..hdl import *
from . import wiring
from .wiring import In, Out


__all__ = ["AluOp", "SaturatingALU", "alu_reference"]


class AluOp(IntEnum):
    """Operation encodings accepted by :class:`SaturatingALU`.

    The four original two-bit encodings (OR, AND, XOR, SUB) are kept, so an
    instruction word generated for the original ALU can be zero-extended into
    this encoding without changing its meaning.
    """

    OR = 0b0000
    AND = 0b0001
    XOR = 0b0010
    SUB = 0b0011
    ADD = 0b0100
    NEG = 0b0101


class SaturatingALU(wiring.Component):
    """A signed ALU with optional saturation and tagged elastic output.

    Parameters
    ----------
    width : int
        Width of ``i_a``, ``i_b``, and ``o_result``.  The operands and result
        are interpreted as two's complement values.
    tag_width : int
        Width of the transaction tag carried unchanged from input to output.

    Interface
    ---------
    ``i_valid`` / ``i_ready`` / ``i_op`` / ``i_a`` / ``i_b`` / ``i_tag`` /
    ``i_saturate`` form the instruction handshake.  ``o_valid`` / ``o_ready`` /
    ``o_result`` / ``o_sat`` / ``o_tag`` form the result handshake.

    ``o_sat`` is asserted only for an arithmetic operation whose exact signed
    result is outside the representable range and for which ``i_saturate`` is
    asserted.  Bitwise operations never saturate.  When ``i_saturate`` is
    deasserted, arithmetic results wrap exactly as the original non-saturating
    ALU did.

    The result queue holds two entries and has a fixed, one-clock latency when
    empty.  With an always-ready downstream it accepts and returns one
    instruction per clock.  A stalled downstream may leave two entries queued;
    ``i_ready`` then deasserts while preserving upstream ordering.
    """

    LATENCY = 1
    DEPTH = 2

    def __init__(self, width, *, tag_width=8):
        if not isinstance(width, int) or width < 1:
            raise ValueError(f"width must be a positive integer, not {width!r}")
        if not isinstance(tag_width, int) or tag_width < 1:
            raise ValueError(f"tag_width must be a positive integer, not {tag_width!r}")

        self._width = width
        self._tag_width = tag_width
        super().__init__({
            "i_valid": In(1),
            "i_ready": Out(1),
            "i_op": In(4),
            "i_a": In(signed(width)),
            "i_b": In(signed(width)),
            "i_tag": In(tag_width),
            "i_saturate": In(1),

            "o_valid": Out(1),
            "o_ready": In(1),
            "o_result": Out(signed(width)),
            "o_sat": Out(1),
            "o_tag": Out(tag_width),
        })

    @property
    def width(self):
        return self._width

    @property
    def tag_width(self):
        return self._tag_width

    def elaborate(self, platform):
        m = Module()
        width = self._width
        tag_width = self._tag_width

        a_signed = self.i_a.as_signed()
        b_signed = self.i_b.as_signed()
        add_wide = a_signed + b_signed
        sub_wide = a_signed - b_signed
        neg_wide = -a_signed

        arith_wide = Signal(signed(width + 1))
        arith = Signal()
        bitwise = Signal(width)

        with m.Switch(self.i_op):
            with m.Case(AluOp.OR):
                m.d.comb += bitwise.eq(self.i_a | self.i_b)
            with m.Case(AluOp.AND):
                m.d.comb += bitwise.eq(self.i_a & self.i_b)
            with m.Case(AluOp.XOR):
                m.d.comb += bitwise.eq(self.i_a ^ self.i_b)
            with m.Case(AluOp.SUB):
                m.d.comb += [arith.eq(1), arith_wide.eq(sub_wide)]
            with m.Case(AluOp.ADD):
                m.d.comb += [arith.eq(1), arith_wide.eq(add_wide)]
            with m.Case(AluOp.NEG):
                m.d.comb += [arith.eq(1), arith_wide.eq(neg_wide)]

        result_raw = Signal(width)
        with m.If(arith):
            m.d.comb += result_raw.eq(arith_wide[:width])
        with m.Else():
            m.d.comb += result_raw.eq(bitwise)

        max_value = (1 << (width - 1)) - 1
        min_value = -(1 << (width - 1))
        sat_positive = arith_wide > Const(max_value, signed(width + 1))
        sat_negative = arith_wide < Const(min_value, signed(width + 1))

        saturated = Signal(width)
        with m.If(sat_positive):
            m.d.comb += saturated.eq(Const(max_value, width))
        with m.Elif(sat_negative):
            m.d.comb += saturated.eq(Const(1 << (width - 1), width))
        with m.Else():
            m.d.comb += saturated.eq(arith_wide[:width])

        result = Signal(width)
        saturated_now = Signal()
        with m.If(self.i_saturate & arith):
            m.d.comb += [result.eq(saturated), saturated_now.eq(sat_positive | sat_negative)]
        with m.Else():
            m.d.comb += result.eq(result_raw)

        head = Signal(1, init=0)
        tail = Signal(1, init=0)
        count = Signal(range(self.DEPTH + 1), init=0)

        result_mem = [Signal(signed(width), init=0) for _ in range(self.DEPTH)]
        sat_mem = [Signal(1, init=0) for _ in range(self.DEPTH)]
        tag_mem = [Signal(tag_width, init=0) for _ in range(self.DEPTH)]

        m.d.comb += [
            self.i_ready.eq(count != self.DEPTH),
            self.o_valid.eq(count != 0),
            self.o_result.eq(Mux(head, result_mem[1], result_mem[0])),
            self.o_sat.eq(Mux(head, sat_mem[1], sat_mem[0])),
            self.o_tag.eq(Mux(head, tag_mem[1], tag_mem[0])),
        ]

        in_fire = self.i_valid & self.i_ready
        out_fire = self.o_valid & self.o_ready

        with m.If(in_fire):
            with m.If(tail):
                m.d.sync += [
                    result_mem[1].eq(result),
                    sat_mem[1].eq(saturated_now),
                    tag_mem[1].eq(self.i_tag),
                ]
            with m.Else():
                m.d.sync += [
                    result_mem[0].eq(result),
                    sat_mem[0].eq(saturated_now),
                    tag_mem[0].eq(self.i_tag),
                ]
            m.d.sync += tail.eq(~tail)

        with m.If(out_fire):
            m.d.sync += head.eq(~head)

        with m.If(in_fire & ~out_fire):
            m.d.sync += count.eq(count + 1)
        with m.Elif(~in_fire & out_fire):
            m.d.sync += count.eq(count - 1)

        return m


def _signed(raw, width):
    raw &= (1 << width) - 1
    if raw & (1 << (width - 1)):
        return raw - (1 << width)
    return raw


def alu_reference(width, op, a, b, saturate):
    """Return ``(result, sat)`` for one instruction.

    ``result`` is a Python signed integer in the range of a ``width``-bit
    two's complement value.  This function mirrors the RTL and is used by the
    verification flow as an independent oracle.
    """

    if op not in tuple(int(member.value) for member in AluOp):
        raise ValueError(f"unknown ALU operation {op!r}")
    if width < 1:
        raise ValueError("width must be positive")

    op = AluOp(op)
    mask = (1 << width) - 1
    a_raw = a & mask
    b_raw = b & mask

    if op == AluOp.OR:
        return _signed(a_raw | b_raw, width), 0
    if op == AluOp.AND:
        return _signed(a_raw & b_raw, width), 0
    if op == AluOp.XOR:
        return _signed(a_raw ^ b_raw, width), 0

    a_signed = _signed(a_raw, width)
    b_signed = _signed(b_raw, width)
    if op == AluOp.ADD:
        exact = a_signed + b_signed
    elif op == AluOp.SUB:
        exact = a_signed - b_signed
    else:  # NEG
        exact = -a_signed

    max_value = (1 << (width - 1)) - 1
    min_value = -(1 << (width - 1))
    if saturate:
        if exact > max_value:
            return max_value, 1
        if exact < min_value:
            return min_value, 1
    return _signed(exact & mask, width), 0
