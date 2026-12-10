import unittest
import warnings
import gc

from amaranth.sim import Simulator, Period

from phase_detect import PhaseDetector, PhaseReason


def _decode(dut, raw):
    sign_bit = 1 << (dut.phase_width - 1)
    phase_field = raw & ((1 << dut.phase_width) - 1)
    phase = (phase_field ^ sign_bit) - sign_bit
    reason = PhaseReason((raw >> dut.phase_width) & ((1 << dut.reason_width) - 1))
    return phase, reason


class PhaseDetectorTestBase(unittest.TestCase):
    max_phase = 4
    fifo_depth = 4
    vcd_path = None

    def setUp(self):
        self.dut = PhaseDetector(
            max_phase=self.max_phase, fifo_depth=self.fifo_depth
        )
        self.reports = []

    def fresh_dut(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.dut = None
            gc.collect()
            self.setUp()

    async def _pulse_both(self, ctx):
        dut = self.dut
        ctx.set(dut.ref_in, 1)
        ctx.set(dut.fb_in, 1)
        await ctx.tick()
        ctx.set(dut.ref_in, 0)
        ctx.set(dut.fb_in, 0)
        await ctx.tick()

    async def drive_levels(self, ctx, ref, fb):
        ctx.set(self.dut.ref_in, ref)
        ctx.set(self.dut.fb_in, fb)
        await ctx.tick()

    async def edge_sequence(self, ctx, entries):
        # Each entry is the input level held for one sampling period, given as
        # (ref, fb). A rising edge on a line appears in the cycle its level
        # goes high, so two consecutive high entries on different lines place
        # their rising edges in adjacent sampling cycles.
        ctx.set(self.dut.ref_in, 0)
        ctx.set(self.dut.fb_in, 0)
        await ctx.tick()
        for ref, fb in entries:
            await self.drive_levels(ctx, ref, fb)
        await self.drive_levels(ctx, 0, 0)

    def run_bench(self, stimulus):
        dut = self.dut

        async def testbench(ctx):
            ctx.set(dut.max_phase, self.max_phase)
            await ctx.tick()
            await stimulus(ctx)
            await ctx.tick()
            self.reports = await self._drain_async(ctx)

        sim = Simulator(dut)
        sim.add_clock(Period(us=1))
        sim.add_testbench(testbench)
        if self.vcd_path:
            with sim.write_vcd(self.vcd_path):
                sim.run()
        else:
            sim.run()

    async def _drain_async(self, ctx):
        dut = self.dut
        results = []
        for _ in range(self.fifo_depth + 2):
            if not ctx.get(dut.r_rdy):
                break
            results.append(_decode(dut, ctx.get(dut.r_data)))
            ctx.set(dut.r_en, 1)
            await ctx.tick()
            ctx.set(dut.r_en, 0)
        return results

    async def pulse(self, ctx, signal):
        if signal is self.dut.ref_in:
            await self.drive_levels(ctx, 1, 0)
            await self.drive_levels(ctx, 0, 0)
        else:
            await self.drive_levels(ctx, 0, 1)
            await self.drive_levels(ctx, 0, 0)

    async def idle(self, ctx, cycles):
        for _ in range(cycles):
            await ctx.tick()

    def assertReport(self, index, phase, reason):
        self.assertLess(index, len(self.reports), "missing report")
        self.assertEqual(
            self.reports[index], (phase, reason),
            f"report {index}: got {self.reports[index]}",
        )


class ThreeOrderingsTest(PhaseDetectorTestBase):
    def test_same_cycle_coincident(self):
        async def stim(ctx):
            await self._pulse_both(ctx)

        self.run_bench(stim)
        self.assertEqual(len(self.reports), 1)
        self.assertReport(0, 0, PhaseReason.COINCIDENT)

    def test_forward_then_reverse_are_distinct(self):
        async def forward(ctx):
            await self.edge_sequence(ctx, [(1, 0), (0, 0), (0, 1)])

        async def reverse(ctx):
            await self.edge_sequence(ctx, [(0, 1), (0, 0), (1, 0)])

        self.run_bench(forward)
        self.assertEqual(self.reports, [(2, PhaseReason.FORWARD)])
        self.fresh_dut()
        self.run_bench(reverse)
        self.assertEqual(self.reports, [(-2, PhaseReason.REVERSE)])

    def test_adjacent_cycle_alternation(self):
        async def stim(ctx):
            # Edges alternate between lines on adjacent sampling cycles:
            # ref->fb is a forward pair, then fb->ref is a reverse pair.
            await self.edge_sequence(ctx, [
                (1, 0), (0, 1), (1, 0),
            ])

        self.run_bench(stim)
        self.assertEqual(
            self.reports,
            [(1, PhaseReason.FORWARD), (-1, PhaseReason.REVERSE)],
        )

    def test_limit_boundary_is_still_valid(self):
        async def stim(ctx):
            # Phase equals the number of sampling periods between the rising
            # edges; place the feedback exactly ``max_phase`` periods later.
            entries = [(1, 0)] + [(0, 0)] * (self.max_phase - 1) + [(0, 1)]
            await self.edge_sequence(ctx, entries)

        self.run_bench(stim)
        self.assertEqual(
            self.reports, [(self.max_phase, PhaseReason.FORWARD)]
        )


class TimeoutTest(PhaseDetectorTestBase):
    def test_missing_feedback_then_normal_pair(self):
        async def stim(ctx):
            dut = self.dut
            await self.pulse(ctx, dut.ref_in)
            # No feedback: wait long enough for the pending edge to expire.
            await self.idle(ctx, self.max_phase + 2)
            # A fresh, perfectly valid pair must still be accepted.
            await self._pulse_both(ctx)

        self.run_bench(stim)
        self.assertEqual(len(self.reports), 2)
        self.assertReport(0, self.max_phase + 1, PhaseReason.MISSING_FEEDBACK)
        self.assertReport(1, 0, PhaseReason.COINCIDENT)

    def test_late_edge_is_not_reattached(self):
        async def stim(ctx):
            dut = self.dut
            await self.pulse(ctx, dut.ref_in)
            # Feedback comes too late: the reference must time out first and
            # the late feedback opens its own (reverse) transaction.
            await self.idle(ctx, self.max_phase + 1)
            await self.pulse(ctx, dut.fb_in)
            await self.idle(ctx, self.max_phase + 2)

        self.run_bench(stim)
        reasons = [reason for _, reason in self.reports]
        self.assertIn(PhaseReason.MISSING_FEEDBACK, reasons)
        self.assertIn(PhaseReason.MISSING_REFERENCE, reasons)
        self.assertEqual(reasons[0], PhaseReason.MISSING_FEEDBACK)
        self.assertEqual(reasons[1], PhaseReason.MISSING_REFERENCE)

    def test_missing_side_then_reverse_match_keeps_both(self):
        async def stim(ctx):
            # Reference with no feedback expires first, then a clean reverse
            # pair (feedback first, reference one period later) is accepted.
            entries = (
                [(1, 0)]
                + [(0, 0)] * (self.max_phase + 2)
                + [(0, 1), (1, 0)]
            )
            await self.edge_sequence(ctx, entries)

        self.run_bench(stim)
        self.assertEqual(len(self.reports), 2)
        self.assertReport(0, self.max_phase + 1, PhaseReason.MISSING_FEEDBACK)
        self.assertReport(1, -1, PhaseReason.REVERSE)


class BufferingTest(PhaseDetectorTestBase):
    def test_unread_reports_are_retained(self):
        async def stim(ctx):
            dut = self.dut
            # Two transactions spaced by identical intervals; the detector
            # must keep pairing while software never reads.
            await self._pulse_both(ctx)
            await self._pulse_both(ctx)
            await self.idle(ctx, 3)

        self.run_bench(stim)
        self.assertEqual(
            self.reports,
            [(0, PhaseReason.COINCIDENT), (0, PhaseReason.COINCIDENT)],
        )

    def test_equal_intervals_are_not_coalesced(self):
        # Re-run the identical-gap transaction three times on fresh detectors.
        # Equal spacing must keep yielding the same distinct report rather
        # than collapsing into a single remembered result.
        for _ in range(3):
            async def stim(ctx):
                await self.edge_sequence(ctx, [(1, 0), (0, 1)])

            self.fresh_dut()
            self.run_bench(stim)
            self.assertEqual(self.reports, [(1, PhaseReason.FORWARD)])

    def test_overflow_is_flagged_and_detection_continues(self):
        async def stim(ctx):
            dut = self.dut
            # Fill the small buffer without reading, then one more report.
            for _ in range(self.fifo_depth + 1):
                await self._pulse_both(ctx)

        async def bench(ctx):
            dut = self.dut
            ctx.set(dut.max_phase, self.max_phase)
            await ctx.tick()
            await stim(ctx)
            await ctx.tick()
            self.assertTrue(ctx.get(dut.overflow))
            self.reports = await self._drain_async(ctx)

        sim = Simulator(self.dut)
        sim.add_clock(Period(us=1))
        sim.add_testbench(bench)
        sim.run()
        self.assertEqual(len(self.reports), self.fifo_depth)
        self.assertTrue(all(r is PhaseReason.COINCIDENT for _, r in self.reports))

    def test_no_extra_wait_for_sustained_pairs(self):
        async def stim(ctx):
            dut = self.dut
            # Every completing edge produces a report in that same cycle; the
            # FIFO must accept back-to-back pushes without idle cycles.
            for _ in range(self.fifo_depth):
                await self._pulse_both(ctx)

        self.run_bench(stim)
        self.assertEqual(len(self.reports), self.fifo_depth)

    def test_phase_and_reason_are_retained_together_when_unread(self):
        async def stim(ctx):
            # Distinct conclusions buffered while software never reads; each
            # entry keeps its phase and reason paired, in arrival order.
            await self.edge_sequence(ctx, [(1, 1), (0, 0)])
            await self.edge_sequence(ctx, [(0, 0), (0, 0)])
            await self.edge_sequence(ctx, [(1, 0), (0, 1)])

        self.run_bench(stim)
        self.assertEqual(
            self.reports,
            [
                (0, PhaseReason.COINCIDENT),
                (1, PhaseReason.FORWARD),
            ],
        )

    def test_overflow_flag_is_cleared_by_strobe(self):
        async def bench(ctx):
            dut = self.dut
            ctx.set(dut.max_phase, self.max_phase)
            await ctx.tick()
            for _ in range(self.fifo_depth + 1):
                await self._pulse_both(ctx)
            self.assertTrue(ctx.get(dut.overflow))
            ctx.set(dut.overflow_clr, 1)
            await ctx.tick()
            ctx.set(dut.overflow_clr, 0)
            self.assertFalse(ctx.get(dut.overflow))

        sim = Simulator(self.dut)
        sim.add_clock(Period(us=1))
        sim.add_testbench(bench)
        sim.run()


if __name__ == "__main__":
    unittest.main()

