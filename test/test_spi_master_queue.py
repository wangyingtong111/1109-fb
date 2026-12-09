#
# This file is part of LiteSPI
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *
from migen.sim import run_simulation

from litespi import LiteSPI
from litespi.core.master import LiteSPIMaster
from litespi.phy.generic_sdr import LiteSPISDRPHYCore


class _TwoChipPads:
    def __init__(self):
        self.cs_n = Signal(2, reset=0b11)
        self.clk  = Signal()
        self.mosi = Signal()
        self.miso = Signal()


class _MasterQueueDUT(Module):
    def __init__(self, tx_depth=2, rx_depth=2, use_crossbar=False):
        self.pads = _TwoChipPads()
        self.submodules.phy = LiteSPISDRPHYCore(
            pads            = self.pads,
            flash           = None,
            device          = None,
            clock_domain    = "sys",
            default_divisor = 16,
            cs_delay        = 0,
        )
        if use_crossbar:
            self.submodules.spi = LiteSPI(
                phy                 = self.phy,
                clock_domain        = "sys",
                with_mmap           = False,
                with_master        = True,
                with_csr            = False,
                master_tx_fifo_depth = tx_depth,
                master_rx_fifo_depth = rx_depth,
            )
            self.master = self.spi.master
        else:
            self.submodules.master = LiteSPIMaster(
                cs_width        = 2,
                tx_fifo_depth   = tx_depth,
                rx_fifo_depth   = rx_depth,
            )
            self.comb += [
                self.master.source.connect(self.phy.sink),
                self.phy.source.connect(self.master.sink),
                self.phy.cs.eq(self.master.cs),
            ]


class TestSPIMasterQueue(unittest.TestCase):
    def test_queued_transfers_keep_their_own_cs_and_config(self):
        dut      = _MasterQueueDUT()
        events   = []
        cs_trace = []

        def monitor():
            yield "passive"
            cycle = 0
            while True:
                cs_trace.append((cycle, (yield dut.pads.cs_n)))
                if (yield dut.phy.sink.valid) and (yield dut.phy.sink.ready):
                    events.append({
                        "cycle": cycle,
                        "cs":    (yield dut.phy.sink.cs),
                        "data":  (yield dut.phy.sink.data),
                        "len":   (yield dut.phy.sink.len),
                        "width": (yield dut.phy.sink.width),
                        "mask":  (yield dut.phy.sink.mask),
                        "clk":   (yield dut.phy.sink.clk_div),
                    })
                cycle += 1
                yield

        def generator():
            for _ in range(5):
                yield

            yield from dut.master._cs.write(0b01)
            yield from dut.master._phyconfig.write(8 | (1 << 8) | (1 << 16))
            yield from dut.master._rxtx.write(0x12)

            # The first entry is still queued/starting when software retargets CS and enqueues
            # the second, wider transfer.
            yield from dut.master._cs.write(0b10)
            yield from dut.master._phyconfig.write(16 | (1 << 8) | (1 << 16))
            yield from dut.master._rxtx.write(0x3456)

            for _ in range(4000):
                if (yield dut.master.rx_fifo.fifo.level) == 2:
                    break
                yield
            else:
                self.fail(f"timed out waiting for two responses; events={events}")

            rx_cs_0 = yield dut.master._status.fields.rx_cs
            data_0  = yield from dut.master._rxtx.read()
            yield
            rx_cs_1 = yield dut.master._status.fields.rx_cs
            data_1  = yield from dut.master._rxtx.read()
            yield

            self.assertEqual(rx_cs_0, 0b01)
            self.assertEqual(rx_cs_1, 0b10)
            self.assertEqual(len(events), 2)
            self.assertEqual(events[0]["cs"], 0b01)
            self.assertEqual(events[0]["len"], 8)
            self.assertEqual(events[0]["width"], 1)
            self.assertEqual(events[0]["mask"], 0x01)
            self.assertEqual(events[1]["cs"], 0b10)
            self.assertEqual(events[1]["len"], 16)
            self.assertEqual(events[1]["width"], 1)
            self.assertEqual(events[1]["mask"], 0x01)

            cs_values = [value for _, value in cs_trace]
            first_cs0 = cs_values.index(0b10) if 0b10 in cs_values else -1
            first_cs1 = cs_values.index(0b01) if 0b01 in cs_values else -1
            self.assertGreaterEqual(first_cs0, 0)
            self.assertGreater(first_cs1, first_cs0)

            # The target change has an explicit released boundary after the first transfer ends.
            second_active_cycle = next(
                cycle for cycle, value in cs_trace
                if value == 0b01 and cycle > events[0]["cycle"]
            )
            first_active_last_cycle = max(
                cycle for cycle, value in cs_trace
                if value == 0b10 and cycle < second_active_cycle
            )
            between = [
                value for cycle, value in cs_trace
                if first_active_last_cycle < cycle < second_active_cycle
            ]
            self.assertIn(0b11, between)

        run_simulation(dut, [generator(), monitor()])

    def test_through_litespi_crossbar(self):
        dut    = _MasterQueueDUT(use_crossbar=True)
        events = []

        def monitor():
            yield "passive"
            while True:
                if (yield dut.phy.sink.valid) and (yield dut.phy.sink.ready):
                    events.append((
                        (yield dut.phy.sink.cs),
                        (yield dut.phy.sink.len),
                        (yield dut.phy.sink.width),
                    ))
                yield

        def generator():
            for _ in range(5):
                yield
            yield from dut.master._cs.write(0b01)
            yield from dut.master._phyconfig.write(8 | (1 << 8) | (1 << 16))
            yield from dut.master._rxtx.write(0x12)
            yield from dut.master._cs.write(0b10)
            yield from dut.master._phyconfig.write(16 | (1 << 8) | (1 << 16))
            yield from dut.master._rxtx.write(0x3456)

            for _ in range(4000):
                if (yield dut.master.rx_fifo.fifo.level) == 2:
                    break
                yield
            else:
                self.fail(f"timed out through crossbar; events={events}")

            rx_cs_0 = yield dut.master._status.fields.rx_cs
            yield from dut.master._rxtx.read()
            yield
            rx_cs_1 = yield dut.master._status.fields.rx_cs
            yield from dut.master._rxtx.read()
            yield

            self.assertEqual(rx_cs_0, 0b01)
            self.assertEqual(rx_cs_1, 0b10)
            self.assertEqual(events, [(0b01, 8, 1), (0b10, 16, 1)])

        run_simulation(dut, [generator(), monitor()])

    def test_tx_queue_snapshots_settings_and_respects_depth(self):
        dut = LiteSPIMaster(cs_width=2, tx_fifo_depth=2, rx_fifo_depth=2)

        def generator():
            yield from dut._cs.write(0b01)
            yield from dut._phyconfig.write(8 | (1 << 8) | (1 << 16))
            yield from dut._clk_divisor.write(3)
            yield from dut._rxtx.write(0x11)

            yield from dut._cs.write(0b10)
            yield from dut._phyconfig.write(16 | (1 << 8) | (1 << 16))
            yield from dut._clk_divisor.write(7)
            yield from dut._rxtx.write(0x22)
            yield

            self.assertEqual((yield dut.tx_fifo.fifo.level), 2)
            self.assertEqual((yield dut._status.fields.tx_ready), 0)
            # The FIFO head is the first admitted descriptor, not the current CSR values.
            self.assertEqual((yield dut.source.cs), 0b01)
            self.assertEqual((yield dut.source.len), 8)
            self.assertEqual((yield dut.source.width), 1)
            self.assertEqual((yield dut.source.mask), 0x01)
            self.assertEqual((yield dut.source.clk_div), 3)
            self.assertEqual((yield dut.source.data), 0x11)

            # A third admission is dropped at the configured depth.
            yield from dut._rxtx.write(0x33)
            yield
            self.assertEqual((yield dut.tx_fifo.fifo.level), 2)

            # Updating the live control registers cannot rewrite the queued first entry.
            yield from dut._cs.write(0b10)
            yield from dut._phyconfig.write(32 | (2 << 8) | (0x0f << 16))
            yield from dut._clk_divisor.write(9)
            yield
            self.assertEqual((yield dut.source.cs), 0b01)
            self.assertEqual((yield dut.source.len), 8)
            self.assertEqual((yield dut.source.width), 1)
            self.assertEqual((yield dut.source.mask), 0x01)
            self.assertEqual((yield dut.source.clk_div), 3)

            # Let the downstream consume the first entry; the stored second descriptor follows.
            yield dut.source.ready.eq(1)
            yield
            yield dut.source.ready.eq(0)
            yield
            self.assertEqual((yield dut.source.cs), 0b10)
            self.assertEqual((yield dut.source.len), 16)
            self.assertEqual((yield dut.source.width), 1)
            self.assertEqual((yield dut.source.mask), 0x01)
            self.assertEqual((yield dut.source.clk_div), 7)
            self.assertEqual((yield dut.source.data), 0x22)

        run_simulation(dut, generator())

    def test_same_chip_adjacent_transfers_keep_continuous_cs(self):
        dut      = _MasterQueueDUT()
        events   = []
        cs_trace = []

        def monitor():
            yield "passive"
            cycle = 0
            while True:
                cs_trace.append((cycle, (yield dut.pads.cs_n)))
                if (yield dut.phy.sink.valid) and (yield dut.phy.sink.ready):
                    events.append(cycle)
                cycle += 1
                yield

        def generator():
            for _ in range(5):
                yield
            yield from dut.master._cs.write(0b01)
            for data in [0x11, 0x22]:
                yield from dut.master._phyconfig.write(8 | (1 << 8) | (1 << 16))
                yield from dut.master._rxtx.write(data)

            for _ in range(4000):
                if (yield dut.master.rx_fifo.fifo.level) == 2:
                    break
                yield
            else:
                self.fail("timed out waiting for two same-chip responses")

            self.assertEqual(len(events), 2)
            end_cycle = len(cs_trace) - 1
            between = [value for cycle, value in cs_trace
                       if events[0] <= cycle <= end_cycle]
            self.assertIn(0b10, between)
            self.assertNotIn(0b11, between)

            yield from dut.master._rxtx.read()
            yield from dut.master._rxtx.read()
            yield from dut.master._cs.write(0)

        run_simulation(dut, [generator(), monitor()])


if __name__ == "__main__":
    unittest.main()
