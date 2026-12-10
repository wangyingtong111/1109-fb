# amaranth: UnusedElaboratable=no

import unittest

from amaranth import *
from amaranth.sim import Simulator
from amaranth.back import rtlil

from amaranth_soc import wishbone
from amaranth_soc.wishbone.monitor import (
    WriteRecord,
    WishboneWriteMonitor,
    FLAG_PARTIAL,
    FLAG_ALL_IN_WINDOW,
)
from amaranth_soc.wishbone.sram import WishboneSRAM


WINDOW_START = 0x00
WINDOW_END = 0x1A


async def commit_write(ctx, monitor, address, data, select, *, delay=0):
    bus = monitor.bus
    ctx.set(bus.adr, address)
    ctx.set(bus.dat_w, data)
    ctx.set(bus.sel, select)
    ctx.set(bus.cyc, 1)
    ctx.set(bus.stb, 1)
    ctx.set(bus.we, 1)
    ctx.set(bus.ack, 0)

    await ctx.tick()
    for _ in range(delay):
        await ctx.tick()

    ctx.set(bus.ack, 1)
    await ctx.tick()

    ctx.set(bus.ack, 0)
    ctx.set(bus.cyc, 0)
    ctx.set(bus.stb, 0)
    ctx.set(bus.we, 0)
    await ctx.tick()


async def drain_records(ctx, monitor):
    records = []
    while ctx.get(monitor.diag_valid):
        records.append(WriteRecord(
            sequence=ctx.get(monitor.record_sequence),
            address=ctx.get(monitor.record_address),
            data=ctx.get(monitor.record_data),
            select=ctx.get(monitor.record_select),
            inside_mask=ctx.get(monitor.record_inside_mask),
            outside_mask=ctx.get(monitor.record_outside_mask),
            flags=ctx.get(monitor.record_flags),
            granularity=monitor.granularity,
        ))
        ctx.set(monitor.diag_pop, 1)
        await ctx.tick()
        ctx.set(monitor.diag_pop, 0)
    return records


class WishboneWriteMonitorTestCase(unittest.TestCase):
    def test_geometry_and_window_validation(self):
        monitor = WishboneWriteMonitor(
            addr_width=30, data_width=32, granularity=8,
            window_start=0x1000, window_size=0x40, depth=8)
        self.assertIs(monitor.bus, monitor.wb_bus)
        self.assertEqual(monitor.lane_count, 4)
        self.assertEqual(monitor.window_start, 0x1000)
        self.assertEqual(monitor.window_end, 0x1040)
        self.assertEqual(monitor.depth, 8)

        existing = wishbone.Interface(addr_width=12, data_width=16, granularity=8)
        attached = WishboneWriteMonitor(bus=existing, window=(0, 0x100))
        self.assertIs(attached.bus, existing)
        self.assertEqual(attached.addr_width, 12)
        self.assertEqual(attached.data_width, 16)
        self.assertEqual(attached.lane_count, 2)
        self.assertEqual(attached.window_end, 0x100)

        with self.assertRaisesRegex(ValueError, "data_width must be"):
            WishboneWriteMonitor(data_width=12)
        with self.assertRaisesRegex(ValueError, "granularity may not"):
            WishboneWriteMonitor(data_width=16, granularity=32)
        with self.assertRaisesRegex(TypeError, "depth must be"):
            WishboneWriteMonitor(depth=0)
        with self.assertRaisesRegex(ValueError, "window must satisfy"):
            WishboneWriteMonitor(window_start=8, window_end=8)

    def test_rtlil_has_no_latches(self):
        dut = WishboneWriteMonitor(addr_width=30, depth=4)
        rtlil_text = rtlil.convert(dut, ports=[])
        self.assertNotIn("$dlatch", rtlil_text)
        self.assertNotIn("latch", rtlil_text.lower())
        self.assertIn("cell $dff", rtlil_text)

    def test_diagnostic_storage_scales_with_depth_only(self):
        def dff_cell_count(depth, window_end):
            dut = WishboneWriteMonitor(
                addr_width=30, depth=depth, window_start=0, window_end=window_end)
            return rtlil.convert(dut, ports=[]).count("cell $dff")

        self.assertEqual(dff_cell_count(4, 0x100),
                         dff_cell_count(4, 0x100_000))
        self.assertGreater(dff_cell_count(8, 0x100),
                           dff_cell_count(4, 0x100))

    def test_duplicate_bus_hold_is_one_confirmed_record(self):
        dut = WishboneWriteMonitor(
            addr_width=30, window_start=0, window_end=0x100, depth=4)

        async def testbench(ctx):
            ctx.set(dut.bus.adr, 0)
            ctx.set(dut.bus.dat_w, 0x12345678)
            ctx.set(dut.bus.sel, 0b1111)
            ctx.set(dut.bus.cyc, 1)
            ctx.set(dut.bus.stb, 1)
            ctx.set(dut.bus.we, 1)

            await ctx.tick()
            self.assertEqual(ctx.get(dut.pending), 1)
            self.assertEqual(ctx.get(dut.diag_valid), 0)

            # The identical request is presented for two additional beats.
            await ctx.tick()
            await ctx.tick()
            self.assertEqual(ctx.get(dut.request_count), 1)
            self.assertEqual(ctx.get(dut.diag_valid), 0)

            ctx.set(dut.bus.ack, 1)
            await ctx.tick()
            ctx.set(dut.bus.ack, 0)
            await ctx.tick()

            records = await drain_records(ctx, dut)
            self.assertEqual(len(records), 1)
            record = records[0]
            self.assertEqual(record.sequence, 0)
            self.assertEqual(record.address, 0)
            self.assertEqual(record.data, 0x12345678)
            self.assertEqual(record.select, 0b1111)
            self.assertEqual(record.inside_mask, 0b1111)
            self.assertEqual(record.outside_mask, 0)
            self.assertEqual(record.covered_data, 0x12345678)
            self.assertEqual(ctx.get(dut.request_count), 1)
            self.assertEqual(ctx.get(dut.commit_count), 1)
            self.assertEqual(ctx.get(dut.hit_count), 1)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_unselected_low_lanes_are_not_reported(self):
        dut = WishboneWriteMonitor(
            addr_width=30, window_start=0, window_end=0x10, depth=4)

        async def testbench(ctx):
            await commit_write(ctx, dut, address=0, data=0x11223344, select=0b1100)
            self.assertEqual(ctx.get(dut.record_covered_data), 0x11220000)
            records = await drain_records(ctx, dut)

            self.assertEqual(len(records), 1)
            record = records[0]
            self.assertEqual(record.select, 0b1100)
            self.assertEqual(record.inside_mask, 0b1100)
            self.assertEqual(record.outside_mask, 0)
            self.assertEqual(record.covered_data, 0x11220000)
            self.assertEqual(record.byte_mask, 0b1100)
            self.assertTrue(record.flags & FLAG_ALL_IN_WINDOW)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_boundary_word_and_partial_crossing_evidence(self):
        dut = WishboneWriteMonitor(
            addr_width=30, window_start=WINDOW_START, window_end=WINDOW_END, depth=8)

        async def testbench(ctx):
            # adr=6 is the word starting at byte 24. The window ends after
            # bytes 24 and 25, so selects for lanes 2 and 3 are fully outside.
            await commit_write(ctx, dut, address=6, data=0xAABBCCDD, select=0b1100)
            self.assertEqual(ctx.get(dut.diag_valid), 0)
            self.assertEqual(ctx.get(dut.commit_count), 1)
            self.assertEqual(ctx.get(dut.hit_count), 0)

            # The final in-window byte is lane 1 (byte 25).
            await commit_write(ctx, dut, address=6, data=0x0000B500, select=0b0010)
            records = await drain_records(ctx, dut)
            self.assertEqual(len(records), 1)
            last = records[0]
            self.assertEqual(last.sequence, 0)
            self.assertEqual(last.inside_mask, 0b0010)
            self.assertEqual(last.outside_mask, 0)
            self.assertEqual(last.covered_data, 0x0000B500)
            self.assertEqual(last.byte_mask, 0b00000010)

            # One access crosses the boundary and retains both local bytes.
            await commit_write(ctx, dut, address=6, data=0x12345678, select=0b1111)
            records = await drain_records(ctx, dut)
            self.assertEqual(len(records), 1)
            crossing = records[0]
            self.assertEqual(crossing.sequence, 1)
            self.assertEqual(crossing.inside_mask, 0b0011)
            self.assertEqual(crossing.outside_mask, 0b1100)
            self.assertEqual(crossing.covered_data, 0x00005678)
            self.assertEqual(crossing.byte_mask, 0b00000011)
            self.assertTrue(crossing.flags & FLAG_PARTIAL)

            self.assertEqual(ctx.get(dut.commit_count), 3)
            self.assertEqual(ctx.get(dut.hit_count), 2)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_delayed_ack_preserves_distinct_same_address_selects(self):
        dut = WishboneWriteMonitor(
            addr_width=30, window_start=0, window_end=0x100, depth=8)

        async def testbench(ctx):
            await commit_write(ctx, dut, address=8, data=0x11111111,
                               select=0b0001, delay=3)
            await commit_write(ctx, dut, address=8, data=0x22222222,
                               select=0b0010, delay=1)
            records = await drain_records(ctx, dut)

            self.assertEqual([r.sequence for r in records], [0, 1])
            self.assertEqual([r.select for r in records], [0b0001, 0b0010])
            self.assertEqual([r.covered_data for r in records],
                             [0x00000011, 0x00002200])
            self.assertEqual(ctx.get(dut.request_count), 2)
            self.assertEqual(ctx.get(dut.commit_count), 2)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_same_values_without_ack_create_no_commit(self):
        dut = WishboneWriteMonitor(
            addr_width=30, window_start=WINDOW_START, window_end=WINDOW_END, depth=4)

        async def testbench(ctx):
            ctx.set(dut.bus.adr, 6)
            ctx.set(dut.bus.dat_w, 0x0000B500)
            ctx.set(dut.bus.sel, 0b0010)
            ctx.set(dut.bus.cyc, 1)
            ctx.set(dut.bus.stb, 1)
            ctx.set(dut.bus.we, 1)

            for _ in range(4):
                await ctx.tick()

            self.assertEqual(ctx.get(dut.pending), 1)
            self.assertEqual(ctx.get(dut.diag_valid), 0)
            self.assertEqual(ctx.get(dut.commit_count), 0)
            self.assertEqual(ctx.get(dut.hit_count), 0)
            self.assertEqual(ctx.get(dut.diag_lost_count), 0)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_full_diagnostic_queue_reports_loss_without_partial_record(self):
        dut = WishboneWriteMonitor(
            addr_width=30, window_start=0, window_end=0x100, depth=2)

        async def testbench(ctx):
            for index in range(3):
                await commit_write(ctx, dut, address=index,
                                   data=0x1000 + index, select=0b1111)

            self.assertEqual(ctx.get(dut.diag_valid), 1)
            self.assertEqual(ctx.get(dut.diag_count), 2)
            self.assertEqual(ctx.get(dut.diag_overflow), 1)
            self.assertEqual(ctx.get(dut.diag_lost_count), 1)

            records = await drain_records(ctx, dut)
            self.assertEqual([r.address for r in records], [0, 1])
            self.assertEqual([r.sequence for r in records], [0, 1])

            await commit_write(ctx, dut, address=9, data=0x9999, select=0b1111)
            records = await drain_records(ctx, dut)
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0].address, 9)
            self.assertEqual(ctx.get(dut.diag_lost_count), 1)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_disable_stops_capture_but_queue_remains_readable(self):
        dut = WishboneWriteMonitor(
            addr_width=30, window_start=0, window_end=0x100, depth=4)

        async def testbench(ctx):
            ctx.set(dut.enable, 0)
            await ctx.tick()
            await commit_write(ctx, dut, address=0, data=0x1234, select=0b1111)
            self.assertEqual(ctx.get(dut.diag_valid), 0)
            self.assertEqual(ctx.get(dut.request_count), 0)
            self.assertEqual(ctx.get(dut.commit_count), 0)

            ctx.set(dut.enable, 1)
            await ctx.tick()
            await commit_write(ctx, dut, address=1, data=0x5678, select=0b1111)
            records = await drain_records(ctx, dut)
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0].address, 1)
            self.assertEqual(records[0].data, 0x5678)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()


class WishboneMonitorSRAMIntegrationTestCase(unittest.TestCase):
    def test_passive_tap_keeps_sram_timing_and_records_under_queue_pressure(self):
        module = Module()
        sram = WishboneSRAM(size=64, data_width=32, granularity=8, init=range(16))
        module.submodules.sram = sram
        monitor = WishboneWriteMonitor(
            bus=sram.wb_bus, window_start=0, window_end=64, depth=2)
        module.submodules.monitor = monitor

        async def testbench(ctx):
            for index in range(8):
                ctx.set(sram.wb_bus.adr, index)
                ctx.set(sram.wb_bus.dat_w, 0xA0000000 | (index << 8) | index)
                ctx.set(sram.wb_bus.sel, 0b1111)
                ctx.set(sram.wb_bus.cyc, 1)
                ctx.set(sram.wb_bus.stb, 1)
                ctx.set(sram.wb_bus.we, 1)

                await ctx.tick()
                self.assertEqual(ctx.get(sram.wb_bus.ack), 1)

                await ctx.tick()
                self.assertEqual(ctx.get(sram.wb_bus.ack), 0)

                ctx.set(sram.wb_bus.cyc, 0)
                ctx.set(sram.wb_bus.stb, 0)
                await ctx.tick()

            for index in range(8):
                self.assertEqual(
                    ctx.get(sram._mem_data[index]),
                    0xA0000000 | (index << 8) | index)

            self.assertEqual(ctx.get(monitor.diag_count), 2)
            self.assertEqual(ctx.get(monitor.diag_lost_count), 6)
            self.assertEqual(ctx.get(monitor.diag_overflow), 1)
            self.assertEqual(ctx.get(monitor.commit_count), 8)
            self.assertEqual(ctx.get(monitor.hit_count), 8)

            records = await drain_records(ctx, monitor)
            self.assertEqual([r.address for r in records], [0, 1])
            self.assertEqual(records[0].covered_data,
                             0xA0000000 | (0 << 8) | 0)
            self.assertEqual(records[1].covered_data,
                             0xA0000101)

        sim = Simulator(module)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_disabled_tap_leaves_sram_interface_unchanged(self):
        module = Module()
        sram = WishboneSRAM(size=64, data_width=32, granularity=8)
        module.submodules.sram = sram
        monitor = WishboneWriteMonitor(
            bus=sram.wb_bus, window_start=0, window_end=64, depth=4,
            enable=False)
        module.submodules.monitor = monitor

        async def testbench(ctx):
            self.assertEqual(ctx.get(monitor.enable), 0)

            for index in range(4):
                ctx.set(sram.wb_bus.adr, index)
                ctx.set(sram.wb_bus.dat_w, 0x1000 + index)
                ctx.set(sram.wb_bus.sel, 0b1111)
                ctx.set(sram.wb_bus.cyc, 1)
                ctx.set(sram.wb_bus.stb, 1)
                ctx.set(sram.wb_bus.we, 1)

                await ctx.tick()
                self.assertEqual(ctx.get(sram.wb_bus.ack), 1)
                await ctx.tick()
                self.assertEqual(ctx.get(sram.wb_bus.ack), 0)
                ctx.set(sram.wb_bus.cyc, 0)
                ctx.set(sram.wb_bus.stb, 0)
                await ctx.tick()

            for index in range(4):
                self.assertEqual(ctx.get(sram._mem_data[index]), 0x1000 + index)

            self.assertEqual(ctx.get(monitor.diag_valid), 0)
            self.assertEqual(ctx.get(monitor.diag_count), 0)
            self.assertEqual(ctx.get(monitor.request_count), 0)
            self.assertEqual(ctx.get(monitor.commit_count), 0)
            self.assertEqual(ctx.get(monitor.hit_count), 0)

        sim = Simulator(module)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()


if __name__ == "__main__":
    unittest.main()
