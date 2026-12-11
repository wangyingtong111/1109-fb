from amaranth import *
from amaranth.lib import wiring
from amaranth.lib.wiring import In, Out

from ..isa import Funct3


__all__ = ["Multiplier", "DummyMultiplier"]


class Multiplier(wiring.Component):
    d_op:     In(3)
    d_ready:  In(1)

    x_src1:   In(32)
    x_src2:   In(32)
    x_valid:  In(1)
    x_ready:  In(1)

    m_ready:  In(1)

    w_result: Out(32)
    # Pulses high for one cycle each time a result is written back, independent
    # of the data value. Together with x_launch/x_reuse it lets an observer
    # count genuine retirements even when consecutive halves are numerically
    # identical.
    w_retire: Out(1)

    # Observability hooks. ``x_launch`` is high exactly on the cycles on which a
    # real multiply is started (the 33x33 array is fed new operands); ``x_reuse``
    # is high when an instruction instead reuses the product cached by the
    # preceding high-half instruction. For every accepted multiply exactly one of
    # them is high, so the true retire/launch counts stay distinguishable even
    # when the two halves happen to hold the same numeric value.
    x_launch: Out(1)
    x_reuse:  Out(1)

    def elaborate(self, platform):
        m = Module()

        d_low = Signal()
        d_src1_signed = Signal()
        d_src2_signed = Signal()

        m.d.comb += [
            d_low.eq(self.d_op == Funct3.MUL),
            d_src1_signed.eq((self.d_op == Funct3.MULH) | (self.d_op == Funct3.MULHSU)),
            d_src2_signed.eq(self.d_op == Funct3.MULH)
        ]

        x_low = Signal()
        x_src1_signed = Signal()
        x_src2_signed = Signal()

        with m.If(self.d_ready):
            m.d.sync += [
                x_low.eq(d_low),
                x_src1_signed.eq(d_src1_signed),
                x_src2_signed.eq(d_src2_signed),
            ]

        # Single-entry product reuse cache. A high-half instruction (mulh,
        # mulhsu, mulhu) computes the full 66-bit product of its two operands.
        # The very next low-half instruction (mul) that reads the same operands
        # can reuse that product instead of starting another multiply: the low
        # half of a product never depends on the sign classification, while the
        # high half already committed keeps the signed/unsigned semantics of the
        # instruction that produced it.
        cache_valid = Signal()
        cache_src1  = Signal(32)
        cache_src2  = Signal(32)
        cache_prod  = Signal(signed(66))

        x_match = Signal()
        m.d.comb += x_match.eq(cache_valid &
                               (self.x_src1 == cache_src1) &
                               (self.x_src2 == cache_src2))

        # Only an in-order, adjacent high-half/low-half pair reading identical
        # sources is eligible. Because matching is done on the actual operand
        # values seen in X, any source overwrite by an earlier result (a hazard
        # resolved through stalling/forwarding), a reordered request or a
        # mismatched sign classification simply fails to match and falls back to
        # an independent multiply.
        x_reuse = Signal()
        m.d.comb += x_reuse.eq(self.x_valid & self.x_ready & x_low & x_match)

        x_launch = Signal()
        m.d.comb += x_launch.eq(self.x_valid & self.x_ready & ~x_reuse)
        m.d.comb += [
            self.x_reuse.eq(x_reuse),
            self.x_launch.eq(x_launch),
        ]

        x_src1 = Signal(signed(33))
        x_src2 = Signal(signed(33))
        x_prod = Signal(signed(66))

        m.d.comb += [
            x_src1.eq(Cat(self.x_src1, x_src1_signed & self.x_src1[31])),
            x_src2.eq(Cat(self.x_src2, x_src2_signed & self.x_src2[31])),
            x_prod.eq(x_src1 * x_src2),
        ]

        m_low   = Signal()
        m_valid = Signal()
        m_prod  = Signal(signed(66))

        with m.If(self.x_ready):
            m.d.sync += [
                m_low.eq(x_low),
                m_valid.eq(self.x_valid),
                # On a reuse the multiplier array is not started; the result
                # mux below selects the cached product instead.
                m_prod.eq(Mux(x_reuse, cache_prod, x_prod)),
            ]

        # Maintain the reuse cache only at the X->M boundary, i.e. for
        # instructions the pipeline actually accepted. A high-half instruction
        # installs its product; a low-half instruction that consumed the entry
        # drops it; any other accepted multiply (an unmatched mul or a second
        # high half with different sign semantics) invalidates the stale entry.
        with m.If(self.x_valid & self.x_ready):
            with m.If(~x_low):
                m.d.sync += [
                    cache_valid.eq(1),
                    cache_src1.eq(self.x_src1),
                    cache_src2.eq(self.x_src2),
                    cache_prod.eq(x_prod),
                ]
            with m.Else():
                m.d.sync += cache_valid.eq(0)

        m_result = Signal(32)

        with m.If(m_low):
            m.d.comb += m_result.eq(m_prod[:32])
        with m.Else():
            m.d.comb += m_result.eq(m_prod[32:])

        # m_valid travels with the payload through X->M, so it is stable while
        # m_result is written back. The retirement pulse is a one-cycle strobe:
        # it is set only on an actual M->W transfer of an accepted multiply and
        # clears itself the next cycle, so back-to-back retirements and pipeline
        # bubbles are each counted exactly once.
        with m.If(self.m_ready):
            m.d.sync += [
                self.w_result.eq(m_result),
                self.w_retire.eq(m_valid),
            ]
        with m.Else():
            m.d.sync += self.w_retire.eq(0)

        return m


class DummyMultiplier(wiring.Component):
    d_op:     In(3)
    d_ready:  In(1)

    x_src1:   In(32)
    x_src2:   In(32)
    x_valid:  In(1)
    x_ready:  In(1)

    m_ready:  In(1)

    w_result: Out(32)
    w_retire: Out(1)

    # The RVFI dummy model never performs a real multiply, so it never starts a
    # product nor reuses one. The ports are kept for signature compatibility.
    x_launch: Out(1)
    x_reuse:  Out(1)

    def elaborate(self, platform):
        m = Module()

        x_op = Signal.like(self.d_op)

        with m.If(self.x_ready):
            m.d.sync += x_op.eq(self.d_op)

        x_result = Signal.like(self.w_result)
        m_result = Signal.like(self.w_result)
        m_valid  = Signal()

        with m.Switch(x_op):
            # As per the RVFI specification (§ "Alternative Arithmetic Operations").
            # https://github.com/SymbioticEDA/riscv-formal/blob/master/docs/rvfi.md
            with m.Case(Funct3.MUL):
                m.d.comb += x_result.eq((self.x_src1 + self.x_src2) ^ C(0x5876063e))
            with m.Case(Funct3.MULH):
                m.d.comb += x_result.eq((self.x_src1 + self.x_src2) ^ C(0xf6583fb7))
            with m.Case(Funct3.MULHSU):
                m.d.comb += x_result.eq((self.x_src1 - self.x_src2) ^ C(0xecfbe137))
            with m.Case(Funct3.MULHU):
                m.d.comb += x_result.eq((self.x_src1 + self.x_src2) ^ C(0x949ce5e8))

        with m.If(self.x_ready):
            m.d.sync += [
                m_result.eq(x_result),
                m_valid.eq(self.x_valid),
            ]
        with m.If(self.m_ready):
            m.d.sync += [
                self.w_result.eq(m_result),
                self.w_retire.eq(m_valid),
            ]
        with m.Else():
            m.d.sync += self.w_retire.eq(0)

        m.d.comb += [
            self.x_launch.eq(0),
            self.x_reuse.eq(0),
        ]

        return m
