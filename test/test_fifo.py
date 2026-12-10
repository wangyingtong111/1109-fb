#
# This file is part of LiteDRAM.
#
# Copyright (c) 2019-2021 Florent Kermarrec <florent@enjoy-digital.fr>
# Copyright (c) 2020 Antmicro <www.antmicro.com>
# SPDX-License-Identifier: BSD-2-Clause

import unittest
import random

from migen import *

from litex.gen.fhdl import verilog
from litex.soc.interconnect.stream import *

from litedram.common import LiteDRAMNativeWritePort
from litedram.common import LiteDRAMNativeReadPort
from litedram.frontend.fifo import LiteDRAMFIFO, _LiteDRAMFIFOCtrl
from litedram.frontend.fifo import _LiteDRAMFIFOWriter, _LiteDRAMFIFOReader

from test.common import *


class FIFODUT(Module):
    def __init__(self, base, depth, data_width=8, address_width=32, with_bypass=False,
        data_width_ratio=4):
        port_data_width = data_width if not with_bypass else data_width_ratio*data_width
        self.write_port = LiteDRAMNativeWritePort(address_width=32, data_width=port_data_width)
        self.read_port  = LiteDRAMNativeReadPort(address_width=32,  data_width=port_data_width)
        self.submodules.fifo = LiteDRAMFIFO(
            data_width = data_width,
            base       = base,
            depth      = depth,
            write_port = self.write_port,
            read_port  = self.read_port,
            with_bypass = with_bypass
        )

        margin = 8
        self.memory = DRAMMemory(port_data_width, base + depth + margin)

    def write(self, data):
        yield self.fifo.sink.valid.eq(1)
        yield self.fifo.sink.data.eq(data)
        yield
        while not (yield self.fifo.sink.ready):
            yield
        yield self.fifo.sink.valid.eq(0)

    def read(self):
        while not (yield self.fifo.source.valid):
            yield
        yield self.fifo.source.ready.eq(1)
        data = (yield self.fifo.source.data)
        yield
        yield self.fifo.source.ready.eq(0)
        yield
        return data


class DelayedNativeMemory:
    """Native memory model with independent command and data timing.

    Write commands are accepted immediately while write-data handshakes can be delayed for more
    than twenty cycles. Read responses can likewise be delayed to keep a read slot busy.
    """
    def __init__(self, width=32, depth=32, write_delay=24, read_delay=2):
        self.width = width
        self.depth = depth
        self.write_delay = write_delay
        self.read_delay = read_delay
        self.mem = [0x5A00 + i for i in range(depth)]
        self.write_addresses = []
        self.read_addresses = []
        self.write_data_events = []
        self.read_data_events = []

    def _write(self, address, data):
        self.mem[address % self.depth] = data & ((1 << self.width) - 1)

    @passive
    def write_command_handler(self, port):
        yield port.cmd.ready.eq(1)
        while True:
            yield
            valid = yield port.cmd.valid
            we = yield port.cmd.we
            if valid and we:
                self.write_addresses.append((yield port.cmd.addr))

    @passive
    def write_data_handler(self, port):
        yield port.wdata.ready.eq(0)
        while True:
            yield port.wdata.ready.eq(0)
            while not (yield port.wdata.valid):
                yield
            data = yield port.wdata.data
            for _ in range(self.write_delay):
                yield
            yield port.wdata.ready.eq(1)
            yield
            address = self.write_addresses.pop(0)
            self._write(address, data)
            self.write_data_events.append((address, data))
            yield port.wdata.ready.eq(0)
            yield

    @passive
    def read_command_handler(self, port):
        yield port.cmd.ready.eq(1)
        while True:
            yield
            valid = yield port.cmd.valid
            we = yield port.cmd.we
            if valid and not we:
                self.read_addresses.append((yield port.cmd.addr))

    @passive
    def read_data_handler(self, port):
        yield port.rdata.valid.eq(0)
        while True:
            yield port.rdata.valid.eq(0)
            if not self.read_addresses:
                yield
                continue
            address = self.read_addresses.pop(0)
            for _ in range(self.read_delay):
                yield
            data = self.mem[address % self.depth]
            yield port.rdata.data.eq(data)
            yield port.rdata.valid.eq(1)
            while not (yield port.rdata.ready):
                yield
            yield
            self.read_data_events.append((address, data))
            yield port.rdata.valid.eq(0)
            yield


class TestFIFO(unittest.TestCase):
    # _LiteDRAMFIFOCtrl ----------------------------------------------------------------------------

    def test_fifo_ctrl_address_changes(self):
        # Verify FIFOCtrl address changes.
        dut = _LiteDRAMFIFOCtrl(base=0, depth=16)

        def main_generator():
            self.assertEqual((yield dut.write_address), 0)
            self.assertEqual((yield dut.read_address), 0)

            # Write address
            yield dut.write.eq(1)
            yield
            # Write_address gets updated 1 cycle later
            for i in range(24 - 1):
                self.assertEqual((yield dut.write_address), i % 16)
                yield
            yield dut.write.eq(0)
            yield
            self.assertEqual((yield dut.write_address), 24 % 16)

            # Read address
            yield dut.read.eq(1)
            yield
            for i in range(24 - 1):
                self.assertEqual((yield dut.read_address), i % 16)
                yield
            yield dut.read.eq(0)
            yield
            self.assertEqual((yield dut.read_address), 24 % 16)

        run_simulation(dut, main_generator())

    def test_fifo_ctrl_level_changes(self):
        # Verify FIFOCtrl level changes.
        dut = _LiteDRAMFIFOCtrl(base=0, depth=16)

        def main_generator():
            self.assertEqual((yield dut.level), 0)

            def check_level_diff(write, read, diff):
                level = (yield dut.level)
                yield dut.write.eq(write)
                yield dut.read.eq(read)
                yield
                yield dut.write.eq(0)
                yield dut.read.eq(0)
                yield
                self.assertEqual((yield dut.level), level + diff)

            check_level_diff(write=1, read=0, diff=+1)
            check_level_diff(write=1, read=0, diff=+1)
            check_level_diff(write=1, read=1, diff=+0)
            check_level_diff(write=1, read=1, diff=+0)
            check_level_diff(write=0, read=1, diff=-1)
            check_level_diff(write=0, read=1, diff=-1)

        run_simulation(dut, main_generator())

    def test_fifo_ctrl_completion_slot_lifecycle(self):
        # Verify separate input-accept, write-complete, read-issue and read-complete progress
        # and that a three-slot ring never exposes a slot before its previous read returned.
        dut = _LiteDRAMFIFOCtrl(base=0, depth=3, track_completion=True)

        def pulse(strobe):
            yield strobe.eq(1)
            yield
            yield strobe.eq(0)
            yield

        def main_generator():
            self.assertEqual((yield dut.write_address), 0)
            self.assertEqual((yield dut.read_address), 0)
            self.assertEqual((yield dut.writable), 1)
            self.assertEqual((yield dut.readable), 0)

            for _ in range(3):
                yield from pulse(dut.write)

            self.assertEqual((yield dut.write_address), 0)
            self.assertEqual((yield dut.level), 3)
            self.assertEqual((yield dut.slot_level), 3)
            self.assertEqual((yield dut.writable), 0)
            self.assertEqual((yield dut.readable), 0)

            yield from pulse(dut.write_complete)
            self.assertEqual((yield dut.write_ready), 1)
            self.assertEqual((yield dut.readable), 1)

            yield from pulse(dut.read)
            self.assertEqual((yield dut.read_address), 1)
            self.assertEqual((yield dut.write_ready), 0)
            self.assertEqual((yield dut.read_in_flight), 1)
            self.assertEqual((yield dut.slot_level), 3)
            self.assertEqual((yield dut.writable), 0)

            yield from pulse(dut.read_complete)
            self.assertEqual((yield dut.read_in_flight), 0)
            self.assertEqual((yield dut.slot_level), 2)
            self.assertEqual((yield dut.writable), 1)

            yield from pulse(dut.write)
            self.assertEqual((yield dut.write_address), 1)
            self.assertEqual((yield dut.slot_level), 3)
            self.assertEqual((yield dut.writable), 0)

            # The two remaining writes can become readable in order while the first read is
            # still counted by the separate read-progress credit.
            yield from pulse(dut.write_complete)
            yield from pulse(dut.write_complete)
            self.assertEqual((yield dut.write_ready), 2)
            self.assertEqual((yield dut.readable), 1)

        run_simulation(dut, main_generator())

    # _LiteDRAMFIFOWriter --------------------------------------------------------------------------

    def fifo_writer_test(self, depth, sequence_len, consume=False):
        class DUT(Module):
            def __init__(self):
                self.port = LiteDRAMNativeWritePort(address_width=32, data_width=32)
                ctrl = _LiteDRAMFIFOCtrl(base=8, depth=depth)
                self.submodules.ctrl = ctrl
                writer = _LiteDRAMFIFOWriter(data_width=32, port=self.port, ctrl=ctrl)
                self.submodules.writer = writer

                self.memory = DRAMMemory(32, 128)
                assert 8 + sequence_len <= len(self.memory.mem)

        write_data = [seed_to_data(i) for i in range(sequence_len)]

        def generator(dut):
            for data in write_data:
                yield dut.writer.sink.valid.eq(1)
                yield dut.writer.sink.data.eq(data)
                yield
                while (yield dut.writer.sink.ready) == 0:
                    yield
                yield dut.writer.sink.valid.eq(0)

                if consume:
                    yield dut.ctrl.read.eq(1)

            for _ in range(16):
                yield

        dut = DUT()
        generators = [
            generator(dut),
            dut.memory.write_handler(dut.port),
            timeout_generator(1500),
        ]
        run_simulation(dut, generators)

        mem_expected = [0] * len(dut.memory.mem)
        for i, data in enumerate(write_data):
            mem_expected[8 + i%depth] = data
        self.assertEqual(dut.memory.mem, mem_expected)

    def test_fifo_writer_sequence(self):
        # Verify simple FIFOWriter sequence.
        self.fifo_writer_test(sequence_len=48, depth=64)

    def test_fifo_writer_stops_when_full(self):
        # Verify FIFOWriter won't continue writing if noone reads the data.
        with self.assertRaises(TimeoutError):
            self.fifo_writer_test(sequence_len=48, depth=32)

    def test_fifo_writer_address_wraps(self):
        # Verify FIFOWriter address wraps.
        self.fifo_writer_test(sequence_len=48, depth=32, consume=True)

    # _LiteDRAMFIFOReader --------------------------------------------------------------------------

    def fifo_reader_test(self, depth, sequence_len, inital_writes=0):
        memory_data = [seed_to_data(i) for i in range(128)]
        read_data   = []

        class DUT(Module):
            def __init__(self):
                self.port = LiteDRAMNativeReadPort(address_width=32, data_width=32)
                ctrl = _LiteDRAMFIFOCtrl(base=8, depth=depth)
                reader = _LiteDRAMFIFOReader(data_width=32, port=self.port, ctrl=ctrl)
                self.submodules.ctrl = ctrl
                self.submodules.reader = reader

                self.memory = DRAMMemory(32, len(memory_data), init=memory_data)
                assert 8 + sequence_len <= len(self.memory.mem)

        def reader(dut):
            # Fake writing to fifo
            yield dut.ctrl.write.eq(1)
            for _ in range(inital_writes):
                yield
            yield dut.ctrl.write.eq(0)
            yield

            for _ in range(sequence_len):
                # Fake single write
                yield dut.ctrl.write.eq(1)
                yield
                yield dut.ctrl.write.eq(0)

                while (yield dut.reader.source.valid) == 0:
                    yield
                read_data.append((yield dut.reader.source.data))
                yield dut.reader.source.ready.eq(1)
                yield
                yield dut.reader.source.ready.eq(0)
                yield

        dut = DUT()
        generators = [
            reader(dut),
            dut.memory.read_handler(dut.port),
            timeout_generator(1500),
        ]
        run_simulation(dut, generators)

        read_data_expected = [memory_data[8 + i%depth] for i in range(sequence_len)]
        self.assertEqual(read_data, read_data_expected)

    def test_fifo_reader_sequence(self):
        # Verify simple FIFOReader sequence.
        self.fifo_reader_test(sequence_len=48, depth=64)

    def test_fifo_reader_address_wraps(self):
        # Verify FIFOReader sequence with address wraps.
        self.fifo_reader_test(sequence_len=48, depth=32)

    # LiteDRAMFIFO ---------------------------------------------------------------------------------

    def fifo_continuous_stream_short_test(self, with_bypass):
        # Verify FIFO operation with continuous writes and reads without wrapping
        @passive
        def generator(dut):
            for i in range(2*64):
                yield from dut.write(10 + i)

        def checker(dut):
            for i in range(64):
                data = (yield from dut.read())
                self.assertEqual(data, 10 + i)

        dut = FIFODUT(base=16, depth=128, with_bypass=with_bypass)
        generators = [
            generator(dut),
            checker(dut),
            dut.memory.write_handler(dut.write_port),
            dut.memory.read_handler(dut.read_port),
            timeout_generator(1500),
        ]
        run_simulation(dut, generators)

    def test_fifo_continuous_stream_short(self):
        self.fifo_continuous_stream_short_test(with_bypass=False)

    def test_fifo_continuous_stream_short_with_bypass(self):
        self.fifo_continuous_stream_short_test(with_bypass=True)

    def fifo_continuous_stream_long_test(self, with_bypass):
        # Verify FIFO operation with continuous writes and reads with wrapping
        @passive
        def generator(dut):
            for i in range(2*64):
                yield from dut.write(10 + i)

        def checker(dut):
            for i in range(64):
                data = (yield from dut.read())
                self.assertEqual(data, 10 + i)

        dut = FIFODUT(base=16, depth=32, with_bypass=with_bypass)
        generators = [
            generator(dut),
            checker(dut),
            dut.memory.write_handler(dut.write_port),
            dut.memory.read_handler(dut.read_port),
            timeout_generator(1500),
        ]
        run_simulation(dut, generators)

    def test_fifo_continuous_stream_long(self):
        self.fifo_continuous_stream_long_test(with_bypass=False)

    def test_fifo_continuous_stream_long_with_bypass(self):
        self.fifo_continuous_stream_long_test(with_bypass=True)

    def fifo_delayed_reader_test(self, with_bypass):
        # Verify FIFO works correctly when reader starts reading only after writer is full
        def generator(dut):
            for i in range(128):
                yield from dut.write(10 + i)

        def checker(dut):
            # Wait until both the internal writer FIFO and our in-memory FIFO are full
            for i in range(256):
                yield
            for i in range(128):
                data = (yield from dut.read())
                self.assertEqual(data, 10 + i)
            for i in range(32):
                yield

        dut = FIFODUT(base=16, depth=32, with_bypass=with_bypass)
        generators = [
            generator(dut),
            checker(dut),
            dut.memory.write_handler(dut.write_port),
            dut.memory.read_handler(dut.read_port),
            timeout_generator(1500),
        ]
        run_simulation(dut, generators)

    def test_fifo_delayed_reader(self):
        self.fifo_delayed_reader_test(with_bypass=False)

    def test_fifo_delayed_reader_with_bypass(self):
        self.fifo_delayed_reader_test(with_bypass=True)

    def fifo_partial_bypass_reader_test(self, N, data_width_ratio=4):
        # Verify FIFO works correctly when reader reads N words through the bypass
        def generator(dut):
            for i in range(64):
                yield from dut.write(10 + i)

        def checker(dut):
            # Read N words through the bypass
            for i in range(N):
                data = (yield from dut.read())
                self.assertEqual(data, 10 + i)

            # Wait until the writer finishes
            for i in range(64):
                yield

            # Read the remaining words
            for i in range(64-N):
                data = (yield from dut.read())
                self.assertEqual(data, 10 + N + i)
            for i in range(16):
                self.assertEqual((yield dut.fifo.source.valid), 0)
                yield

        dut = FIFODUT(
            data_width       = 32,
            data_width_ratio = data_width_ratio,
            base             = 16,
            depth            = 64,
            with_bypass      = True,
        )
        generators = [
            generator(dut),
            checker(dut),
            dut.memory.write_handler(dut.write_port),
            dut.memory.read_handler(dut.read_port),
            timeout_generator(1500),
        ]
        run_simulation(dut, generators)

    def test_fifo_partial_bypass_reader(self):
        for N in range(5):
            self.fifo_partial_bypass_reader_test(N)

    def test_fifo_partial_bypass_reader_ratio_3(self):
        self.fifo_partial_bypass_reader_test(N=1, data_width_ratio=3)

    def test_fifo_bypass_equal_data_widths(self):
        dut = FIFODUT(
            data_width       = 32,
            data_width_ratio = 1,
            base             = 16,
            depth            = 64,
            with_bypass      = True,
        )
        dut.clock_domains.cd_sys = ClockDomain()
        verilog.convert(dut, ios={dut.fifo.sink.valid}, comb_cycle_policy="error")

    def test_fifo_three_slots_delayed_write_wrap(self):
        # The regression from the reported DDR FIFO hazard: native write commands are committed
        # first, but their data is transferred more than twenty cycles later. With three ring
        # slots, wrapping must still return each generation's own data and issue the matching
        # read within two cycles of the write-data completion.
        count = 9
        dut = FIFODUT(base=16, depth=12, data_width=32)
        memory = DelayedNativeMemory(width=32, depth=32, write_delay=24, read_delay=2)
        dut.memory = memory
        ctrl = dut.fifo.dram_fifo.ctrl
        timing_events = []

        @passive
        def timing_monitor():
            cycle = 0
            while True:
                write_complete = bool((yield ctrl.write_complete))
                read_accepted = bool(
                    (yield dut.read_port.cmd.valid) & (yield dut.read_port.cmd.ready)
                )
                read_complete = bool((yield ctrl.read_complete))
                timing_events.append((cycle, write_complete, read_accepted, read_complete))
                cycle += 1
                yield

        def writer():
            for index in range(count):
                yield from dut.write(100 + index)

        results = []

        def reader():
            for _ in range(count):
                results.append((yield from dut.read()))

        run_simulation(dut, [
            writer(),
            reader(),
            timing_monitor(),
            memory.write_command_handler(dut.write_port),
            memory.write_data_handler(dut.write_port),
            memory.read_command_handler(dut.read_port),
            memory.read_data_handler(dut.read_port),
            timeout_generator(3000),
        ])

        expected_data = [100 + index for index in range(count)]
        expected_addresses = [4 + (index % 3) for index in range(count)]
        self.assertEqual(results, expected_data)
        self.assertEqual(
            [address for address, data in memory.write_data_events],
            expected_addresses,
        )
        self.assertEqual(
            [data for address, data in memory.write_data_events],
            expected_data,
        )
        self.assertEqual(
            [address for address, data in memory.read_data_events],
            expected_addresses,
        )
        self.assertEqual(
            [data for address, data in memory.read_data_events],
            expected_data,
        )

        write_cycles = [cycle for cycle, write_done, read_cmd, read_done in timing_events if write_done]
        read_cycles  = [cycle for cycle, write_done, read_cmd, read_done in timing_events if read_cmd]
        self.assertEqual(len(write_cycles), count)
        self.assertEqual(len(read_cycles), count)
        issue_delays = []
        for write_cycle in write_cycles:
            later_reads = [read_cycle for read_cycle in read_cycles if read_cycle >= write_cycle]
            self.assertTrue(later_reads)
            issue_delays.append(later_reads[0] - write_cycle)
        self.assertGreaterEqual(min(issue_delays), 0)
        self.assertLessEqual(max(issue_delays), 2)

    def test_fifo_three_slots_delayed_read_holds_slots(self):
        # A read request that has not returned must keep its physical slot occupied. With fast
        # writes and slow read data, all three slots can be in the read pipeline without the
        # writer wrapping onto a generation whose read is still outstanding.
        count = 9
        dut = FIFODUT(base=16, depth=12, data_width=32)
        memory = DelayedNativeMemory(width=32, depth=32, write_delay=0, read_delay=24)
        dut.memory = memory
        ctrl = dut.fifo.dram_fifo.ctrl
        credits = []

        @passive
        def credit_monitor():
            while True:
                slot_level = yield ctrl.slot_level
                write_ready = yield ctrl.write_ready
                read_in_flight = yield ctrl.read_in_flight
                writable = yield ctrl.writable
                credits.append((
                    slot_level,
                    write_ready,
                    read_in_flight,
                    writable,
                ))
                yield

        def writer():
            for index in range(count):
                yield from dut.write(200 + index)

        results = []

        def reader():
            for _ in range(count):
                results.append((yield from dut.read()))

        run_simulation(dut, [
            writer(),
            reader(),
            credit_monitor(),
            memory.write_command_handler(dut.write_port),
            memory.write_data_handler(dut.write_port),
            memory.read_command_handler(dut.read_port),
            memory.read_data_handler(dut.read_port),
            timeout_generator(5000),
        ])

        self.assertEqual(results, [200 + index for index in range(count)])
        self.assertEqual(
            [data for address, data in memory.read_data_events],
            [200 + index for index in range(count)],
        )
        for slot_level, write_ready, read_in_flight, writable in credits:
            self.assertLessEqual(slot_level, 3)
            self.assertLessEqual(write_ready, 3)
            self.assertLessEqual(read_in_flight, 3)
            if slot_level == 3:
                self.assertEqual(writable, 0)
