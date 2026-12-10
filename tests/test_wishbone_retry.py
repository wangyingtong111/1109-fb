# amaranth: UnusedElaboratable=no

import unittest

from amaranth import Module
from amaranth.lib.wiring import connect, flipped
from amaranth.sim import Simulator

from amaranth_soc import wishbone
from amaranth_soc.memory import MemoryMap
from amaranth_soc.wishbone import RetryWriteController, WriteOutcome


def run_simulation(dut, testbench):
    sim = Simulator(dut)
    sim.add_clock(1e-6)
    sim.add_testbench(testbench)
    sim.run()


def record_snapshot(ctx, dut):
    return {
        "time": ctx.get(dut.record_time),
        "addr": ctx.get(dut.record_addr),
        "data": ctx.get(dut.record_data),
        "sel": ctx.get(dut.record_sel),
        "sequence": ctx.get(dut.record_sequence),
        "count": ctx.get(dut.success_count),
    }


class RetryWriteControllerTestCase(unittest.TestCase):
    def test_exports_and_default_features(self):
        dut = RetryWriteController(addr_width=30, data_width=32)

        self.assertEqual(dut.wb.addr_width, 30)
        self.assertEqual(dut.wb.data_width, 32)
        self.assertEqual(dut.wb.granularity, 32)
        self.assertEqual(dut.wb.features, {
            wishbone.Feature.ERR,
            wishbone.Feature.RTY,
            wishbone.Feature.STALL,
        })
        self.assertIs(dut.write_valid, dut.cmd_valid)
        self.assertIs(dut.write_ready, dut.cmd_ready)
        self.assertIs(dut.bus, dut.wb)
        self.assertIs(dut.retry_valid, dut.retry_strobe)
        self.assertIs(dut.record_valid, dut.success_strobe)
        self.assertIs(dut.status_code, dut.result)

    def test_wraps_existing_minimal_wishbone_interface(self):
        bus = wishbone.Interface(addr_width=8, data_width=8, granularity=8)
        dut = RetryWriteController(bus, capacity=2)
        records = []

        async def testbench(ctx):
            ctx.set(bus.ack, 1)
            ctx.set(dut.cmd_valid, 1)
            ctx.set(dut.cmd_addr, 0x12)
            ctx.set(dut.cmd_data, 0x34)
            ctx.set(dut.cmd_sel, 0x1)
            await ctx.tick()
            ctx.set(dut.cmd_valid, 0)
            await ctx.tick()
            if ctx.get(dut.success_strobe):
                records.append(record_snapshot(ctx, dut))
            await ctx.tick()

            self.assertEqual(ctx.get(dut.success_count), 1)
            self.assertEqual(ctx.get(dut.queue_level), 0)

        run_simulation(dut, testbench)

        self.assertEqual(records[0]["addr"], 0x12)
        self.assertEqual(records[0]["data"], 0x34)
        self.assertEqual(records[0]["sel"], 0x1)

    def test_normal_back_to_back_success_records(self):
        dut = RetryWriteController(addr_width=16, data_width=32, granularity=8,
                                   capacity=8)
        records = []

        async def testbench(ctx):
            ctx.set(dut.wb.ack, 1)
            for index in range(4):
                ctx.set(dut.cmd_valid, 1)
                ctx.set(dut.cmd_addr, 0x0100 + 4 * index)
                ctx.set(dut.cmd_data, 0x1000 + index)
                ctx.set(dut.cmd_sel, 0xF)
                await ctx.tick()
                if ctx.get(dut.success_strobe):
                    records.append(record_snapshot(ctx, dut))

            ctx.set(dut.cmd_valid, 0)
            for _ in range(3):
                await ctx.tick()
                if ctx.get(dut.success_strobe):
                    records.append(record_snapshot(ctx, dut))

            self.assertEqual(ctx.get(dut.success_count), 4)
            self.assertEqual(ctx.get(dut.queue_level), 0)
            self.assertEqual(ctx.get(dut.result), WriteOutcome.SUCCESS.value)

        run_simulation(dut, testbench)

        self.assertEqual([record["data"] for record in records],
                         [0x1000, 0x1001, 0x1002, 0x1003])
        self.assertEqual([record["addr"] for record in records],
                         [0x0100, 0x0104, 0x0108, 0x010C])
        self.assertEqual([record["sequence"] for record in records], [0, 1, 2, 3])
        self.assertEqual([record["time"] for record in records], [1, 2, 3, 4])
        self.assertTrue(all(record["sel"] == 0xF for record in records))

    def test_late_retry_is_attributed_to_original_write_and_next_item_settles(self):
        dut = RetryWriteController(addr_width=16, data_width=32, capacity=8,
                                   retry_gap=1)
        records = []
        retry_pulses = 0
        retry_latency = None

        async def testbench(ctx):
            nonlocal retry_pulses, retry_latency

            ctx.set(dut.cmd_valid, 1)
            ctx.set(dut.cmd_addr, 0x0200)
            ctx.set(dut.cmd_data, 0xA0A0A0A0)
            ctx.set(dut.cmd_sel, 0xF)
            ctx.set(dut.wb.ack, 0)
            ctx.set(dut.wb.err, 0)
            ctx.set(dut.wb.rty, 0)
            await ctx.tick()
            ctx.set(dut.cmd_valid, 0)

            # The first write is on the bus. Its retry flag arrives now.
            ctx.set(dut.wb.rty, 1)
            await ctx.tick()
            if ctx.get(dut.retry_strobe):
                retry_pulses += 1
                retry_latency = 1
            self.assertEqual(ctx.get(dut.retry_status), 1)
            self.assertEqual(ctx.get(dut.result), WriteOutcome.RETRY.value)

            # The next write enters the fixed queue while the first is retrying.
            ctx.set(dut.cmd_valid, 1)
            ctx.set(dut.cmd_addr, 0x0204)
            ctx.set(dut.cmd_data, 0xB0B0B0B0)
            await ctx.tick()
            ctx.set(dut.cmd_valid, 0)
            ctx.set(dut.wb.rty, 0)

            # The original first write is reissued and then succeeds.
            ctx.set(dut.wb.ack, 1)
            await ctx.tick()
            if ctx.get(dut.success_strobe):
                records.append(record_snapshot(ctx, dut))
            self.assertEqual(ctx.get(dut.record_data), 0xA0A0A0A0)
            self.assertEqual(ctx.get(dut.record_sequence), 0)

            # The independently queued second write settles on the next cycle.
            await ctx.tick()
            if ctx.get(dut.success_strobe):
                records.append(record_snapshot(ctx, dut))
            self.assertEqual(ctx.get(dut.record_data), 0xB0B0B0B0)
            self.assertEqual(ctx.get(dut.record_sequence), 1)

            ctx.set(dut.wb.ack, 0)
            for _ in range(2):
                await ctx.tick()
                if ctx.get(dut.success_strobe):
                    records.append(record_snapshot(ctx, dut))

            self.assertEqual(ctx.get(dut.success_count), 2)
            self.assertEqual(ctx.get(dut.queue_level), 0)
            self.assertEqual(ctx.get(dut.retry_status), 0)

        run_simulation(dut, testbench)

        self.assertEqual(retry_pulses, 1)
        self.assertIsNotNone(retry_latency)
        self.assertLessEqual(retry_latency, 2)
        self.assertEqual([record["data"] for record in records],
                         [0xA0A0A0A0, 0xB0B0B0B0])
        self.assertEqual([record["sequence"] for record in records], [0, 1])

    def test_many_retries_create_one_success_record(self):
        dut = RetryWriteController(addr_width=16, data_width=32, capacity=4,
                                   retry_gap=1)
        retry_pulses = 0
        records = []

        async def testbench(ctx):
            nonlocal retry_pulses

            ctx.set(dut.cmd_valid, 1)
            ctx.set(dut.cmd_addr, 0x0300)
            ctx.set(dut.cmd_data, 0xC0C0C0C0)
            ctx.set(dut.cmd_sel, 0xF)
            await ctx.tick()
            ctx.set(dut.cmd_valid, 0)

            retries_left = 6
            for _ in range(40):
                await ctx.tick()
                if ctx.get(dut.retry_strobe):
                    retry_pulses += 1
                if ctx.get(dut.success_strobe):
                    records.append(record_snapshot(ctx, dut))

                if ctx.get(dut.wb.stb):
                    if retries_left > 0:
                        ctx.set(dut.wb.ack, 0)
                        ctx.set(dut.wb.err, 0)
                        ctx.set(dut.wb.rty, 1)
                        retries_left -= 1
                    else:
                        ctx.set(dut.wb.rty, 0)
                        ctx.set(dut.wb.err, 0)
                        ctx.set(dut.wb.ack, 1)
                else:
                    ctx.set(dut.wb.ack, 0)
                    ctx.set(dut.wb.err, 0)
                    ctx.set(dut.wb.rty, 0)

                if ctx.get(dut.success_count) == 1 and ctx.get(dut.queue_level) == 0:
                    break

            self.assertEqual(retry_pulses, 6)
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["data"], 0xC0C0C0C0)
            self.assertEqual(records[0]["sequence"], 0)
            self.assertEqual(ctx.get(dut.success_count), 1)
            self.assertEqual(ctx.get(dut.queue_level), 0)

        run_simulation(dut, testbench)

    def test_error_is_terminal_and_next_write_settles(self):
        dut = RetryWriteController(addr_width=16, data_width=32, capacity=4)
        records = []
        error_pulses = 0

        async def testbench(ctx):
            nonlocal error_pulses

            ctx.set(dut.cmd_valid, 1)
            ctx.set(dut.cmd_addr, 0x0400)
            ctx.set(dut.cmd_data, 0xD0D0D0D0)
            await ctx.tick()
            ctx.set(dut.cmd_valid, 0)

            ctx.set(dut.wb.err, 1)
            await ctx.tick()
            if ctx.get(dut.error_strobe):
                error_pulses += 1
            self.assertEqual(ctx.get(dut.result), WriteOutcome.ERROR.value)
            self.assertEqual(ctx.get(dut.success_count), 0)
            ctx.set(dut.wb.err, 0)

            ctx.set(dut.cmd_valid, 1)
            ctx.set(dut.cmd_addr, 0x0404)
            ctx.set(dut.cmd_data, 0xE0E0E0E0)
            ctx.set(dut.wb.ack, 1)
            await ctx.tick()
            ctx.set(dut.cmd_valid, 0)
            await ctx.tick()
            if ctx.get(dut.success_strobe):
                records.append(record_snapshot(ctx, dut))
            ctx.set(dut.wb.ack, 0)
            await ctx.tick()

            self.assertEqual(ctx.get(dut.success_count), 1)
            self.assertEqual(ctx.get(dut.queue_level), 0)

        run_simulation(dut, testbench)

        self.assertEqual(error_pulses, 1)
        self.assertEqual([record["data"] for record in records], [0xE0E0E0E0])

    def test_missing_status_has_independent_latch_and_does_not_reuse_success(self):
        dut = RetryWriteController(addr_width=16, data_width=32, capacity=4,
                                 timeout_cycles=3)

        async def testbench(ctx):
            ctx.set(dut.cmd_valid, 1)
            ctx.set(dut.cmd_addr, 0x0500)
            ctx.set(dut.cmd_data, 0xF0F0F0F0)
            await ctx.tick()
            ctx.set(dut.cmd_valid, 0)

            self.assertEqual(ctx.get(dut.no_status), 1)
            self.assertEqual(ctx.get(dut.result), WriteOutcome.PENDING.value)

            saw_missing_strobe = False
            for _ in range(8):
                await ctx.tick()
                if ctx.get(dut.missing_strobe):
                    saw_missing_strobe = True
                if ctx.get(dut.missing_status):
                    break

            self.assertTrue(saw_missing_strobe)
            self.assertEqual(ctx.get(dut.missing_status), 1)
            self.assertEqual(ctx.get(dut.result), WriteOutcome.PENDING.value)
            self.assertEqual(ctx.get(dut.success_count), 0)
            self.assertEqual(ctx.get(dut.record_data), 0)

            ctx.set(dut.wb.ack, 1)
            await ctx.tick()
            await ctx.tick()
            ctx.set(dut.wb.ack, 0)

            self.assertEqual(ctx.get(dut.success_count), 1)
            self.assertEqual(ctx.get(dut.missing_status), 0)
            self.assertEqual(ctx.get(dut.record_data), 0xF0F0F0F0)

        run_simulation(dut, testbench)


    def test_decoder_routes_simple_and_retry_targets_independently(self):
        top = Module()
        dut = RetryWriteController(addr_width=30, data_width=32, granularity=8,
                                   capacity=4, retry_gap=1)
        decoder = wishbone.Decoder(
            addr_width=30, data_width=32, granularity=8,
            features={"err", "rty", "stall"},
        )
        top.submodules.dut = dut
        top.submodules.decoder = decoder
        connect(top, dut.wb, decoder.bus)

        simple = wishbone.Interface(addr_width=14, data_width=32, granularity=8)
        simple.memory_map = MemoryMap(addr_width=16, data_width=8)
        decoder.add(flipped(simple), addr=0x10000)

        retry_target = wishbone.Interface(
            addr_width=14, data_width=32, granularity=8, features={"rty"},
        )
        retry_target.memory_map = MemoryMap(addr_width=16, data_width=8)
        decoder.add(flipped(retry_target))

        records = []
        retry_pulses = 0
        simple_write_data = []

        async def testbench(ctx):
            nonlocal retry_pulses

            ctx.set(simple.ack, 1)
            ctx.set(retry_target.ack, 0)
            ctx.set(retry_target.rty, 0)

            ctx.set(dut.cmd_valid, 1)
            ctx.set(dut.cmd_addr, 0x10400 >> 2)
            ctx.set(dut.cmd_data, 0x12345678)
            ctx.set(dut.cmd_sel, 0xF)
            await ctx.tick()
            ctx.set(dut.cmd_valid, 0)
            if ctx.get(simple.stb):
                simple_write_data.append(ctx.get(simple.dat_w))

            for _ in range(8):
                await ctx.tick()
                if ctx.get(simple.stb):
                    simple_write_data.append(ctx.get(simple.dat_w))
                if ctx.get(dut.success_strobe):
                    records.append(record_snapshot(ctx, dut))
                    ctx.set(simple.ack, 0)
                    break

            self.assertEqual(records[-1]["data"], 0x12345678)
            self.assertIn(0x12345678, simple_write_data)

            ctx.set(dut.cmd_valid, 1)
            ctx.set(dut.cmd_addr, 0x20400 >> 2)
            ctx.set(dut.cmd_data, 0xDEADBEEF)
            ctx.set(dut.cmd_sel, 0xF)
            await ctx.tick()
            ctx.set(dut.cmd_valid, 0)

            retries_left = 2
            for _ in range(40):
                await ctx.tick()
                if ctx.get(dut.retry_strobe):
                    retry_pulses += 1
                if ctx.get(dut.success_strobe):
                    records.append(record_snapshot(ctx, dut))

                if ctx.get(retry_target.stb):
                    if retries_left:
                        ctx.set(retry_target.ack, 0)
                        ctx.set(retry_target.rty, 1)
                        retries_left -= 1
                    else:
                        ctx.set(retry_target.rty, 0)
                        ctx.set(retry_target.ack, 1)
                else:
                    ctx.set(retry_target.ack, 0)
                    ctx.set(retry_target.rty, 0)

                if ctx.get(dut.success_count) == 2 and ctx.get(dut.queue_level) == 0:
                    break

            self.assertEqual(retry_pulses, 2)
            self.assertEqual([record["data"] for record in records],
                             [0x12345678, 0xDEADBEEF])
            self.assertEqual([record["sequence"] for record in records], [0, 1])
            self.assertEqual(ctx.get(dut.result), WriteOutcome.SUCCESS.value)

        sim = Simulator(top)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()


if __name__ == "__main__":
    unittest.main()
if __name__ == "__main__":
    unittest.main()
