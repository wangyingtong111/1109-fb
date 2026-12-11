import unittest

from amaranth import *
from amaranth.sim import *

from minerva.units.multiplier import Multiplier
from minerva.isa import Funct3


def test_op(funct3, src1, src2, result):
    def test(self):
        sim = Simulator(self.dut)

        async def testbench(ctx):
            ctx.set(self.dut.d_op, funct3)
            ctx.set(self.dut.d_ready, 1)
            await ctx.tick()
            ctx.set(self.dut.x_src1, src1)
            ctx.set(self.dut.x_src2, src2)
            ctx.set(self.dut.x_valid, 1)
            ctx.set(self.dut.x_ready, 1)
            await ctx.tick()
            ctx.set(self.dut.m_ready, 1)
            await ctx.tick()
            await ctx.tick()
            self.assertEqual(ctx.get(self.dut.w_result), result)

        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        with sim.write_vcd(vcd_file="dump.vcd"):
            sim.run()

    return test


class MultiplierTestCase(unittest.TestCase):
    def setUp(self):
        self.dut = Multiplier()

    # Test cases are taken from the riscv-compliance testbench:
    # https://github.com/riscv/riscv-compliance/tree/master/riscv-test-suite/rv32im

    # MUL ----------------------------------------------------------------------------

    test_mul_0     = test_op(Funct3.MUL,    0x00000000, 0x00000000, result=0x00000000)
    test_mul_1     = test_op(Funct3.MUL,    0x00000000, 0x00000001, result=0x00000000)
    test_mul_2     = test_op(Funct3.MUL,    0x00000000, 0xffffffff, result=0x00000000)
    test_mul_3     = test_op(Funct3.MUL,    0x00000000, 0x7fffffff, result=0x00000000)
    test_mul_4     = test_op(Funct3.MUL,    0x00000000, 0x80000000, result=0x00000000)

    test_mul_5     = test_op(Funct3.MUL,    0x00000001, 0x00000000, result=0x00000000)
    test_mul_6     = test_op(Funct3.MUL,    0x00000001, 0x00000001, result=0x00000001)
    test_mul_7     = test_op(Funct3.MUL,    0x00000001, 0xffffffff, result=0xffffffff)
    test_mul_8     = test_op(Funct3.MUL,    0x00000001, 0x7fffffff, result=0x7fffffff)
    test_mul_9     = test_op(Funct3.MUL,    0x00000001, 0x80000000, result=0x80000000)

    test_mul_10    = test_op(Funct3.MUL,    0xffffffff, 0x00000000, result=0x00000000)
    test_mul_11    = test_op(Funct3.MUL,    0xffffffff, 0x00000001, result=0xffffffff)
    test_mul_12    = test_op(Funct3.MUL,    0xffffffff, 0xffffffff, result=0x00000001)
    test_mul_13    = test_op(Funct3.MUL,    0xffffffff, 0x7fffffff, result=0x80000001)
    test_mul_14    = test_op(Funct3.MUL,    0xffffffff, 0x80000000, result=0x80000000)

    test_mul_15    = test_op(Funct3.MUL,    0x7fffffff, 0x00000000, result=0x00000000)
    test_mul_16    = test_op(Funct3.MUL,    0x7fffffff, 0x00000001, result=0x7fffffff)
    test_mul_17    = test_op(Funct3.MUL,    0x7fffffff, 0xffffffff, result=0x80000001)
    test_mul_18    = test_op(Funct3.MUL,    0x7fffffff, 0x7fffffff, result=0x00000001)
    test_mul_19    = test_op(Funct3.MUL,    0x7fffffff, 0x80000000, result=0x80000000)

    test_mul_20    = test_op(Funct3.MUL,    0x80000000, 0x00000000, result=0x00000000)
    test_mul_21    = test_op(Funct3.MUL,    0x80000000, 0x00000001, result=0x80000000)
    test_mul_22    = test_op(Funct3.MUL,    0x80000000, 0xffffffff, result=0x80000000)
    test_mul_23    = test_op(Funct3.MUL,    0x80000000, 0x7fffffff, result=0x80000000)
    test_mul_24    = test_op(Funct3.MUL,    0x80000000, 0x80000000, result=0x00000000)

    # MULH ---------------------------------------------------------------------------

    test_mulh_0    = test_op(Funct3.MULH,   0x00000000, 0x00000000, result=0x00000000)
    test_mulh_1    = test_op(Funct3.MULH,   0x00000000, 0x00000001, result=0x00000000)
    test_mulh_2    = test_op(Funct3.MULH,   0x00000000, 0xffffffff, result=0x00000000)
    test_mulh_3    = test_op(Funct3.MULH,   0x00000000, 0x7fffffff, result=0x00000000)
    test_mulh_4    = test_op(Funct3.MULH,   0x00000000, 0x80000000, result=0x00000000)

    test_mulh_5    = test_op(Funct3.MULH,   0x00000001, 0x00000000, result=0x00000000)
    test_mulh_6    = test_op(Funct3.MULH,   0x00000001, 0x00000001, result=0x00000000)
    test_mulh_7    = test_op(Funct3.MULH,   0x00000001, 0xffffffff, result=0xffffffff)
    test_mulh_8    = test_op(Funct3.MULH,   0x00000001, 0x7fffffff, result=0x00000000)
    test_mulh_9    = test_op(Funct3.MULH,   0x00000001, 0x80000000, result=0xffffffff)

    test_mulh_10   = test_op(Funct3.MULH,   0xffffffff, 0x00000000, result=0x00000000)
    test_mulh_11   = test_op(Funct3.MULH,   0xffffffff, 0x00000001, result=0xffffffff)
    test_mulh_12   = test_op(Funct3.MULH,   0xffffffff, 0xffffffff, result=0x00000000)
    test_mulh_13   = test_op(Funct3.MULH,   0xffffffff, 0x7fffffff, result=0xffffffff)
    test_mulh_14   = test_op(Funct3.MULH,   0xffffffff, 0x80000000, result=0x00000000)

    test_mulh_15   = test_op(Funct3.MULH,   0x7fffffff, 0x00000000, result=0x00000000)
    test_mulh_16   = test_op(Funct3.MULH,   0x7fffffff, 0x00000001, result=0x00000000)
    test_mulh_17   = test_op(Funct3.MULH,   0x7fffffff, 0xffffffff, result=0xffffffff)
    test_mulh_18   = test_op(Funct3.MULH,   0x7fffffff, 0x7fffffff, result=0x3fffffff)
    test_mulh_19   = test_op(Funct3.MULH,   0x7fffffff, 0x80000000, result=0xc0000000)

    test_mulh_20   = test_op(Funct3.MULH,   0x80000000, 0x00000000, result=0x00000000)
    test_mulh_21   = test_op(Funct3.MULH,   0x80000000, 0x00000001, result=0xffffffff)
    test_mulh_22   = test_op(Funct3.MULH,   0x80000000, 0xffffffff, result=0x00000000)
    test_mulh_23   = test_op(Funct3.MULH,   0x80000000, 0x7fffffff, result=0xc0000000)
    test_mulh_24   = test_op(Funct3.MULH,   0x80000000, 0x80000000, result=0x40000000)

    # MULHSU -------------------------------------------------------------------------

    test_mulhsu_0  = test_op(Funct3.MULHSU, 0x00000000, 0x00000000, result=0x00000000)
    test_mulhsu_1  = test_op(Funct3.MULHSU, 0x00000000, 0x00000001, result=0x00000000)
    test_mulhsu_2  = test_op(Funct3.MULHSU, 0x00000000, 0xffffffff, result=0x00000000)
    test_mulhsu_3  = test_op(Funct3.MULHSU, 0x00000000, 0x7fffffff, result=0x00000000)
    test_mulhsu_4  = test_op(Funct3.MULHSU, 0x00000000, 0x80000000, result=0x00000000)

    test_mulhsu_5  = test_op(Funct3.MULHSU, 0x00000001, 0x00000000, result=0x00000000)
    test_mulhsu_6  = test_op(Funct3.MULHSU, 0x00000001, 0x00000001, result=0x00000000)
    test_mulhsu_7  = test_op(Funct3.MULHSU, 0x00000001, 0xffffffff, result=0x00000000)
    test_mulhsu_8  = test_op(Funct3.MULHSU, 0x00000001, 0x7fffffff, result=0x00000000)
    test_mulhsu_9  = test_op(Funct3.MULHSU, 0x00000001, 0x80000000, result=0x00000000)

    test_mulhsu_10 = test_op(Funct3.MULHSU, 0xffffffff, 0x00000000, result=0x00000000)
    test_mulhsu_11 = test_op(Funct3.MULHSU, 0xffffffff, 0x00000001, result=0xffffffff)
    test_mulhsu_12 = test_op(Funct3.MULHSU, 0xffffffff, 0xffffffff, result=0xffffffff)
    test_mulhsu_13 = test_op(Funct3.MULHSU, 0xffffffff, 0x7fffffff, result=0xffffffff)
    test_mulhsu_14 = test_op(Funct3.MULHSU, 0xffffffff, 0x80000000, result=0xffffffff)

    test_mulhsu_15 = test_op(Funct3.MULHSU, 0x7fffffff, 0x00000000, result=0x00000000)
    test_mulhsu_16 = test_op(Funct3.MULHSU, 0x7fffffff, 0x00000001, result=0x00000000)
    test_mulhsu_17 = test_op(Funct3.MULHSU, 0x7fffffff, 0xffffffff, result=0x7ffffffe)
    test_mulhsu_18 = test_op(Funct3.MULHSU, 0x7fffffff, 0x7fffffff, result=0x3fffffff)
    test_mulhsu_19 = test_op(Funct3.MULHSU, 0x7fffffff, 0x80000000, result=0x3fffffff)

    test_mulhsu_20 = test_op(Funct3.MULHSU, 0x80000000, 0x00000000, result=0x00000000)
    test_mulhsu_21 = test_op(Funct3.MULHSU, 0x80000000, 0x00000001, result=0xffffffff)
    test_mulhsu_22 = test_op(Funct3.MULHSU, 0x80000000, 0xffffffff, result=0x80000000)
    test_mulhsu_23 = test_op(Funct3.MULHSU, 0x80000000, 0x7fffffff, result=0xc0000000)
    test_mulhsu_24 = test_op(Funct3.MULHSU, 0x80000000, 0x80000000, result=0xc0000000)

    # MULHU --------------------------------------------------------------------------

    test_mulhu_0   = test_op(Funct3.MULHU,  0x00000000, 0x00000000, result=0x00000000)
    test_mulhu_1   = test_op(Funct3.MULHU,  0x00000000, 0x00000001, result=0x00000000)
    test_mulhu_2   = test_op(Funct3.MULHU,  0x00000000, 0xffffffff, result=0x00000000)
    test_mulhu_3   = test_op(Funct3.MULHU,  0x00000000, 0x7fffffff, result=0x00000000)
    test_mulhu_4   = test_op(Funct3.MULHU,  0x00000000, 0x80000000, result=0x00000000)

    test_mulhu_5   = test_op(Funct3.MULHU,  0x00000001, 0x00000000, result=0x00000000)
    test_mulhu_6   = test_op(Funct3.MULHU,  0x00000001, 0x00000001, result=0x00000000)
    test_mulhu_7   = test_op(Funct3.MULHU,  0x00000001, 0xffffffff, result=0x00000000)
    test_mulhu_8   = test_op(Funct3.MULHU,  0x00000001, 0x7fffffff, result=0x00000000)
    test_mulhu_9   = test_op(Funct3.MULHU,  0x00000001, 0x80000000, result=0x00000000)

    test_mulhu_10  = test_op(Funct3.MULHU,  0xffffffff, 0x00000000, result=0x00000000)
    test_mulhu_11  = test_op(Funct3.MULHU,  0xffffffff, 0x00000001, result=0x00000000)
    test_mulhu_12  = test_op(Funct3.MULHU,  0xffffffff, 0xffffffff, result=0xfffffffe)
    test_mulhu_13  = test_op(Funct3.MULHU,  0xffffffff, 0x7fffffff, result=0x7ffffffe)
    test_mulhu_14  = test_op(Funct3.MULHU,  0xffffffff, 0x80000000, result=0x7fffffff)

    test_mulhu_15  = test_op(Funct3.MULHU,  0x7fffffff, 0x00000000, result=0x00000000)
    test_mulhu_16  = test_op(Funct3.MULHU,  0x7fffffff, 0x00000001, result=0x00000000)
    test_mulhu_17  = test_op(Funct3.MULHU,  0x7fffffff, 0xffffffff, result=0x7ffffffe)
    test_mulhu_18  = test_op(Funct3.MULHU,  0x7fffffff, 0x7fffffff, result=0x3fffffff)
    test_mulhu_19  = test_op(Funct3.MULHU,  0x7fffffff, 0x80000000, result=0x3fffffff)

    test_mulhu_20  = test_op(Funct3.MULHU,  0x80000000, 0x00000000, result=0x00000000)
    test_mulhu_21  = test_op(Funct3.MULHU,  0x80000000, 0x00000001, result=0x00000000)
    test_mulhu_22  = test_op(Funct3.MULHU,  0x80000000, 0xffffffff, result=0x7fffffff)
    test_mulhu_23  = test_op(Funct3.MULHU,  0x80000000, 0x7fffffff, result=0x3fffffff)
    test_mulhu_24  = test_op(Funct3.MULHU,  0x80000000, 0x80000000, result=0x40000000)


# ---------------------------------------------------------------------------
# High-half/low-half product reuse
# ---------------------------------------------------------------------------
#
# The multiplier keeps one full-width product in a reuse cache. An adjacent
# high-half instruction (mulh/mulhsu/mulhu) followed by a low-half instruction
# (mul) reading identical operands starts only one real multiply: the low half
# reuses the cached product. Every instruction still retires its own result in
# order. The tests below observe the two hooks ``x_launch`` / ``x_reuse`` to
# tell a genuine multiply start from a cache hit even when the two halves hold
# the same numeric value.

MASK = 2**32 - 1


def _sext(value):
    value &= MASK
    return value - 2**32 if value >> 31 else value


def _reference(op, a, b):
    """Architectural result of each RV32M multiply, as an unsigned 32-bit word."""
    if op == Funct3.MUL:
        return (a * b) & MASK
    if op == Funct3.MULHU:
        return ((a * b) >> 32) & MASK
    if op == Funct3.MULH:
        return ((_sext(a) * _sext(b)) >> 32) & MASK
    if op == Funct3.MULHSU:
        return ((_sext(a) * b) >> 32) & MASK
    raise ValueError(op)


class MultiplierReuseTestCase(unittest.TestCase):
    def setUp(self):
        self.dut = Multiplier()

    def _simulate(self, program, *, stall_cycles=(), flush_cycles=(), drain=12):
        """Drive ``program`` through D/X like the pipeline does.

        Each program item is ``(op, src1, src2)`` plus an optional ``gap`` (the
        number of bubbles inserted before the instruction reaches X). ``d_op``
        is presented one cycle ahead of the X operands, exactly mirroring the
        real D->X handoff. Returns ``(retired, events)`` where ``retired`` is the
        ordered sequence of retired 32-bit words and ``events`` is the ordered
        sequence of ``"launch"`` / ``"reuse"`` markers produced at the X->M
        boundary.
        """
        dut = self.dut
        events  = []
        retired = []

        # Build the per-X-cycle schedule; ``None`` means a bubble (x_valid low),
        # used to model gaps/flushes. Index 0 is a leading bubble so the D-stage
        # opcode can be driven one cycle ahead of every X-stage operand pair.
        x_schedule = [None]
        for item in program:
            op, a, b = item[0], item[1], item[2]
            gap = item[3] if len(item) > 3 else 0
            x_schedule.extend([None] * gap)
            x_schedule.append((op, a, b))
        x_schedule.extend([None] * drain)
        total_cycles = len(x_schedule) + len(stall_cycles) + 2

        async def testbench(ctx):
            ctx.set(dut.d_ready, 1)
            ctx.set(dut.m_ready, 1)

            # ``index`` points at the schedule entry currently in X. While X is
            # stalled it is held (operands and valid frozen) and the index does
            # not advance, exactly as the in-order pipeline behaves.
            index = 0
            for cycle in range(total_cycles):
                stalled = cycle in stall_cycles
                ctx.set(dut.x_ready, 0 if stalled else 1)

                cur = x_schedule[index] if index < len(x_schedule) else None
                nxt = x_schedule[index + 1] if index + 1 < len(x_schedule) else None
                ctx.set(dut.d_op,
                        nxt[0] if nxt is not None else Funct3.MUL)

                if cur is None or cycle in flush_cycles:
                    # A bubble, or a request killed before acceptance: operands
                    # are presented but x_valid stays low.
                    ctx.set(dut.x_valid, 0)
                    ctx.set(dut.x_src1, 0)
                    ctx.set(dut.x_src2, 0)
                else:
                    _, a, b = cur
                    ctx.set(dut.x_valid, 1)
                    ctx.set(dut.x_src1, a)
                    ctx.set(dut.x_src2, b)

                # Count only requests actually accepted at the X->M boundary.
                if ctx.get(dut.x_valid) and ctx.get(dut.x_ready):
                    events.append("reuse" if ctx.get(dut.x_reuse) else "launch")

                await ctx.tick()

                # Advance the held X entry only once the handoff completes.
                if not stalled:
                    index += 1

                # w_retire and w_result update on the same clock edge, so they
                # are read together here. The pulse is independent of the data
                # value and therefore distinguishes two identical retirements.
                if ctx.get(dut.w_retire):
                    retired.append(ctx.get(dut.w_result))

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        with sim.write_vcd(vcd_file="dump.vcd"):
            sim.run()

        return retired, events

    def _check(self, program, expected_reuses):
        retired, events = self._simulate(program)

        expected_results = [_reference(op, a, b) for op, a, b, *_ in program]
        self.assertEqual(retired[-len(expected_results):], expected_results)

        accepted = sum(1 for e in events if e in ("launch", "reuse"))
        self.assertEqual(accepted, len(program))
        self.assertEqual(events.count("reuse"), expected_reuses)
        self.assertEqual(events.count("launch"), len(program) - expected_reuses)

    def test_adjacent_high_low_pair_shares_one_product(self):
        for high_op in (Funct3.MULH, Funct3.MULHSU, Funct3.MULHU):
            with self.subTest(high_op=high_op):
                # Fresh DUT per subtest so the reuse cache starts empty.
                self.setUp()
                a, b = 0x80000000, 0x7fffffff
                self._check([
                    (high_op, a, b),      # starts the product, caches it
                    (Funct3.MUL, a, b),   # low half reuses the cached product
                ], expected_reuses=1)

    def test_three_different_high_halves_then_low(self):
        # Same inputs, all four read patterns: only the adjacent low half right
        # after a high half can reuse.
        a, b = 0xffffffff, 0x7fffffff
        self._check([
            (Funct3.MULH,   a, b),
            (Funct3.MULHSU, a, b),  # different sign class -> new product
            (Funct3.MULHU,  a, b),  # different sign class -> new product
            (Funct3.MUL,    a, b),  # adjacent to MULHU, same sources -> reuse
        ], expected_reuses=1)

    def test_low_after_high_with_different_operands_launches(self):
        # Source overwritten between the two requests: values differ, no pair.
        self._check([
            (Funct3.MULH, 6, 7),
            (Funct3.MUL,  6, 9),
        ], expected_reuses=0)

    def test_low_then_high_is_not_a_pair(self):
        # Reverse order never reuses; both start their own product.
        a, b = 123, 456
        self._check([
            (Funct3.MUL,  a, b),
            (Funct3.MULH, a, b),
        ], expected_reuses=0)

    def test_two_low_halves_share_nothing(self):
        a, b = 5, 11
        self._check([
            (Funct3.MUL, a, b),
            (Funct3.MUL, a, b),
        ], expected_reuses=0)

    def test_intervening_instruction_breaks_pair(self):
        # An unrelated, architecturally accepted multiply sitting between the
        # two halves makes them non-adjacent: it invalidates the cached entry, so
        # the later low half starts its own product. (A pure pipeline bubble does
        # not retire anything and therefore cannot break an in-order pair.)
        a, b = 9, 4
        self._check([
            (Funct3.MULH,  a, b),
            (Funct3.MULHU, 2, 3),   # intervening accepted multiply
            (Funct3.MUL,   a, b),
        ], expected_reuses=0)

    def test_bubble_between_halves_keeps_pair(self):
        # A stall/bubble that retires no instruction leaves the cached product
        # intact, so the pair still shares one product once it reaches X.
        a, b = 9, 4
        self._check([
            (Funct3.MULH, a, b),
            (Funct3.MUL,  a, b, 1),  # one-cycle bubble before reaching X
        ], expected_reuses=1)

    def test_consecutive_pairs_halve_launch_count(self):
        a, b, c, d = 3, 5, 7, 11
        self._check([
            (Funct3.MULH,  a, b),
            (Funct3.MUL,   a, b),   # reuse
            (Funct3.MULHU, c, d),
            (Funct3.MUL,   c, d),   # reuse
        ], expected_reuses=2)

    def test_cache_entry_is_consumed_once(self):
        # After the low half consumes the cached product, the entry is dropped:
        # a third, otherwise identical low-half instruction cannot reuse it and
        # must start its own multiply.
        a, b = 8, 9
        self._check([
            (Funct3.MULH, a, b),
            (Funct3.MUL,  a, b),   # reuse
            (Funct3.MUL,  a, b),   # cache gone -> fresh launch
        ], expected_reuses=1)

    def test_equal_halves_still_count_two_retirements(self):
        # When the high and low halves happen to be numerically identical, the
        # hooks still reveal one launch and one reuse, i.e. two real retirements
        # backed by a single product.
        a, b = 1, 0
        high = _reference(Funct3.MULH, a, b)
        low  = _reference(Funct3.MUL, a, b)
        self.assertEqual(high, low)
        retired, events = self._simulate([
            (Funct3.MULH, a, b),
            (Funct3.MUL,  a, b),
        ])
        self.assertEqual(events, ["launch", "reuse"])
        self.assertEqual(retired[-2:], [low, low])

    def test_flushed_request_does_not_pollute_cache(self):
        # The low-half request is killed (x_valid low) before acceptance. It
        # must not consume the cache, and a later valid low half still pairs
        # normally; the flushed request produces neither launch nor reuse.
        a, b = 13, 17
        program = [
            (Funct3.MULH, a, b),      # X cycle 1
            (Funct3.MUL,  a, b),      # X cycle 2: flushed
            (Funct3.MUL,  a, b, 1),   # after a bubble: valid low half in X
        ]
        retired, events = self._simulate(program, flush_cycles={2})
        self.assertEqual(events, ["launch", "reuse"])
        self.assertEqual(retired[-2:], [_reference(Funct3.MULH, a, b),
                                        _reference(Funct3.MUL, a, b)])

    def test_stall_freezes_pending_request_and_preserves_pair(self):
        # Stall X while the low-half request is present. The cache stays intact
        # across the frozen cycles, and the request reuses once finally accepted;
        # no fixed latency is added to the non-paired path.
        a, b = 21, 2
        program = [
            (Funct3.MULH, a, b),      # X cycle 1
            (Funct3.MUL,  a, b),      # X cycle 2, X->M stalled that cycle
        ]
        retired, events = self._simulate(program, stall_cycles={2})
        # While stalled the request is not accepted, so no event is recorded on
        # that cycle; acceptance (and the reuse) happen the following cycle.
        self.assertEqual(events, ["launch", "reuse"])
        self.assertEqual(retired[-2:], [_reference(Funct3.MULH, a, b),
                                        _reference(Funct3.MUL, a, b)])

    def test_forwarded_operands_pair_on_actual_values(self):
        # The unit matches on the values it observes in X, not register names.
        # Two architecturally different sources carrying the same value still
        # form a pair, while the same register carrying a changed value does not.
        same = 0x12345678
        self._check([
            (Funct3.MULH, same, same),
            (Funct3.MUL,  same, same),
        ], expected_reuses=1)
        self.setUp()
        self._check([
            (Funct3.MULH, same, same),
            (Funct3.MUL,  same, same + 1),
        ], expected_reuses=0)
