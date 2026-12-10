#
# This file is part of LiteSPI.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *
from migen.sim import run_simulation

from litespi.observer import LiteSPIObservationFIFO


LAYOUT = [("data", 8)]
DEPTH  = 4


class _ObserverDUT(Module):
    def __init__(self):
        self.submodules.fifo = LiteSPIObservationFIFO(LAYOUT, DEPTH)


class TestLiteSPIObservationFIFO(unittest.TestCase):
    def test_write_side_is_always_ready(self):
        dut = _ObserverDUT()

        def generator():
            yield dut.fifo.sink.valid.eq(1)
            for _ in range(DEPTH + 4):
                yield
                # The observed channel must never be back-pressured.
                self.assertEqual((yield dut.fifo.sink.ready), 1)

        run_simulation(dut, generator())

    def test_back_to_back_and_identical_records_are_counted(self):
        dut = _ObserverDUT()
        values = [0x55, 0x55, 0x55, 0x2a]

        def generator():
            for value in values:
                yield dut.fifo.sink.valid.eq(1)
                yield dut.fifo.sink.data.eq(value)
                yield
            yield dut.fifo.sink.valid.eq(0)
            yield
            self.assertEqual((yield dut.fifo.level), len(values))
            self.assertEqual((yield dut.fifo.overflow), 0)

            read_back = []
            yield dut.fifo.source.ready.eq(1)
            for _ in range(len(values)):
                yield
                read_back.append((yield dut.fifo.source.data))
            yield dut.fifo.source.ready.eq(0)
            yield
            self.assertEqual(read_back, values)
            self.assertEqual((yield dut.fifo.level), 0)

        run_simulation(dut, generator())

    def test_slow_reader_does_not_add_main_channel_drops(self):
        dut = _ObserverDUT()

        def generator():
            # Fill exactly to capacity without exceeding it.
            for value in range(DEPTH):
                yield dut.fifo.sink.valid.eq(1)
                yield dut.fifo.sink.data.eq(value)
                yield
            yield dut.fifo.sink.valid.eq(0)
            yield
            self.assertEqual((yield dut.fifo.level), DEPTH)
            self.assertEqual((yield dut.fifo.overflow), 0)

            # Drain slowly (one record every few cycles): no overflow is ever raised.
            read_back = []
            for expected in range(DEPTH):
                yield dut.fifo.source.ready.eq(1)
                yield
                read_back.append((yield dut.fifo.source.data))
                yield dut.fifo.source.ready.eq(0)
                for _ in range(3):
                    yield
                self.assertEqual((yield dut.fifo.overflow), 0)
            self.assertEqual(read_back, list(range(DEPTH)))

        run_simulation(dut, generator())

    def test_overflow_is_flagged_deterministically_and_clears(self):
        dut = _ObserverDUT()
        written = list(range(DEPTH + 3))

        def generator():
            for value in written:
                yield dut.fifo.sink.valid.eq(1)
                yield dut.fifo.sink.data.eq(value)
                yield
            yield dut.fifo.sink.valid.eq(0)
            yield
            # Capacity is bounded; the excess produced a sticky overflow flag.
            self.assertEqual((yield dut.fifo.level), DEPTH)
            self.assertEqual((yield dut.fifo.overflow), 1)

            # The retained records are the first DEPTH writes, in order.
            read_back = []
            yield dut.fifo.source.ready.eq(1)
            for _ in range(DEPTH):
                yield
                read_back.append((yield dut.fifo.source.data))
            yield dut.fifo.source.ready.eq(0)
            self.assertEqual(read_back, written[:DEPTH])

            # The flag stays sticky until explicitly cleared.
            yield
            self.assertEqual((yield dut.fifo.overflow), 1)
            yield dut.fifo.overflow_clear.eq(1)
            yield
            yield dut.fifo.overflow_clear.eq(0)
            yield
            self.assertEqual((yield dut.fifo.overflow), 0)

        run_simulation(dut, generator())

    def test_simultaneous_read_and_write_at_full_capacity_does_not_overflow(self):
        dut = _ObserverDUT()

        def generator():
            for value in range(DEPTH):
                yield dut.fifo.sink.valid.eq(1)
                yield dut.fifo.sink.data.eq(value)
                yield
            yield dut.fifo.sink.valid.eq(0)
            yield
            self.assertEqual((yield dut.fifo.level), DEPTH)

            # One record leaves in the same cycle a new one arrives: level stays at capacity.
            yield dut.fifo.sink.valid.eq(1)
            yield dut.fifo.sink.data.eq(0x77)
            yield dut.fifo.source.ready.eq(1)
            yield
            yield dut.fifo.sink.valid.eq(0)
            yield dut.fifo.source.ready.eq(0)
            yield
            self.assertEqual((yield dut.fifo.overflow), 0)
            self.assertEqual((yield dut.fifo.level), DEPTH)

        run_simulation(dut, generator())


if __name__ == "__main__":
    unittest.main()
