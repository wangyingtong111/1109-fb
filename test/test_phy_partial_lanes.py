import unittest

from migen import Module, Signal, Case, Record, If
from migen.fhdl.specials import Instance
from migen.sim import run_simulation

from litex.build.io import SDROutput

from litespi.phy.generic_sdr import LiteSPISDRPHYCore


class _WireSDROutput:
    @staticmethod
    def lower(special):
        module = Module()
        module.sync += special.o.eq(special.i)
        return module


class _IgnoreInstance:
    @staticmethod
    def lower(instance):
        return Module()


class _LaneBus(Module):
    def __init__(self, width, input_patterns=None):
        self.pads = Record([("cs_n", 1), ("clk", 1)])
        self.data_width = width
        self.startup_cycles = 0
        self.dq_o = Signal(width)
        self.dq_i = Signal(width, reset=input_patterns[0] if input_patterns else 0)
        self.dq_oe = Signal(width)


class _InputPatternDriver(Module):
    def __init__(self, dq_i, sample, patterns):
        self.index = Signal(max=len(patterns) + 1)
        self.sync += Case(self.index, {
            index: dq_i.eq(pattern)
            for index, pattern in enumerate(patterns)
        })
        self.sync += If(sample, self.index.eq(self.index + 1))


def _run_transfer(length, width, mask, data=0, patterns=None, source_ready=1,
                   clk_div=4, max_cycles=240):
    bus = _LaneBus(width, patterns)
    dut = Module()
    phy = LiteSPISDRPHYCore(
        bus.pads, None, None, "sys",
        io=bus, cs_delay=0, with_sdr_cs=False,
    )
    dut.submodules.phy = phy
    if patterns is not None:
        dut.submodules.input_driver = _InputPatternDriver(
            bus.dq_i, phy.clkgen.posedge_reg2, patterns
        )

    observations = {"pos_edges": [], "neg_edges": [], "done_cycle": None, "data": None}

    def generator():
        yield phy.mode.storage.eq(0)
        yield phy.source.ready.eq(source_ready)
        for _ in range(6):
            yield

        yield phy.cs.eq(1)
        yield phy.sink.len.eq(length)
        yield phy.sink.width.eq(width)
        yield phy.sink.mask.eq(mask)
        yield phy.sink.data.eq(data)
        yield phy.sink.clk_div.eq(clk_div)
        yield phy.sink.valid.eq(1)

        for cycle in range(max_cycles):
            if (yield phy.sink.ready):
                yield phy.sink.valid.eq(0)
            if (yield phy.clkgen.posedge):
                observations["pos_edges"].append(cycle)
            if (yield phy.clkgen.negedge):
                observations["neg_edges"].append((
                    cycle,
                    (yield bus.dq_o),
                    (yield bus.dq_oe),
                ))
            if (yield phy.source.valid):
                observations["done_cycle"] = cycle
                observations["data"] = yield phy.source.data
                if source_ready:
                    break
            yield

    run_simulation(
        dut,
        generator(),
        special_overrides={SDROutput: _WireSDROutput, Instance: _IgnoreInstance},
    )
    return observations, bus


class TestSDRPartialLaneTail(unittest.TestCase):
    def test_five_bits_on_four_lanes_uses_two_clocks_and_one_enabled_tail_lane(self):
        observations, _ = _run_transfer(
            length=5, width=4, mask=0b1111, data=0b10101,
        )

        self.assertIsNotNone(observations["done_cycle"])
        self.assertEqual(len(observations["pos_edges"]), 2)
        self.assertEqual(len(observations["neg_edges"]), 2)
        self.assertLess(observations["done_cycle"], 30)

        first_neg, first_output, first_oe = observations["neg_edges"][0]
        last_neg, last_output, last_oe = observations["neg_edges"][-1]
        self.assertEqual((first_output, first_oe), (0b1010, 0b1111))
        self.assertEqual((last_output, last_oe), (0b1000, 0b1000))

        # Completion follows the final group and the clock does not run away.
        self.assertLess(last_neg, observations["done_cycle"])

    def test_partial_tail_completes_across_clock_divisors(self):
        for clk_div in [0, 1, 2, 3, 4, 8]:
            with self.subTest(clk_div=clk_div):
                observations, _ = _run_transfer(
                    length=5, width=4, mask=0b1111, data=0b10101,
                    clk_div=clk_div, max_cycles=500,
                )
                self.assertIsNotNone(observations["done_cycle"])
                self.assertEqual(len(observations["pos_edges"]), 2)
                self.assertEqual(len(observations["neg_edges"]), 2)
                self.assertEqual(observations["neg_edges"][-1][1:], (0b1000, 0b1000))

    def test_partial_groups_have_exact_clock_and_lane_counts(self):
        cases = [
            (1, 2, 0b11, 0b1),
            (2, 2, 0b11, 0b10),
            (3, 2, 0b11, 0b101),
            (4, 2, 0b11, 0b1010),
            (5, 2, 0b11, 0b10101),
            (1, 4, 0b1111, 0b1),
            (3, 4, 0b1111, 0b101),
            (4, 4, 0b1111, 0b1010),
            (5, 4, 0b1111, 0b10101),
            (6, 4, 0b1111, 0b101010),
            (7, 4, 0b1111, 0b1010101),
            (8, 4, 0b1111, 0b10101010),
            (9, 4, 0b1111, 0b101010101),
            (1, 8, 0xff, 0b1),
            (5, 8, 0xff, 0b10101),
            (7, 8, 0xff, 0b1010101),
            (8, 8, 0xff, 0b10101010),
            (9, 8, 0xff, 0b101010101),
        ]

        for length, width, mask, payload in cases:
            with self.subTest(length=length, width=width):
                observations, _ = _run_transfer(
                    length=length, width=width, mask=mask, data=payload,
                    max_cycles=320,
                )
                remainder = length % width
                tail_bits = remainder if remainder else width
                group_count = (length + width - 1) // width
                active_tail_mask = ((1 << tail_bits) - 1) << (width - tail_bits)

                self.assertIsNotNone(observations["done_cycle"])
                self.assertEqual(len(observations["pos_edges"]), group_count)
                self.assertEqual(len(observations["neg_edges"]), group_count)
                self.assertEqual(
                    [b - a for a, b in zip(
                        observations["pos_edges"], observations["pos_edges"][1:]
                    )],
                    [4] * (group_count - 1),
                )

                for cycle, output, oe in observations["neg_edges"][:-1]:
                    self.assertEqual(oe & mask, mask)

                _, last_output, last_oe = observations["neg_edges"][-1]
                self.assertEqual(last_oe & mask, mask & active_tail_mask)
                expected_tail_output = (payload & ((1 << tail_bits) - 1)) << (width - tail_bits)
                self.assertEqual(last_output & ((1 << width) - 1), expected_tail_output)

    def test_partial_read_returns_bits_in_command_order(self):
        cases = [
            (3, 2, [0b10, 0b10], 0b101),
            (5, 4, [0b1010, 0b1000], 0b10101),
            (6, 4, [0b1010, 0b1100], 0b101011),
            (7, 4, [0b1010, 0b1110], 0b1010111),
            (5, 8, [0b10101000], 0b10101),
        ]

        for length, width, patterns, expected in cases:
            with self.subTest(length=length, width=width):
                observations, _ = _run_transfer(
                    length=length, width=width, mask=0,
                    patterns=patterns, max_cycles=240,
                )
                self.assertIsNotNone(observations["done_cycle"])
                self.assertEqual(observations["data"] & ((1 << length) - 1), expected)

    def test_unread_completion_holds_and_next_width_direction_is_separate(self):
        bus = _LaneBus(4)
        dut = Module()
        phy = LiteSPISDRPHYCore(
            bus.pads, None, None, "sys",
            io=bus, cs_delay=0, with_sdr_cs=False,
        )
        dut.submodules.phy = phy
        trace = {"first_pos": [], "first_neg": [], "second_pos": [], "second_neg": []}
        state = {"first_done": None, "second_done": None, "second_data": None,
                 "wait_ready_during_hold": None}

        def generator():
            yield phy.mode.storage.eq(0)
            yield phy.source.ready.eq(0)
            yield phy.cs.eq(1)
            for _ in range(8):
                yield

            # First command: five bits on four lines, write direction.
            yield phy.sink.len.eq(5)
            yield phy.sink.width.eq(4)
            yield phy.sink.mask.eq(0b1111)
            yield phy.sink.data.eq(0b10101)
            yield phy.sink.clk_div.eq(4)
            yield phy.sink.valid.eq(1)

            for cycle in range(120):
                if (yield phy.sink.ready):
                    yield phy.sink.valid.eq(0)
                if (yield phy.clkgen.posedge):
                    trace["first_pos"].append(cycle)
                if (yield phy.clkgen.negedge):
                    trace["first_neg"].append((cycle, (yield bus.dq_o), (yield bus.dq_oe)))
                if (yield phy.source.valid) and state["first_done"] is None:
                    state["first_done"] = cycle
                if state["first_done"] is not None and cycle > state["first_done"] + 12:
                    break
                yield

            self.assertEqual(len(trace["first_pos"]), 2)
            self.assertEqual(trace["first_neg"][-1], (
                trace["first_neg"][-1][0], 0b1000, 0b1000,
            ))

            # Submit the next narrow read while the first response is still unread.
            yield bus.dq_i.eq(0b10)
            yield phy.sink.len.eq(3)
            yield phy.sink.width.eq(2)
            yield phy.sink.mask.eq(0)
            yield phy.sink.data.eq(0)
            yield phy.sink.valid.eq(1)
            for _ in range(6):
                state["wait_ready_during_hold"] = (yield phy.sink.ready)
                yield
            self.assertEqual(state["wait_ready_during_hold"], 0)

            # Reading the first response releases the PHY for the waiting command.
            yield phy.source.ready.eq(1)
            second_accepted = False
            for cycle in range(160):
                if (yield phy.sink.ready):
                    second_accepted = True
                    yield phy.sink.valid.eq(0)
                if (yield phy.clkgen.posedge):
                    trace["second_pos"].append(cycle)
                if (yield phy.clkgen.negedge):
                    trace["second_neg"].append((cycle, (yield bus.dq_o), (yield bus.dq_oe)))
                if second_accepted and (yield phy.source.valid):
                    state["second_done"] = cycle
                    state["second_data"] = yield phy.source.data
                    break
                yield

        run_simulation(
            dut,
            generator(),
            special_overrides={SDROutput: _WireSDROutput, Instance: _IgnoreInstance},
        )

        self.assertIsNotNone(state["first_done"])
        self.assertIsNotNone(state["second_done"])
        self.assertEqual(len(trace["second_pos"]), 2)
        self.assertEqual([oe for _, _, oe in trace["second_neg"]], [0, 0])
        self.assertEqual(state["second_data"] & 0b111, 0b101)


if __name__ == "__main__":
    unittest.main()
