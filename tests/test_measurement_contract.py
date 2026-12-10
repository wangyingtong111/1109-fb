import os
import re
import subprocess
import tempfile
import unittest

from amaranth.back import verilog
from amaranth.hdl import Fragment
from amaranth.lib.measurement import Measurement, MeasurementModule
from amaranth.sim import Period, Simulator


def run_simulation(dut, testbench, *, domain="sync"):
    simulator = Simulator(dut)
    simulator.add_clock(Period(MHz=1), domain=domain)
    simulator.add_testbench(testbench)
    simulator.run()


def ports(dut):
    result = [
        dut.enable, dut.pause, dut.reset, dut.clear_statistics,
        dut.input_valid, dut.input_data, dut.input_ready,
        dut.output_valid, dut.output_data, dut.output_ack,
        dut.count, dut.accepted_count, dut.published_count,
    ]
    result.append(dut.clock_domain.clk)
    if dut.clock_domain.rst is not None:
        result.append(dut.clock_domain.rst)
    return result


class MeasurementContractTestCase(unittest.TestCase):
    def test_aliases_and_distinct_state(self):
        dut = Measurement(data_width=4, count_width=8)
        self.assertIs(dut.en, dut.enable)
        self.assertIs(dut.rst, dut.reset)
        self.assertIs(dut.ack, dut.output_ack)
        self.assertIs(dut.statistics, dut.count)
        self.assertIsNot(dut.output_data, dut.count)
        self.assertTrue(issubclass(MeasurementModule, Measurement))
        Fragment.get(dut, None)

    def test_back_to_back_inputs_have_two_cycle_latency(self):
        dut = Measurement(data_width=8, count_width=16)
        values = [0x11, 0x22, 0x33, 0x44]
        observed = []

        async def testbench(ctx):
            ctx.set(dut.enable, 1)
            ctx.set(dut.pause, 0)
            ctx.set(dut.reset, 0)
            ctx.set(dut.clear_statistics, 0)
            ctx.set(dut.output_ack, 1)
            await ctx.tick()

            for index, value in enumerate(values):
                ctx.set(dut.input_valid, 1)
                ctx.set(dut.input_data, value)
                await ctx.tick()
                observed.append((
                    ctx.get(dut.output_valid),
                    ctx.get(dut.output_data),
                    ctx.get(dut.count),
                ))

            ctx.set(dut.input_valid, 0)
            await ctx.tick()
            observed.append((
                ctx.get(dut.output_valid),
                ctx.get(dut.output_data),
                ctx.get(dut.count),
            ))
            await ctx.tick()

        run_simulation(dut, testbench)

        self.assertEqual(observed[0], (0, 0x00, 1))
        self.assertEqual(observed[1], (1, values[0], 2))
        self.assertEqual(observed[2], (1, values[1], 3))
        self.assertEqual(observed[3], (1, values[2], 4))
        self.assertEqual(observed[4], (1, values[3], 4))
        self.assertEqual(dut.count.init, 0)

    def test_output_clear_keeps_statistics_and_recovers_in_two_cycles(self):
        dut = Measurement(data_width=8, count_width=16)
        recovery = []

        async def testbench(ctx):
            ctx.set(dut.output_ack, 1)
            for value in [10, 20, 30]:
                ctx.set(dut.input_valid, 1)
                ctx.set(dut.input_data, value)
                await ctx.tick()
            ctx.set(dut.input_valid, 0)
            for _ in range(3):
                await ctx.tick()

            self.assertEqual(ctx.get(dut.count), 3)
            self.assertEqual(ctx.get(dut.accepted_count), 3)
            self.assertEqual(ctx.get(dut.published_count), 3)
            self.assertEqual(ctx.get(dut.output_valid), 0)
            self.assertEqual(ctx.get(dut.output_data), 30)

            ctx.set(dut.reset, 1)
            await ctx.tick()
            ctx.set(dut.reset, 0)
            self.assertEqual(ctx.get(dut.output_valid), 0)
            self.assertEqual(ctx.get(dut.output_data), 0)
            self.assertEqual(ctx.get(dut.count), 3)

            ctx.set(dut.input_valid, 1)
            ctx.set(dut.input_data, 0x55)
            await ctx.tick()
            recovery.append((ctx.get(dut.output_valid), ctx.get(dut.output_data)))

            ctx.set(dut.input_data, 0x66)
            await ctx.tick()
            recovery.append((ctx.get(dut.output_valid), ctx.get(dut.output_data)))

            ctx.set(dut.input_valid, 0)
            await ctx.tick()
            recovery.append((ctx.get(dut.output_valid), ctx.get(dut.output_data)))

            self.assertEqual(ctx.get(dut.count), 5)

            ctx.set(dut.output_ack, 0)
            await ctx.tick()
            held_output = (ctx.get(dut.output_valid), ctx.get(dut.output_data))

            ctx.set(dut.clear_statistics, 1)
            await ctx.tick()
            ctx.set(dut.clear_statistics, 0)
            self.assertEqual(ctx.get(dut.count), 0)
            self.assertEqual(ctx.get(dut.accepted_count), 0)
            self.assertEqual(ctx.get(dut.published_count), 0)
            self.assertEqual((ctx.get(dut.output_valid), ctx.get(dut.output_data)),
                             held_output)

        run_simulation(dut, testbench)
        self.assertEqual(recovery[0], (0, 0x00))
        self.assertEqual(recovery[1], (1, 0x55))
        self.assertEqual(recovery[2], (1, 0x66))

    def test_pause_holds_output_and_statistics(self):
        dut = Measurement(data_width=8, count_width=16)

        async def testbench(ctx):
            ctx.set(dut.output_ack, 0)
            ctx.set(dut.input_valid, 1)
            ctx.set(dut.input_data, 0x77)
            await ctx.tick()
            ctx.set(dut.input_valid, 0)
            await ctx.tick()
            self.assertEqual((ctx.get(dut.output_valid), ctx.get(dut.output_data)),
                             (1, 0x77))
            self.assertEqual(ctx.get(dut.count), 1)

            ctx.set(dut.pause, 1)
            ctx.set(dut.input_valid, 1)
            ctx.set(dut.input_data, 0x88)
            ctx.set(dut.output_ack, 1)
            for _ in range(4):
                await ctx.tick()
                self.assertEqual((ctx.get(dut.output_valid), ctx.get(dut.output_data)),
                                 (1, 0x77))
                self.assertEqual(ctx.get(dut.count), 1)
                self.assertEqual(ctx.get(dut.published_count), 0)

            ctx.set(dut.pause, 0)
            ctx.set(dut.input_valid, 0)
            ctx.set(dut.output_ack, 1)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.published_count), 1)
            self.assertEqual(ctx.get(dut.count), 1)

        run_simulation(dut, testbench)

    def test_equal_values_have_independent_readable_state(self):
        dut = Measurement(data_width=8, count_width=8)

        async def testbench(ctx):
            ctx.set(dut.output_ack, 0)
            ctx.set(dut.input_valid, 1)
            ctx.set(dut.input_data, 1)
            await ctx.tick()
            ctx.set(dut.input_valid, 0)
            await ctx.tick()

            self.assertIsNot(dut.output_data, dut.count)
            self.assertEqual(ctx.get(dut.output_valid), 1)
            self.assertEqual(ctx.get(dut.output_data), 1)
            self.assertEqual(ctx.get(dut.count), 1)

            ctx.set(dut.reset, 1)
            await ctx.tick()
            ctx.set(dut.reset, 0)
            self.assertEqual((ctx.get(dut.output_valid), ctx.get(dut.output_data)),
                             (0, 0))
            self.assertEqual(ctx.get(dut.count), 1)

        run_simulation(dut, testbench)

    def test_native_sync_reset_preserves_reset_less_counts(self):
        dut = Measurement(data_width=8, count_width=16)

        async def testbench(ctx):
            ctx.set(dut.output_ack, 1)
            for value in [1, 2]:
                ctx.set(dut.input_valid, 1)
                ctx.set(dut.input_data, value)
                await ctx.tick()
            ctx.set(dut.input_valid, 0)
            for _ in range(3):
                await ctx.tick()
            self.assertEqual(ctx.get(dut.count), 2)

            ctx.set(dut.clock_domain.rst, 1)
            await ctx.tick()
            ctx.set(dut.clock_domain.rst, 0)
            self.assertEqual(ctx.get(dut.output_valid), 0)
            self.assertEqual(ctx.get(dut.output_data), 0)
            self.assertEqual(ctx.get(dut.count), 2)

            ctx.set(dut.input_valid, 1)
            ctx.set(dut.input_data, 0xAB)
            await ctx.tick()
            ctx.set(dut.input_data, 0xCD)
            await ctx.tick()
            self.assertEqual((ctx.get(dut.output_valid), ctx.get(dut.output_data)),
                             (1, 0xAB))

        run_simulation(dut, testbench)

    def test_reset_less_domain_uses_explicit_clear(self):
        dut = Measurement(data_width=8, count_width=16,
                          domain="meas", reset_less_domain=True)
        self.assertIsNone(dut.clock_domain.rst)

        async def testbench(ctx):
            ctx.set(dut.output_ack, 1)
            ctx.set(dut.input_valid, 1)
            ctx.set(dut.input_data, 0x12)
            await ctx.tick(dut.domain)
            ctx.set(dut.input_valid, 0)
            await ctx.tick(dut.domain)
            self.assertEqual((ctx.get(dut.output_valid), ctx.get(dut.output_data)),
                             (1, 0x12))
            self.assertEqual(ctx.get(dut.count), 1)

            ctx.set(dut.clear, 1)
            await ctx.tick(dut.domain)
            ctx.set(dut.clear, 0)
            self.assertEqual((ctx.get(dut.output_valid), ctx.get(dut.output_data)),
                             (0, 0x00))
            self.assertEqual(ctx.get(dut.count), 1)

            ctx.set(dut.input_valid, 1)
            ctx.set(dut.input_data, 0x34)
            await ctx.tick(dut.domain)
            ctx.set(dut.input_data, 0x56)
            await ctx.tick(dut.domain)
            self.assertEqual((ctx.get(dut.output_valid), ctx.get(dut.output_data)),
                             (1, 0x34))
            self.assertEqual(ctx.get(dut.count), 3)

        run_simulation(dut, testbench, domain="meas")

    def test_verilog_synthesis_has_no_latches(self):
        dut = Measurement(data_width=4, count_width=8)
        rtl = verilog.convert(dut, name="measurement", ports=ports(dut))
        with tempfile.NamedTemporaryFile("w", suffix=".v", delete=False,
                                         encoding="utf-8") as source:
            source.write(rtl)
            source_path = source.name
        try:
            result = subprocess.run(
                ["yosys", "-p",
                 f"read_verilog {source_path}; synth -top measurement -noabc -latches error; stat"],
                capture_output=True, text=True, timeout=60,
                env={**os.environ, "AMARANTH_USE_YOSYS": "system"},
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            combined_output = result.stdout + result.stderr
            self.assertNotIn("$dlatch", combined_output)
            self.assertRegex(combined_output, r"DFF|\$dff", re.IGNORECASE)
        finally:
            os.unlink(source_path)


if __name__ == "__main__":
    unittest.main()
