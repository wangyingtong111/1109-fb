# amaranth: UnusedElaboratable=no

from unittest import TestCase

from amaranth import *
from amaranth.lib.wiring import Component, Out
from amaranth.utils import bits_for
from amaranth.sim import Simulator

from amaranth_stdio.serial import (
    SerialOrigin,
    SerialPort,
    SerialEventLayout,
    SerialEventQueue,
    SerialAttributor,
    SerialMonitorBank,
)


DIVISOR = 5


def frame_bits(data, data_bits=8):
    """Return the 8N1 (or generic no-parity) bit list, start bit first."""
    bits = [0]
    for index in range(data_bits):
        bits.append((data >> index) & 1)
    bits.append(1)
    return bits


async def drive_uart_bits(ctx, signal, bits, divisor=DIVISOR):
    for bit in bits:
        await ctx.tick().repeat(divisor)
        ctx.set(signal, bit)


async def send_tx_byte(ctx, dut, data):
    while not ctx.get(dut.tx.rdy):
        await ctx.tick()
    ctx.set(dut.tx.data, data)
    ctx.set(dut.tx.ack, 1)
    await ctx.tick()
    ctx.set(dut.tx.ack, 0)


async def collect_events(ctx, dut, count, *, level_peak=None, per_record_cycles=4000):
    records = []
    for _ in range(count):
        waited = 0
        while not ctx.get(dut.event.rdy):
            await ctx.tick()
            waited += 1
            if level_peak is not None:
                level_peak[0] = max(level_peak[0], ctx.get(dut.level))
            if waited > per_record_cycles:
                raise AssertionError(
                    f"timed out waiting for attributed event {len(records) + 1}")
        records.append({
            "data":   ctx.get(dut.event.record.data),
            "origin": ctx.get(dut.event.record.origin),
            "port":   ctx.get(dut.event.record.port),
            "seq":    ctx.get(dut.event.record.seq),
            "ref":    ctx.get(dut.event.record.ref),
            "accept": ctx.get(dut.event.record.accept),
            "done":   ctx.get(dut.event.record.done),
        })
        ctx.set(dut.event.ack, 1)
        await ctx.tick()
        ctx.set(dut.event.ack, 0)
    return records


class SerialEventModelTestCase(TestCase):
    def test_layout_fields(self):
        layout = SerialEventLayout(data_bits=8, time_bits=32, seq_bits=8)
        self.assertEqual(layout.size, 8 + 2 + 2 + 8 + 8 + 32 + 32)
        self.assertEqual([name for name, _ in layout],
                         ["data", "origin", "port", "seq", "ref", "accept", "done"])
        self.assertEqual(SerialOrigin.UNKNOWN.value, 0)
        self.assertEqual(SerialOrigin.LOCAL.value, 1)
        self.assertEqual(SerialOrigin.ECHO.value, 2)
        self.assertEqual(SerialOrigin.EXTERNAL.value, 3)
        self.assertEqual(SerialPort.TX.value, 0)
        self.assertEqual(SerialPort.TAP.value, 1)
        self.assertEqual(SerialPort.EXT.value, 2)

    def test_layout_validation(self):
        with self.assertRaises(TypeError):
            SerialEventLayout(data_bits=0)
        with self.assertRaises(TypeError):
            SerialEventLayout(time_bits=0)
        with self.assertRaises(TypeError):
            SerialEventLayout(seq_bits=0)

    def test_attributor_requires_rx_compatible_divisor(self):
        SerialAttributor(divisor=5)
        with self.assertRaises(TypeError):
            SerialAttributor(divisor=4)


class _QueueRateHarness(Component):
    """Cycle-accurate producer/consumer harness for :class:`SerialEventQueue`."""

    def __init__(self, *, depth=8, count=256):
        self._layout = SerialEventLayout(data_bits=8, time_bits=16, seq_bits=8)
        self._depth = depth
        self._count = count
        super().__init__({
            "done":    Out(1),
            "mismatch": Out(1),
            "pushed":  Out(unsigned(bits_for(count + 1))),
            "popped":  Out(unsigned(bits_for(count + 1))),
        })

    def elaborate(self, platform):
        m = Module()
        queue = SerialEventQueue(layout=self._layout, depth=self._depth)
        m.submodules.queue = queue

        push_count = Signal(range(self._count + 1))
        pop_count = Signal(range(self._count + 1))
        mismatch = Signal()

        m.d.comb += [
            queue.push.data.eq(push_count & 0xFF),
            queue.push.origin.eq(SerialOrigin.LOCAL.value),
            queue.push.port.eq(SerialPort.TX.value),
            queue.push.seq.eq(push_count),
            queue.push.ref.eq(0),
            queue.push.accept.eq(push_count),
            queue.push.done.eq(push_count),
            queue.push_en.eq(push_count < self._count),
            queue.pop_ack.eq(1),
            self.done.eq(pop_count == self._count),
            self.mismatch.eq(mismatch),
            self.pushed.eq(push_count),
            self.popped.eq(pop_count),
        ]

        with m.If(queue.push_en & queue.push_rdy):
            m.d.sync += push_count.eq(push_count + 1)
        with m.If(queue.pop_rdy):
            m.d.sync += pop_count.eq(pop_count + 1)
        with m.If(queue.pop_rdy & queue.pop_ack &
                  (queue.pop.data != (pop_count & 0xFF))):
            m.d.sync += mismatch.eq(1)

        return m


class SerialEventQueueTestCase(TestCase):
    def _sim(self, dut, testbench):
        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_push_pop_fields_and_added_latency(self):
        queue = SerialEventQueue(layout=SerialEventLayout(), depth=4)

        async def testbench(ctx):
            ctx.set(queue.push.data, 0x5A)
            ctx.set(queue.push.origin, SerialOrigin.ECHO.value)
            ctx.set(queue.push.port, SerialPort.TAP.value)
            ctx.set(queue.push.seq, 7)
            ctx.set(queue.push.ref, 3)
            ctx.set(queue.push.accept, 11)
            ctx.set(queue.push.done, 12)
            ctx.set(queue.push_en, 1)

            latency = 0
            while not ctx.get(queue.pop_rdy):
                await ctx.tick()
                latency += 1
            ctx.set(queue.push_en, 0)

            self.assertEqual(ctx.get(queue.pop.data), 0x5A)
            self.assertEqual(ctx.get(queue.pop.origin), SerialOrigin.ECHO.value)
            self.assertEqual(ctx.get(queue.pop.port), SerialPort.TAP.value)
            self.assertEqual(ctx.get(queue.pop.seq), 7)
            self.assertEqual(ctx.get(queue.pop.ref), 3)
            self.assertEqual(ctx.get(queue.pop.accept), 11)
            self.assertEqual(ctx.get(queue.pop.done), 12)
            self.assertLessEqual(latency, 2)

            ctx.set(queue.pop_ack, 1)
            await ctx.tick()
            ctx.set(queue.pop_ack, 0)
            await ctx.tick()
            self.assertEqual(ctx.get(queue.level), 0)

        self._sim(queue, testbench)

    def test_bounded_occupancy_and_overflow(self):
        queue = SerialEventQueue(layout=SerialEventLayout(), depth=4)

        async def testbench(ctx):
            for value in range(4):
                while not ctx.get(queue.push_rdy):
                    await ctx.tick()
                ctx.set(queue.push.data, value)
                ctx.set(queue.push.origin, SerialOrigin.LOCAL.value)
                ctx.set(queue.push.port, SerialPort.TX.value)
                ctx.set(queue.push.seq, value)
                ctx.set(queue.push.ref, 0)
                ctx.set(queue.push.accept, value)
                ctx.set(queue.push.done, value)
                ctx.set(queue.push_en, 1)
                await ctx.tick()
                ctx.set(queue.push_en, 0)

            self.assertEqual(ctx.get(queue.level), 4)
            self.assertFalse(ctx.get(queue.push_rdy))

            ctx.set(queue.push.data, 99)
            ctx.set(queue.push_en, 1)
            await ctx.tick()
            ctx.set(queue.push_en, 0)
            self.assertTrue(ctx.get(queue.overflow))
            self.assertEqual(ctx.get(queue.level), 4)

            for expected in range(4):
                while not ctx.get(queue.pop_rdy):
                    await ctx.tick()
                self.assertEqual(ctx.get(queue.pop.data), expected)
                ctx.set(queue.pop_ack, 1)
                await ctx.tick()
                ctx.set(queue.pop_ack, 0)

            await ctx.tick()
            self.assertEqual(ctx.get(queue.level), 0)

        self._sim(queue, testbench)

    def test_steady_state_throughput_and_order(self):
        harness = _QueueRateHarness(depth=8, count=256)

        async def testbench(ctx):
            cycles = 0
            while not ctx.get(harness.done):
                await ctx.tick()
                cycles += 1
                self.assertLess(cycles, 300)
            self.assertFalse(ctx.get(harness.mismatch))
            self.assertEqual(ctx.get(harness.pushed), 256)
            self.assertEqual(ctx.get(harness.popped), 256)
            throughput = 256 / cycles
            self.assertGreaterEqual(throughput, 0.95)

        self._sim(harness, testbench)


class SerialAttributorTestCase(TestCase):
    def _loopback_dut(self, **kwargs):
        dut = SerialAttributor(divisor=DIVISOR, **kwargs)
        top = Module()
        top.submodules.dut = dut
        top.d.comb += dut.tap_i.eq(dut.tx.o)
        return top, dut

    def _run(self, dut, testbench):
        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_loopback_echo_is_attributed_to_local_send(self):
        top, dut = self._loopback_dut()

        async def testbench(ctx):
            await send_tx_byte(ctx, dut, 0x55)
            records = await collect_events(ctx, dut, 2)
            local, echo = records

            self.assertEqual(local["data"], 0x55)
            self.assertEqual(local["origin"], SerialOrigin.LOCAL.value)
            self.assertEqual(local["port"], SerialPort.TX.value)
            self.assertEqual(local["seq"], 1)
            self.assertEqual(local["ref"], 0)
            self.assertGreater(local["done"], local["accept"])

            self.assertEqual(echo["data"], 0x55)
            self.assertEqual(echo["origin"], SerialOrigin.ECHO.value)
            self.assertEqual(echo["port"], SerialPort.TAP.value)
            self.assertEqual(echo["ref"], local["seq"])
            self.assertGreaterEqual(echo["done"], local["done"])

            for field in ("tap_frame", "tap_parity", "tap_overrun",
                          "ext_frame", "ext_parity", "ext_overrun",
                          "local_queue_full", "tap_queue_full", "ext_queue_full"):
                self.assertFalse(ctx.get(getattr(dut.status, field)), field)
            self.assertEqual(ctx.get(dut.level), 0)

        self._run(top, testbench)

    def test_same_value_external_is_kept_independent_by_time_and_origin(self):
        top, dut = self._loopback_dut()

        async def testbench(ctx):
            await send_tx_byte(ctx, dut, 0x55)
            await ctx.tick().repeat(25)
            await drive_uart_bits(ctx, dut.ext_i, frame_bits(0x55))
            await ctx.tick().repeat(15)
            records = await collect_events(ctx, dut, 3)
            by_origin = {record["origin"]: record for record in records}

            self.assertEqual(set(by_origin), {
                SerialOrigin.LOCAL.value, SerialOrigin.ECHO.value,
                SerialOrigin.EXTERNAL.value})

            local = by_origin[SerialOrigin.LOCAL.value]
            echo = by_origin[SerialOrigin.ECHO.value]
            external = by_origin[SerialOrigin.EXTERNAL.value]

            self.assertEqual(local["data"], external["data"], 0x55)
            self.assertEqual(echo["data"], external["data"], 0x55)
            self.assertEqual(external["port"], SerialPort.EXT.value)
            self.assertEqual(external["ref"], 0)
            self.assertGreater(external["done"], echo["done"])
            self.assertNotEqual(
                (local["accept"], local["done"]),
                (external["accept"], external["done"]))

            self.assertFalse(ctx.get(dut.status.ext_frame))
            self.assertFalse(ctx.get(dut.status.ext_parity))
            self.assertEqual(ctx.get(dut.level), 0)

        self._run(top, testbench)

    def test_tap_observation_without_local_send_is_unknown(self):
        dut = SerialAttributor(divisor=DIVISOR)

        async def testbench(ctx):
            await ctx.tick().repeat(10)
            self.assertTrue(ctx.get(dut.tx.rdy))
            await drive_uart_bits(ctx, dut.tap_i, frame_bits(0xA5))
            await ctx.tick().repeat(20)
            records = await collect_events(ctx, dut, 1)
            record = records[0]
            self.assertEqual(record["data"], 0xA5)
            self.assertEqual(record["origin"], SerialOrigin.UNKNOWN.value)
            self.assertEqual(record["port"], SerialPort.TAP.value)
            self.assertEqual(record["ref"], 0)
            self.assertFalse(ctx.get(dut.status.tap_frame))
            self.assertTrue(ctx.get(dut.tx.rdy))

        self._run(dut, testbench)

    def test_external_port_reception_alone(self):
        dut = SerialAttributor(divisor=DIVISOR)

        async def testbench(ctx):
            await drive_uart_bits(ctx, dut.ext_i, frame_bits(0x3C))
            await ctx.tick().repeat(20)
            records = await collect_events(ctx, dut, 1)
            record = records[0]
            self.assertEqual(record["data"], 0x3C)
            self.assertEqual(record["origin"], SerialOrigin.EXTERNAL.value)
            self.assertEqual(record["port"], SerialPort.EXT.value)
            self.assertEqual(record["ref"], 0)
            self.assertFalse(ctx.get(dut.status.ext_frame))

        self._run(dut, testbench)

    def test_two_unrelated_sources_complete_in_parallel(self):
        top, dut = self._loopback_dut(depth=8)

        async def testbench(ctx):
            await send_tx_byte(ctx, dut, 0x69)
            await drive_uart_bits(ctx, dut.ext_i, frame_bits(0x69))
            await ctx.tick().repeat(20)
            records = await collect_events(ctx, dut, 3)
            origins = sorted(record["origin"] for record in records)
            self.assertEqual(origins, [
                SerialOrigin.LOCAL.value, SerialOrigin.ECHO.value,
                SerialOrigin.EXTERNAL.value])
            self.assertTrue(all(record["data"] == 0x69 for record in records))
            echo = next(r for r in records if r["origin"] == SerialOrigin.ECHO.value)
            local = next(r for r in records if r["origin"] == SerialOrigin.LOCAL.value)
            external = next(r for r in records if r["origin"] == SerialOrigin.EXTERNAL.value)
            self.assertEqual(echo["ref"], local["seq"])
            self.assertEqual(external["ref"], 0)
            self.assertLess(local["done"], external["done"] + 200)
            self.assertEqual(ctx.get(dut.level), 0)

        self._run(top, testbench)

    def test_long_run_keeps_bounded_in_flight_state(self):
        depth = 4
        byte_count = 24
        top, dut = self._loopback_dut(depth=depth, corr_depth=4)
        peak_level = [0]
        values = [0x00, 0xFF, 0x55, 0xAA, 0x12, 0xED]

        async def testbench(ctx):
            for index in range(byte_count):
                value = values[index % len(values)]
                await send_tx_byte(ctx, dut, value)
                records = await collect_events(ctx, dut, 2, level_peak=peak_level)
                local, echo = records
                self.assertEqual(local["data"], value)
                self.assertEqual(echo["data"], value)
                self.assertEqual(local["origin"], SerialOrigin.LOCAL.value)
                self.assertEqual(echo["origin"], SerialOrigin.ECHO.value)
                self.assertEqual(echo["ref"], local["seq"])
                self.assertEqual(ctx.get(dut.level), 0)

            self.assertLessEqual(peak_level[0], 3 * depth)
            for field in ("local_queue_full", "tap_queue_full", "ext_queue_full"):
                self.assertFalse(ctx.get(getattr(dut.status, field)), field)

        self._run(top, testbench)

    def test_burst_without_drain_preserves_per_source_order(self):
        top, dut = self._loopback_dut(depth=8, corr_depth=8)
        data_sequence = [0x01, 0x02, 0x03, 0x04]

        async def testbench(ctx):
            for data in data_sequence:
                await send_tx_byte(ctx, dut, data)
            await ctx.tick().repeat(120)

            self.assertEqual(ctx.get(dut.level), 2 * len(data_sequence))
            records = await collect_events(ctx, dut, 2 * len(data_sequence))
            locals_ = [r for r in records if r["origin"] == SerialOrigin.LOCAL.value]
            echoes = [r for r in records if r["origin"] == SerialOrigin.ECHO.value]

            self.assertEqual([r["data"] for r in locals_], data_sequence)
            self.assertEqual([r["seq"] for r in locals_], [1, 2, 3, 4])
            self.assertEqual([r["data"] for r in echoes], data_sequence)
            local_seq_by_data = {r["data"]: r["seq"] for r in locals_}
            for echo in echoes:
                self.assertEqual(echo["ref"], local_seq_by_data[echo["data"]])
            self.assertEqual(ctx.get(dut.level), 0)

        self._run(top, testbench)

    def test_verilog_backend_accepts_attributor(self):
        from amaranth.back import verilog

        m = Module()
        dut = SerialAttributor(divisor=DIVISOR, time_bits=16, seq_bits=8, depth=4)
        m.submodules.dut = dut
        tx_data = Signal(8)
        tx_ack = Signal()
        tx_rdy = Signal()
        tx_o = Signal(init=1)
        tap_i = Signal(init=1)
        ext_i = Signal(init=1)
        ev_ack = Signal()
        ev_record = Signal(dut.signature.event_layout.size)
        ev_rdy = Signal()
        timestamp = Signal(16)
        level = Signal(bits_for(3 * 4))
        status = Signal(9)
        m.d.comb += [
            dut.tx.data.eq(tx_data),
            dut.tx.ack.eq(tx_ack),
            tx_rdy.eq(dut.tx.rdy),
            tx_o.eq(dut.tx.o),
            dut.tap_i.eq(tap_i),
            dut.ext_i.eq(ext_i),
            dut.event.ack.eq(ev_ack),
            ev_record.eq(dut.event.record),
            ev_rdy.eq(dut.event.rdy),
            timestamp.eq(dut.time),
            level.eq(dut.level),
            status.eq(dut.status),
        ]
        text = verilog.convert(m, name="top_attributor_test",
                                 ports=[tx_data, tx_ack, tx_rdy, tx_o, tap_i, ext_i,
                                         ev_ack, ev_record, ev_rdy, timestamp, level, status])
        self.assertIn("module top_attributor_test", text)
        self.assertNotIn("$latch", text)


class SerialMonitorBankTestCase(TestCase):
    def test_independent_read_ports_do_not_block_each_other(self):
        bank = SerialMonitorBank(lines=2, divisor=DIVISOR, depth=4)

        async def testbench(ctx):
            line0_frames = []
            for value in (0x10, 0x20, 0x30, 0x40, 0x50):
                line0_frames += frame_bits(value)
            await drive_uart_bits(ctx, bank.line_0.i, line0_frames)
            await ctx.tick().repeat(30)

            self.assertEqual(ctx.get(bank.line_0.level), 4)
            self.assertTrue(ctx.get(bank.line_0.overflow))
            self.assertFalse(ctx.get(bank.line_1.rdy))

            await drive_uart_bits(ctx, bank.line_1.i, frame_bits(0x77))
            await ctx.tick().repeat(20)
            while not ctx.get(bank.line_1.rdy):
                await ctx.tick()
            self.assertEqual(ctx.get(bank.line_1.sample.data), 0x77)
            self.assertGreater(ctx.get(bank.line_1.sample.time), 0)
            ctx.set(bank.line_1.ack, 1)
            await ctx.tick()
            ctx.set(bank.line_1.ack, 0)
            await ctx.tick()
            self.assertEqual(ctx.get(bank.line_1.level), 0)
            self.assertFalse(ctx.get(bank.line_1.overflow))

            for expected in (0x10, 0x20, 0x30, 0x40):
                while not ctx.get(bank.line_0.rdy):
                    await ctx.tick()
                self.assertEqual(ctx.get(bank.line_0.sample.data), expected)
                ctx.set(bank.line_0.ack, 1)
                await ctx.tick()
                ctx.set(bank.line_0.ack, 0)

            await ctx.tick()
            self.assertEqual(ctx.get(bank.line_0.level), 0)

        sim = Simulator(bank)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_verilog_backend_accepts_bank(self):
        from amaranth.back import verilog

        bank = SerialMonitorBank(lines=2, divisor=DIVISOR, time_bits=16,
                                 seq_bits=8, depth=4)

        m = Module()
        m.submodules.bank = bank
        ports = []
        for index in range(2):
            iface = getattr(bank, f"line_{index}")
            input_pin = Signal(init=1)
            ack = Signal()
            rdy = Signal()
            sample = Signal(32)
            level = Signal(bits_for(4))
            overflow = Signal()
            m.d.comb += [
                iface.i.eq(input_pin),
                iface.ack.eq(ack),
                rdy.eq(iface.rdy),
                sample.eq(iface.sample),
                level.eq(iface.level),
                overflow.eq(iface.overflow),
            ]
            ports += [input_pin, ack, rdy, sample, level, overflow]
        text = verilog.convert(m, name="top_bank_test", ports=ports)
        self.assertIn("module top_bank_test", text)
        self.assertNotIn("$latch", text)
