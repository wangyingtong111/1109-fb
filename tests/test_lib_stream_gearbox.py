# amaranth: UnusedElaboratable=no
import random

from amaranth.hdl import Module, unsigned
from amaranth.sim import Simulator, Period
from amaranth.lib import data, stream, wiring
from amaranth.lib.stream import Gearbox, SegmentGearbox
from amaranth.lib.wiring import In, Out

from .utils import FHDLTestCase


class TaggedRecordLoopback(wiring.Component):
    def __init__(self, record_width):
        super().__init__({
            "sink": In(stream.Signature(record_width)),
            "source": Out(stream.Signature(record_width)),
        })
        self._record_width = record_width

    @property
    def input_width(self):
        return self._record_width

    @property
    def output_width(self):
        return self._record_width

    def elaborate(self, platform):
        m = Module()
        packer = Gearbox(self._record_width, 8)
        unpacker = Gearbox(8, self._record_width)
        m.submodules.packer = packer
        m.submodules.unpacker = unpacker

        m.d.comb += [
            packer.sink.payload.eq(self.sink.payload),
            packer.sink.valid.eq(self.sink.valid),
            self.sink.ready.eq(packer.sink.ready),
            self.source.payload.eq(unpacker.source.payload),
            self.source.valid.eq(unpacker.source.valid),
            unpacker.source.ready.eq(self.source.ready),
        ]
        wiring.connect(m, packer.source, unpacker.sink)
        return m


async def run_plain(ctx, dut, words, *, ready_at=0, max_cycles=512):
    outputs = []
    events = []
    input_index = 0
    cycle = 0

    ctx.set(dut.source.ready, 0 if ready_at > 0 else 1)
    if words:
        ctx.set(dut.sink.payload, words[0])
        ctx.set(dut.sink.valid, 1)

    while cycle < max_cycles:
        ctx.set(dut.source.ready, 1 if cycle >= ready_at else 0)
        values = await ctx.tick().sample(
            dut.source.valid,
            dut.source.ready,
            dut.source.payload,
            dut.sink.ready,
        )
        _, _, source_valid, source_ready, payload, sink_ready = values
        if source_valid and source_ready:
            outputs.append(payload)
            events.append((cycle, ctx.elapsed_time().picoseconds, payload))

        if words and input_index < len(words) and sink_ready:
            input_index += 1
            if input_index < len(words):
                ctx.set(dut.sink.payload, words[input_index])
                ctx.set(dut.sink.valid, 1)
            else:
                ctx.set(dut.sink.payload, 0)
                ctx.set(dut.sink.valid, 0)

        cycle += 1
        if input_index == len(words) and outputs and len(outputs) >= (
                len(words) * dut.input_width // dut.output_width):
            break

    return outputs, events, cycle


async def pulse_segment_flush(ctx, dut, cycles=6):
    observations = []
    ctx.set(dut.flush, 1)
    for cycle in range(cycles):
        values = await ctx.tick().sample(dut.done, dut.empty, dut.received)
        _, _, done, empty, received = values
        observations.append((cycle, done, empty, received))
        if cycle == 0:
            ctx.set(dut.flush, 0)
    return observations


class GearboxTestCase(FHDLTestCase):
    def run_sim(self, dut, bench):
        sim = Simulator(dut)
        sim.add_clock(Period(ns=10))
        sim.add_testbench(bench)
        sim.run()

    def test_8bit_zero_and_order(self):
        dut = Gearbox(8, 8)
        words = [0x00, 0xA7, 0x00, 0xFF]
        result = {}

        async def bench(ctx):
            result["outputs"], result["events"], result["cycles"] = await run_plain(
                ctx, dut, words)

        self.run_sim(dut, bench)
        self.assertEqual(result["outputs"], words)
        self.assertEqual([event[2] for event in result["events"]], words)
        times = [time_ps for _, time_ps, _ in result["events"]]
        self.assertEqual(times, [times[0] + 10_000 * index
                                 for index in range(len(times))])
        self.assertEqual(times[0] % 5_000, 0)

    def test_arbitrary_width_preserves_bit_order(self):
        cases = [
            (1, [1, 0, 1, 0, 1, 1, 0, 1]),
            (3, [0b101, 0b010, 0b111, 0b000, 0b101, 0b110, 0b011, 0b001]),
            (12, [0x123, 0x456, 0x789, 0xABC]),
        ]
        for input_width, words in cases:
            with self.subTest(input_width=input_width):
                dut = Gearbox(input_width, 8)
                result = {}

                async def bench(ctx):
                    result["outputs"], _, _ = await run_plain(ctx, dut, words)

                self.run_sim(dut, bench)

                bitstream = 0
                for index, word in enumerate(words):
                    bitstream |= word << (index * input_width)
                byte_count = len(words) * input_width // 8
                expected = [(bitstream >> (8 * index)) & 0xFF
                            for index in range(byte_count)]
                self.assertEqual(result["outputs"], expected)

    def test_backpressure_holds_packed_bitmap(self):
        dut = Gearbox(3, 8)
        words = [0b101, 0b000, 0b110, 0b011, 0b100, 0b010, 0b111, 0b001]
        result = {}

        async def bench(ctx):
            result["outputs"], result["events"], cycles = await run_plain(
                ctx, dut, words, ready_at=12)
            result["cycles"] = cycles

        self.run_sim(dut, bench)

        bitstream = 0
        for index, word in enumerate(words):
            bitstream |= word << (index * 3)
        expected = [(bitstream >> (8 * index)) & 0xFF for index in range(3)]
        self.assertEqual(result["outputs"], expected)
        self.assertEqual(len(result["events"]), 3)
        self.assertGreaterEqual(result["events"][0][0], 12)

    def test_random_widths_and_random_backpressure(self):
        rng = random.Random(0x145_2026_1211)
        for case in range(48):
            with self.subTest(case=case):
                input_width = rng.choice([1, 2, 3, 4, 5, 7, 8, 9, 12, 16])
                output_width = rng.choice([1, 2, 3, 4, 5, 8, 12, 16])
                word_count = rng.randrange(1, 24)
                words = [rng.getrandbits(input_width)
                         for _ in range(word_count)]
                bitstream = 0
                for index, word in enumerate(words):
                    bitstream |= word << (index * input_width)
                output_count = (word_count * input_width) // output_width
                expected = [(bitstream >> (output_width * index)) &
                            ((1 << output_width) - 1)
                            for index in range(output_count)]

                dut = Gearbox(input_width, output_width)
                outputs = []

                async def bench(ctx):
                    input_index = 0
                    ctx.set(dut.source.ready, 1)
                    ctx.set(dut.sink.payload, words[0])
                    ctx.set(dut.sink.valid, 1)

                    for _ in range(2000):
                        source_ready = 1 if rng.random() < 0.75 else 0
                        ctx.set(dut.source.ready, source_ready)
                        values = await ctx.tick().sample(
                            dut.source.valid,
                            dut.source.ready,
                            dut.source.payload,
                            dut.sink.ready,
                        )
                        _, _, valid, ready, payload, sink_ready = values
                        if valid and ready:
                            outputs.append(payload)

                        if input_index < word_count and sink_ready:
                            input_index += 1
                            if input_index < word_count:
                                ctx.set(dut.sink.payload, words[input_index])
                                ctx.set(dut.sink.valid, 1)
                            else:
                                ctx.set(dut.sink.payload, 0)
                                ctx.set(dut.sink.valid, 0)

                        if input_index == word_count and len(outputs) >= output_count:
                            break

                self.run_sim(dut, bench)
                self.assertEqual(outputs, expected)

    def test_continuous_eight_bit_stream_is_one_byte_per_cycle(self):
        dut = Gearbox(8, 8)
        words = list(range(32))
        result = {}

        async def bench(ctx):
            result["outputs"], result["events"], _ = await run_plain(
                ctx, dut, words)

        self.run_sim(dut, bench)

        self.assertEqual(result["outputs"], words)
        cycles = [cycle for cycle, _, _ in result["events"]]
        cycle_deltas = [b - a for a, b in zip(cycles, cycles[1:])]
        self.assertEqual(cycle_deltas, [1] * (len(cycles) - 1))
        first_time_ps = result["events"][0][1]
        last_time_ps = result["events"][-1][1]
        self.assertEqual(last_time_ps - first_time_ps, 31 * 10_000)

    def test_invalid_parameters(self):
        with self.assertRaises(ValueError):
            Gearbox(0, 8)
        with self.assertRaises(ValueError):
            Gearbox(8, -1)

    def test_tagged_records_roundtrip_and_marker_width(self):
        for marker_width in (1, 3):
            with self.subTest(marker_width=marker_width):
                layout = data.StructLayout({
                    "sample": unsigned(8),
                    "marker": unsigned(marker_width),
                })
                self.assertEqual(layout["sample"].offset, 0)
                self.assertEqual(layout["sample"].width, 8)
                self.assertEqual(layout["marker"].offset, 8)

                records = [
                    {"sample": 0x00, "marker": 0},
                    {"sample": 0xA7, "marker": 1},
                    {"sample": 0x00, "marker": (1 << marker_width) - 1},
                    {"sample": 0x5A, "marker": 0},
                    {"sample": 0xFF, "marker": 1},
                    {"sample": 0x12, "marker": (1 << marker_width) - 1},
                    {"sample": 0x00, "marker": 0},
                    {"sample": 0x34, "marker": 1},
                ]
                words = [layout.const(record).as_bits() for record in records]
                dut = TaggedRecordLoopback(layout.size)
                result = {}

                async def bench(ctx):
                    result["outputs"], result["events"], _ = await run_plain(
                        ctx, dut, words)

                self.run_sim(dut, bench)

                self.assertEqual(result["outputs"], words)
                marker_mask = (1 << marker_width) - 1
                for record, output in zip(records, result["outputs"]):
                    self.assertEqual(output & 0xFF, record["sample"])
                    self.assertEqual((output >> 8) & marker_mask,
                                     record["marker"])
                self.assertEqual(len(result["events"]), len(words))


class SegmentGearboxTestCase(FHDLTestCase):
    def run_sim(self, dut, bench):
        sim = Simulator(dut)
        sim.add_clock(Period(ns=10))
        sim.add_testbench(bench)
        sim.run()

    def test_partial_tail_range_and_completion(self):
        dut = SegmentGearbox(3, 8)
        words = [0b101, 0b000, 0b110, 0b011]
        records = []
        statuses = []

        async def bench(ctx):
            ctx.set(dut.source.ready, 1)
            for word in words:
                ctx.set(dut.sink.payload, word)
                ctx.set(dut.sink.valid, 1)
                while True:
                    values = await ctx.tick().sample(
                        dut.source.valid,
                        dut.source.ready,
                        dut.source.payload,
                        dut.last,
                        dut.tail_count,
                        dut.sink.ready,
                    )
                    (_, _, valid, ready, payload, last, tail,
                     sink_ready) = values
                    if valid and ready:
                        records.append((len(records), payload, last, tail,
                                        ctx.elapsed_time().picoseconds))
                    if sink_ready:
                        break
            ctx.set(dut.sink.valid, 0)
            ctx.set(dut.sink.payload, 0)

            await ctx.tick()
            ctx.set(dut.flush, 1)
            for cycle in range(8):
                values = await ctx.tick().sample(
                    dut.source.valid,
                    dut.source.ready,
                    dut.source.payload,
                    dut.last,
                    dut.tail_count,
                    dut.done,
                    dut.empty,
                    dut.received,
                )
                (_, _, valid, ready, payload, last, tail,
                 done, empty, received) = values
                statuses.append((cycle, done, empty, received))
                if valid and ready:
                    records.append((cycle, payload, last, tail,
                                    ctx.elapsed_time().picoseconds))
                if cycle == 0:
                    ctx.set(dut.flush, 0)
            ctx.set(dut.flush, 0)

        self.run_sim(dut, bench)

        bitstream = 0
        for index, word in enumerate(words):
            bitstream |= word << (index * 3)
        expected_first = (bitstream >> 0) & 0xFF
        expected_tail = (bitstream >> 8) & 0x0F
        self.assertEqual([record[1] for record in records],
                         [expected_first, expected_tail])
        self.assertEqual([record[2] for record in records], [0, 1])
        self.assertEqual([record[3] for record in records], [8, 4])
        self.assertEqual([record[4] for record in records][1] -
                         [record[4] for record in records][0], 20_000)
        done_samples = [item for item in statuses if item[1]]
        empty_samples = [item for item in statuses if item[2]]
        self.assertEqual(len(done_samples), 1)
        self.assertEqual(done_samples[0][3], 0)
        self.assertEqual(empty_samples, [])

    def test_end_is_determined_within_two_cycles_after_last_fragment(self):
        dut = SegmentGearbox(3, 8)
        words = [0b101, 0b000, 0b110, 0b011]
        result = {}

        async def bench(ctx):
            ctx.set(dut.source.ready, 1)
            input_index = 0
            last_accept_cycle = None
            done_cycle = None
            records = []
            ctx.set(dut.sink.payload, words[0])
            ctx.set(dut.sink.valid, 1)

            for cycle in range(12):
                if input_index == len(words) - 1:
                    ctx.set(dut.flush, 1)
                values = await ctx.tick().sample(
                    dut.source.valid,
                    dut.source.ready,
                    dut.source.payload,
                    dut.last,
                    dut.tail_count,
                    dut.done,
                    dut.empty,
                    dut.received,
                    dut.sink.ready,
                )
                (_, _, valid, ready, payload, last, tail,
                 done, empty, received, sink_ready) = values
                if valid and ready:
                    records.append((payload, last, tail))

                if sink_ready and input_index < len(words):
                    input_index += 1
                    if input_index == len(words):
                        last_accept_cycle = cycle
                        ctx.set(dut.sink.valid, 0)
                        ctx.set(dut.sink.payload, 0)
                        ctx.set(dut.flush, 0)
                    else:
                        ctx.set(dut.sink.payload, words[input_index])

                if done:
                    done_cycle = cycle
                    break

            result["records"] = records
            result["last_accept_cycle"] = last_accept_cycle
            result["done_cycle"] = done_cycle

        self.run_sim(dut, bench)

        self.assertEqual(result["records"], [(0x85, 0, 8), (0x07, 1, 4)])
        self.assertIsNotNone(result["last_accept_cycle"])
        self.assertIsNotNone(result["done_cycle"])
        self.assertLessEqual(
            result["done_cycle"] - result["last_accept_cycle"], 2)
        self.assertGreaterEqual(
            result["done_cycle"] - result["last_accept_cycle"], 0)

    def test_empty_flush_has_independent_hint_and_does_not_reuse_done(self):
        dut = SegmentGearbox(8, 8)

        async def bench(ctx):
            ctx.set(dut.source.ready, 1)
            first_empty = await pulse_segment_flush(ctx, dut)
            self.assertIn((1, 0, 1, 0), first_empty)
            self.assertFalse(any(done for _, done, _, _ in first_empty))

            ctx.set(dut.sink.payload, 0)
            ctx.set(dut.sink.valid, 1)
            accepted = await ctx.tick().sample(dut.sink.ready)
            self.assertTrue(accepted[2])
            ctx.set(dut.sink.valid, 0)
            await ctx.tick()
            zero_segment = await pulse_segment_flush(ctx, dut)
            self.assertIn((1, 1, 0, 0), zero_segment)
            self.assertEqual([item for item in zero_segment if item[2]], [])

            second_empty = await pulse_segment_flush(ctx, dut)
            self.assertIn((1, 0, 1, 0), second_empty)
            self.assertFalse(any(done for _, done, _, _ in second_empty))

        self.run_sim(dut, bench)
