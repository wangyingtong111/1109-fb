# amaranth: UnusedElaboratable=no

from amaranth import *
from amaranth.lib import data, stream, wiring
from amaranth.lib.wiring import In, Out
from amaranth.lib.interval import Collector, report_layout
from amaranth.sim import *

from .utils import *


class ReportLayoutTestCase(FHDLTestCase):
    def test_layout(self):
        layout = report_layout(unsigned(8), 16)
        self.assertEqual(layout, data.StructLayout({
            "minimum":  unsigned(8),
            "maximum":  unsigned(8),
            "count":    unsigned(16),
            "empty":    unsigned(1),
            "overflow": unsigned(1),
        }))

    def test_layout_signed(self):
        layout = report_layout(signed(4), 8)
        self.assertEqual(layout["minimum"].shape, signed(4))
        self.assertEqual(layout["maximum"].shape, signed(4))
        self.assertEqual(layout["count"].shape, unsigned(8))

    def test_count_width_wrong(self):
        for bad in (0, -1):
            with self.assertRaisesRegex(
                    ValueError,
                    r"^Count width must be a positive integer, not "
                    rf"{bad!r}$"):
                report_layout(unsigned(8), bad)


class CollectorConstructionTestCase(FHDLTestCase):
    def test_signature(self):
        dut = Collector(unsigned(8), 8, depth=2)
        self.assertEqual(dut.signature, wiring.Signature({
            "input":  In(stream.Signature(unsigned(8))),
            "last":   In(1),
            "report": Out(stream.Signature(report_layout(unsigned(8), 8))),
            "level":  Out(range(0, 3)),
        }))

    def test_properties(self):
        dut = Collector(signed(12), 16, depth=4)
        self.assertEqual(dut.value_shape, signed(12))
        self.assertEqual(dut.count_width, 16)
        self.assertEqual(dut.depth, 4)
        self.assertEqual(dut.max_count, 65535)

    def test_max_count_widths(self):
        self.assertEqual(Collector(unsigned(8), 8).max_count, 255)
        self.assertEqual(Collector(unsigned(8), 16).max_count, 65535)

    def test_count_width_wrong(self):
        with self.assertRaisesRegex(
                ValueError,
                r"^Count width must be a positive integer, not 0$"):
            Collector(unsigned(8), 0)

    def test_depth_wrong(self):
        with self.assertRaisesRegex(
                ValueError,
                r"^Depth must be a positive integer, not 0$"):
            Collector(unsigned(8), 8, depth=0)


class CollectorSimTestCase(FHDLTestCase):
    def setUp(self):
        self._testbenches = []

    def simulate(self, dut, writer, reader):
        simulator = Simulator(dut)
        simulator.add_clock(Period(us=100))
        simulator.add_testbench(writer)
        simulator.add_testbench(reader)
        simulator.run()

    def feed(self, dut, sequence):
        """Build a writer testbench driving ``sequence`` of ``(valid, value, last)`` rows.

        Each row is held until the input becomes ready, so back-pressure is exercised whenever
        the report queue fills.
        """
        async def writer(ctx):
            for valid, value, last in sequence:
                ctx.set(dut.input.valid, 1 if valid else 0)
                ctx.set(dut.input.payload, value)
                ctx.set(dut.last, 1 if last else 0)
                if valid or last:
                    while not ctx.get(dut.input.ready):
                        await ctx.tick()
                await ctx.tick()
            ctx.set(dut.input.valid, 0)
            ctx.set(dut.last, 0)
        return writer

    def drain(self, dut, count):
        """Build a reader testbench that keeps ``ready`` high and collects ``count`` reports."""
        async def reader(ctx):
            ctx.set(dut.report.ready, 1)
            reports = []
            while len(reports) < count:
                valid = ctx.get(dut.report.valid)
                payload = dut.report.payload
                sample = (
                    ctx.get(payload.minimum),
                    ctx.get(payload.maximum),
                    ctx.get(payload.count),
                    ctx.get(payload.empty),
                    ctx.get(payload.overflow),
                )
                await ctx.tick()
                if valid:
                    reports.append(sample)
            self._testbenches = reports
        return reader

    def check(self, dut, sequence, expected):
        self.simulate(dut, self.feed(dut, sequence), self.drain(dut, len(expected)))
        self.assertEqual(self._testbenches, expected)

    def test_basic_min_max_count(self):
        dut = Collector(unsigned(8), 8)
        self.check(dut, [
            (1, 5, 0), (1, 3, 0), (1, 9, 1),
        ], [
            (3, 9, 3, 0, 0),
        ])

    def test_leading_nonzero_is_minimum(self):
        # A short interval whose first value is non-zero must report that value, not zero.
        dut = Collector(unsigned(8), 8)
        self.check(dut, [
            (1, 7, 0), (1, 9, 1),
        ], [
            (7, 9, 2, 0, 0),
        ])

    def test_last_sample_included(self):
        # The value presented together with the closing ``last`` is the unique maximum and must
        # be included in both extrema and count.
        dut = Collector(unsigned(8), 8)
        self.check(dut, [
            (1, 1, 0), (1, 2, 0), (1, 9, 1),
        ], [
            (1, 9, 3, 0, 0),
        ])

    def test_single_value_interval(self):
        # All samples equal (here, just one sample): min == max but the interval is not empty.
        dut = Collector(unsigned(8), 8)
        self.check(dut, [
            (1, 4, 1),
        ], [
            (4, 4, 1, 0, 0),
        ])

    def test_all_equal_not_empty(self):
        dut = Collector(unsigned(8), 8)
        self.check(dut, [
            (1, 6, 0), (1, 6, 0), (1, 6, 1),
        ], [
            (6, 6, 3, 0, 0),
        ])

    def test_empty_interval(self):
        # ``last`` without a valid sample closes an empty interval.
        dut = Collector(unsigned(8), 8)
        self.check(dut, [
            (0, 0, 1),
        ], [
            (0, 0, 0, 1, 0),
        ])

    def test_empty_then_value_interval(self):
        dut = Collector(unsigned(8), 8)
        self.check(dut, [
            (0, 0, 1),
            (1, 5, 1),
        ], [
            (0, 0, 0, 1, 0),
            (5, 5, 1, 0, 0),
        ])

    def test_two_consecutive_empty_intervals(self):
        dut = Collector(unsigned(8), 8)
        self.check(dut, [
            (0, 0, 1),
            (0, 0, 1),
        ], [
            (0, 0, 0, 1, 0),
            (0, 0, 0, 1, 0),
        ])

    def test_interval_starts_next_cycle_after_close(self):
        # A sample immediately following a closing cycle belongs to the next interval.
        dut = Collector(unsigned(8), 8)
        self.check(dut, [
            (1, 1, 0), (1, 9, 1),
            (1, 2, 0), (1, 8, 1),
        ], [
            (1, 9, 2, 0, 0),
            (2, 8, 2, 0, 0),
        ])

    def test_signed_extrema(self):
        dut = Collector(signed(8), 8)
        self.check(dut, [
            (1, -2 & 0xff, 0),
            (1, 5, 0),
            (1, -8 & 0xff, 0),
            (1, 4, 1),
        ], [
            (-8, 5, 4, 0, 0),
        ])

    def test_overflow_saturates_count_keeps_extrema(self):
        # count_width=2 -> max count 3; five samples overflow, but extrema still span all five.
        dut = Collector(unsigned(8), 2)
        self.check(dut, [
            (1, 10, 0), (1, 20, 0), (1, 30, 0),
            (1, 40, 0), (1, 50, 1),
        ], [
            (10, 50, 3, 0, 1),
        ])

    def test_overflow_then_larger_value_updates_maximum(self):
        # After saturation a later, larger value must still move the reported maximum.
        dut = Collector(unsigned(8), 2)
        self.check(dut, [
            (1, 5, 0), (1, 5, 0), (1, 5, 0),
            (1, 99, 0), (1, 1, 1),
        ], [
            (1, 99, 3, 0, 1),
        ])

    def test_backpressure_preserves_reports(self):
        # Reader blocks; the queue fills to its depth and the writer is back-pressured without
        # losing any report, including the trailing empty interval.
        dut = Collector(unsigned(8), 8, depth=2)
        sequence = [
            (1, 1, 0), (1, 9, 1),
            (1, 4, 1),
            (0, 0, 1),
        ]
        expected = [
            (1, 9, 2, 0, 0),
            (4, 4, 1, 0, 0),
            (0, 0, 0, 1, 0),
        ]

        async def writer(ctx):
            await self.feed(dut, sequence)(ctx)

        async def reader(ctx):
            ctx.set(dut.report.ready, 0)
            for _ in range(12):
                await ctx.tick()
            self.assertLessEqual(ctx.get(dut.level), dut.depth)
            ctx.set(dut.report.ready, 1)
            reports = []
            while len(reports) < len(expected):
                valid = ctx.get(dut.report.valid)
                payload = dut.report.payload
                sample = (
                    ctx.get(payload.minimum),
                    ctx.get(payload.maximum),
                    ctx.get(payload.count),
                    ctx.get(payload.empty),
                    ctx.get(payload.overflow),
                )
                await ctx.tick()
                if valid:
                    reports.append(sample)
            self.assertEqual(reports, expected)

        self.simulate(dut, writer, reader)

    def test_last_cycle_unique_maximum_under_backpressure(self):
        # Waveform acceptance: the closing-cycle value is the unique maximum of its interval,
        # and that value co-arrives with ``last`` while the reader blocks the previous report
        # and the next interval already has input presented.
        dut = Collector(unsigned(8), 8, depth=2)

        async def writer(ctx):
            # Interval A: 4, 2, then 9(last) where 9 is the unique maximum.
            for value, last in [(4, 0), (2, 0), (9, 1)]:
                ctx.set(dut.input.valid, 1)
                ctx.set(dut.input.payload, value)
                ctx.set(dut.last, last)
                while not ctx.get(dut.input.ready):
                    await ctx.tick()
                await ctx.tick()
            # Interval B already presents its closing sample while A's report may be queued.
            ctx.set(dut.input.valid, 1)
            ctx.set(dut.input.payload, 1)
            ctx.set(dut.last, 1)
            while not ctx.get(dut.input.ready):
                await ctx.tick()
            await ctx.tick()
            ctx.set(dut.input.valid, 0)
            ctx.set(dut.last, 0)

        async def reader(ctx):
            ctx.set(dut.report.ready, 0)
            for _ in range(10):
                await ctx.tick()
            ctx.set(dut.report.ready, 1)
            reports = []
            while len(reports) < 2:
                valid = ctx.get(dut.report.valid)
                payload = dut.report.payload
                sample = (
                    ctx.get(payload.minimum),
                    ctx.get(payload.maximum),
                    ctx.get(payload.count),
                    ctx.get(payload.empty),
                    ctx.get(payload.overflow),
                )
                await ctx.tick()
                if valid:
                    reports.append(sample)
            self.assertEqual(reports, [
                (2, 9, 3, 0, 0),
                (1, 1, 1, 0, 0),
            ])

        self.simulate(dut, writer, reader)

    def test_backpressure_with_next_interval_input_present(self):
        # While the upper report is blocked, the next interval already presents input; the
        # closing edge must wait for queue space and then include the co-arriving last sample.
        dut = Collector(unsigned(8), 8, depth=2)

        async def writer(ctx):
            # First interval.
            ctx.set(dut.input.valid, 1)
            ctx.set(dut.input.payload, 3)
            ctx.set(dut.last, 1)
            while not ctx.get(dut.input.ready):
                await ctx.tick()
            await ctx.tick()
            # Second interval keeps its (single, closing) sample presented through back-pressure.
            ctx.set(dut.input.payload, 8)
            ctx.set(dut.last, 1)
            while not ctx.get(dut.input.ready):
                await ctx.tick()
            await ctx.tick()
            ctx.set(dut.input.valid, 0)
            ctx.set(dut.last, 0)

        async def reader(ctx):
            ctx.set(dut.report.ready, 0)
            for _ in range(8):
                await ctx.tick()
            ctx.set(dut.report.ready, 1)
            reports = []
            while len(reports) < 2:
                valid = ctx.get(dut.report.valid)
                payload = dut.report.payload
                sample = (
                    ctx.get(payload.minimum),
                    ctx.get(payload.maximum),
                    ctx.get(payload.count),
                    ctx.get(payload.empty),
                    ctx.get(payload.overflow),
                )
                await ctx.tick()
                if valid:
                    reports.append(sample)
            self.assertEqual(reports, [
                (3, 3, 1, 0, 0),
                (8, 8, 1, 0, 0),
            ])

        self.simulate(dut, writer, reader)

    def test_many_intervals_in_order(self):
        dut = Collector(unsigned(8), 8, depth=2)
        sequence = [
            (1, 2, 1),
            (0, 0, 1),
            (1, 5, 0), (1, 1, 1),
            (1, 9, 1),
        ]
        self.check(dut, sequence, [
            (2, 2, 1, 0, 0),
            (0, 0, 0, 1, 0),
            (1, 5, 2, 0, 0),
            (9, 9, 1, 0, 0),
        ])

    def test_overflow_flag_is_per_interval(self):
        # An overflowing interval followed by a normal interval: only the first reports overflow.
        dut = Collector(unsigned(8), 2)
        self.check(dut, [
            (1, 1, 0), (1, 2, 0), (1, 3, 0), (1, 4, 1),
            (1, 7, 1),
        ], [
            (1, 4, 3, 0, 1),
            (7, 7, 1, 0, 0),
        ])

    def test_last_without_valid_closes_accumulated_interval(self):
        # ``last`` without a valid input still closes the interval built from earlier samples.
        dut = Collector(unsigned(8), 8)
        self.check(dut, [
            (1, 2, 0), (1, 8, 0),
            (0, 0, 1),
        ], [
            (2, 8, 2, 0, 0),
        ])

    def test_idle_cycles_between_intervals(self):
        # Cycles with neither valid nor last do not produce reports or alter state.
        dut = Collector(unsigned(8), 8)
        self.check(dut, [
            (0, 0, 0),
            (1, 3, 1),
            (0, 0, 0),
            (0, 0, 0),
            (1, 9, 1),
        ], [
            (3, 3, 1, 0, 0),
            (9, 9, 1, 0, 0),
        ])

    def test_level_tracks_buffered_reports(self):
        dut = Collector(unsigned(8), 8, depth=2)
        observed = []

        async def writer(ctx):
            await self.feed(dut, [
                (1, 1, 1),
                (1, 2, 1),
                (1, 3, 1),
            ])(ctx)

        async def reader(ctx):
            ctx.set(dut.report.ready, 0)
            for _ in range(8):
                observed.append(ctx.get(dut.level))
                await ctx.tick()
            # Two reports fit; the third is held off by back-pressure.
            self.assertIn(2, observed)
            ctx.set(dut.report.ready, 1)
            reports = []
            while len(reports) < 3:
                valid = ctx.get(dut.report.valid)
                payload = dut.report.payload
                sample = (
                    ctx.get(payload.minimum),
                    ctx.get(payload.maximum),
                    ctx.get(payload.count),
                    ctx.get(payload.empty),
                    ctx.get(payload.overflow),
                )
                await ctx.tick()
                if valid:
                    reports.append(sample)
            self.assertEqual(reports, [
                (1, 1, 1, 0, 0),
                (2, 2, 1, 0, 0),
                (3, 3, 1, 0, 0),
            ])

        self.simulate(dut, writer, reader)
