#
# This file is part of LiteEth.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litex.gen import *
from litex.gen.sim import *

from liteeth.common import *
from liteeth.mac.gap import LiteEthMACGap


class PipelinedPHY(LiteXModule):
    """Test PHY with a registered `depth`-deep valid pipeline and optional ready backpressure.

    ``line_valid`` follows an accepted sink word ``depth`` cycles later, modelling the on-pin
    transmit indicator the gap must be measured against.
    """
    def __init__(self, dw, depth=0, stall_every=0):
        self.sink       = stream.Endpoint(eth_phy_description(dw))
        self.line_valid = Signal()
        modulus = max(stall_every, 1)
        cyc     = Signal(max=max(modulus, 2))
        ready   = Signal(reset=1)
        pattern = [(stall_every == 0 or c != 0) for c in range(modulus)]
        self.comb += [
            ready.eq(Array(pattern)[cyc]),
            self.sink.ready.eq(ready),
        ]
        self.sync += If(cyc == modulus - 1, cyc.eq(0)).Else(cyc.eq(cyc + 1))
        stage = self.sink.valid & self.sink.ready
        for _ in range(depth):
            delayed = Signal()
            self.sync += delayed.eq(stage)
            stage = delayed
        self.comb += self.line_valid.eq(stage)


def run_gap(dut, phy, frame_lengths, sim_cycles=8000):
    top = LiteXModule()
    top.gap, top.phy = dut, phy
    top.comb += dut.source.connect(phy.sink)

    line_valid, idle, draining, gap_count = [], [], [], []

    def generator():
        for length in frame_lengths:
            for i in range(length):
                yield dut.sink.valid.eq(1)
                yield dut.sink.last.eq(i == length - 1)
                yield dut.sink.be.eq(1)
                yield
                while not (yield dut.sink.ready):
                    yield
            yield dut.sink.valid.eq(0)
            yield dut.sink.last.eq(0)

    def monitor():
        for _ in range(sim_cycles):
            line_valid.append((yield phy.line_valid))
            idle.append((yield dut.idle))
            draining.append((yield dut.draining))
            gap_count.append((yield dut.gap))
            yield

    run_simulation(top, [generator(), monitor()])
    return line_valid, idle, draining, gap_count


def low_runs(trace):
    text = "".join(str(int(v)) for v in trace).strip("0")
    return [len(seg) for seg in text.split("1") if seg]


class TestMACGap(unittest.TestCase):
    def check_gap_cycles(self, cycles):
        gap_cycles = Signal(max=32, reset=cycles)
        phy        = PipelinedPHY(8, depth=0)
        dut        = LiteEthMACGap(dw=8, cycles=gap_cycles)
        line, idle, draining, gap_count = run_gap(dut, phy, [1, 1])

        # With no PHY pipeline the physical low time is exactly the configured gap.
        self.assertTrue(all(run == cycles for run in low_runs(line)), low_runs(line))
        # The bounded diagnostic only counts genuine idle cycles, never drain cycles.
        self.assertEqual(max(gap_count), cycles)
        # No drain is defined for a zero-depth PHY, so the draining flag never asserts.
        self.assertEqual(max(draining), 0)
        self.assertEqual(max(idle), 1)

    def test_dynamic_gap_cycles(self):
        for cycles in [1, 3, 12, 24]:
            with self.subTest(cycles=cycles):
                self.check_gap_cycles(cycles)

    def test_physical_gap_excludes_drain(self):
        # A two-cycle PHY pipeline keeps the line busy after the last source handshake. The
        # enforced genuine idle must still equal the configured gap and the physical spacing must
        # never drop below it.
        gap_cycles = 24
        for depth in (1, 2, 4):
            with self.subTest(depth=depth):
                phy = PipelinedPHY(8, depth=depth)
                dut = LiteEthMACGap(dw=8, cycles=gap_cycles, drain=depth)
                line, idle, draining, gap_count = run_gap(dut, phy, [2, 4, 8])
                ifg = [run for run in low_runs(line) if run >= gap_cycles]
                self.assertTrue(ifg and min(ifg) >= gap_cycles, (depth, low_runs(line)))
                self.assertEqual(max(gap_count), gap_cycles - depth)
                # The drain boundary is reported only while the pipeline is genuinely busy.
                self.assertEqual(max(draining), 1)

    def test_backpressure_does_not_consume_gap(self):
        # Repeated short frames with an intermittently stalled PHY must keep every inter-frame gap
        # at or above the configured minimum, regardless of how often the source is held off.
        gap_cycles = 12
        for stall in (2, 3, 5):
            with self.subTest(stall=stall):
                phy = PipelinedPHY(8, depth=2, stall_every=stall)
                dut = LiteEthMACGap(dw=8, cycles=gap_cycles, drain=2)
                line, _, _, gap_count = run_gap(dut, phy, [1, 1, 2, 1], sim_cycles=12000)
                ifg = [run for run in low_runs(line) if run >= gap_cycles]
                self.assertEqual(len(ifg), 3)
                self.assertTrue(all(run >= gap_cycles for run in ifg), ifg)
                self.assertEqual(max(gap_count), gap_cycles - 2)

    def test_widths(self):
        for dw, default_cycles in [(8, 12), (32, 3)]:
            with self.subTest(dw=dw):
                phy = PipelinedPHY(dw, depth=1)
                dut = LiteEthMACGap(dw, drain=1)
                line, _, draining, gap_count = run_gap(dut, phy, [4, 4])
                ifg = [run for run in low_runs(line) if run >= default_cycles]
                self.assertTrue(ifg and min(ifg) >= default_cycles)
                self.assertEqual(max(gap_count), default_cycles - 1)
                self.assertEqual(max(draining), 1)

    def test_deep_drain_does_not_underflow(self):
        # When the PHY pipeline is deeper than the gap window, the idle count clamps to one cycle
        # instead of underflowing, the FSM still terminates, and the physical spacing stays valid.
        gap_cycles, depth = 4, 8
        phy = PipelinedPHY(8, depth=depth)
        dut = LiteEthMACGap(dw=8, cycles=gap_cycles, drain=depth)
        line, idle, draining, gap_count = run_gap(dut, phy, [2, 2], sim_cycles=4000)
        self.assertEqual(max(gap_count), 1)
        self.assertEqual(max(draining), 1)
        self.assertEqual(max(idle), 1)
        self.assertTrue(all(run >= 1 for run in low_runs(line)))

    def test_dynamic_deep_drain_clamps(self):
        # Same guarantee with runtime Signal values, where the subtraction would otherwise underflow.
        gap_cycles = Signal(max=16, reset=4)
        drain      = Signal(max=16, reset=8)
        phy = PipelinedPHY(8, depth=8)
        dut = LiteEthMACGap(dw=8, cycles=gap_cycles, drain=drain)
        line, _, _, gap_count = run_gap(dut, phy, [2, 2], sim_cycles=4000)
        self.assertEqual(max(gap_count), 1)
        self.assertTrue(all(run >= 1 for run in low_runs(line)))


if __name__ == "__main__":
    unittest.main()
