import unittest

import pyrtl
from pyrtl import ActivityScope, Boundary


def _two_counters_with_zero_output():
    """Two internal counters switching while the only external output stays zero."""
    pyrtl.reset_working_block()
    counter_a = pyrtl.Register(4, "counter_a")
    counter_b = pyrtl.Register(4, "counter_b")
    counter_a.next <<= counter_a + 1
    counter_b.next <<= counter_b + 7
    data_out = pyrtl.Output(1, "data_out")
    data_out <<= 0
    return counter_a, counter_b, data_out


class TestPhysicalNetlist(unittest.TestCase):
    def setUp(self):
        pyrtl.reset_working_block()

    def test_wire_aliases_share_one_physical_net(self):
        reg = pyrtl.Register(4, "reg")
        first = pyrtl.WireVector(4, "first")
        second = pyrtl.WireVector(4, "second")
        first <<= reg
        second <<= first

        netlist = pyrtl.PhysicalNetlist()
        for bit in range(4):
            self.assertEqual(
                netlist.net_for("reg", bit).id,
                netlist.net_for("first", bit).id,
            )
            self.assertEqual(
                netlist.net_for("reg", bit).id,
                netlist.net_for("second", bit).id,
            )
        # Many printed names, but only four physical register bits.
        self.assertEqual(
            len({netlist.net_for("reg", bit).id for bit in range(4)}),
            4,
        )

    def test_slice_and_concat_preserve_bit_identity(self):
        inp = pyrtl.Input(4, "inp")
        reg = pyrtl.Register(4, "reg")
        reg.next <<= inp
        lo = pyrtl.WireVector(2, "lo")
        hi = pyrtl.WireVector(2, "hi")
        lo <<= reg[0:2]
        hi <<= reg[2:4]
        merged = pyrtl.WireVector(4, "merged")
        merged <<= pyrtl.concat(hi, lo)
        out = pyrtl.Output(4, "out")
        out <<= merged

        netlist = pyrtl.PhysicalNetlist()
        for bit in range(4):
            self.assertEqual(
                netlist.net_for("reg", bit).id,
                netlist.net_for("merged", bit).id,
            )
            self.assertEqual(
                netlist.net_for("reg", bit).id,
                netlist.net_for("out", bit).id,
            )
        self.assertEqual(
            netlist.net_for("reg", 2).id,
            netlist.net_for("hi", 0).id,
        )

    def test_logic_gate_starts_a_new_physical_net(self):
        inp = pyrtl.Input(2, "inp")
        driven = pyrtl.WireVector(2, "driven")
        driven <<= inp + 1

        netlist = pyrtl.PhysicalNetlist()
        self.assertNotEqual(
            netlist.net_for("inp", 0).id,
            netlist.net_for("driven", 0).id,
        )
        self.assertIs(netlist.net_for("inp", 0).boundary, Boundary.INPUT)
        self.assertIs(
            netlist.net_for("driven", 0).boundary, Boundary.COMBINATIONAL
        )

    def test_aliases_are_explainable(self):
        reg = pyrtl.Register(2, "reg")
        view = pyrtl.WireVector(2, "view")
        view <<= reg
        netlist = pyrtl.PhysicalNetlist()
        aliases = netlist.aliases("reg", 0)
        self.assertIn("reg", aliases)
        self.assertIn("view", aliases)


class TestActivityProfiler(unittest.TestCase):
    def setUp(self):
        pyrtl.reset_working_block()

    def test_zero_output_still_measures_internal_activity(self):
        counter_a, counter_b, data_out = _two_counters_with_zero_output()
        sim = pyrtl.Simulation(register_value_map={counter_a: 3})
        profiler = pyrtl.ActivityProfiler()
        sim.tracer = profiler
        sim.step_multiple(nsteps=10)
        report = profiler.report()

        # The external output never moves, yet both internal counters are active.
        self.assertEqual(report.active_total, 42)
        self.assertEqual(
            report.toggles_for("counter_a")
            + report.toggles_for("counter_b"),
            42,
        )
        self.assertEqual(report.peak.toggles, 8)
        self.assertEqual(report.peak_cycle, 5)
        self.assertEqual(report.toggles_for("data_out"), 0)

    def test_aliased_signal_counted_once_after_output_resumes(self):
        inp = pyrtl.Input(2, "inp")
        reg = pyrtl.Register(2, "reg")
        reg.next <<= inp
        alias_one = pyrtl.WireVector(2, "alias_one")
        alias_two = pyrtl.WireVector(2, "alias_two")
        alias_one <<= reg
        alias_two <<= alias_one
        out = pyrtl.Output(2, "out")
        out <<= alias_two

        sim = pyrtl.Simulation()
        profiler = pyrtl.ActivityProfiler()
        sim.tracer = profiler
        for value in [1, 3, 2, 0, 1]:
            sim.step({"inp": value})
        report = profiler.report()

        register_toggles = report.toggles_for("reg")
        self.assertEqual(register_toggles, report.toggles_for("alias_one"))
        self.assertEqual(register_toggles, report.toggles_for("alias_two"))
        self.assertEqual(register_toggles, report.toggles_for("out"))

    def test_combinational_scope_separates_unselected_datapaths(self):
        counter_a, counter_b, _ = _two_counters_with_zero_output()
        sim = pyrtl.Simulation(register_value_map={counter_a: 3})
        profiler = pyrtl.ActivityProfiler(
            scope=ActivityScope.COMBINATIONAL
        )
        sim.tracer = profiler
        sim.step_multiple(nsteps=10)
        report = profiler.report()
        self.assertTrue(report.active_total > 0)
        self.assertEqual(
            set(report.by_boundary()), {Boundary.COMBINATIONAL}
        )

    def test_all_scope_is_sum_of_clocked_and_combinational(self):
        counter_a, _, _ = _two_counters_with_zero_output()

        def run(scope):
            sim = pyrtl.Simulation(register_value_map={counter_a: 3})
            profiler = pyrtl.ActivityProfiler(scope=scope)
            sim.tracer = profiler
            sim.step_multiple(nsteps=10)
            return profiler.report().active_total

        clocked = run(ActivityScope.CLOCKED)
        combinational = run(ActivityScope.COMBINATIONAL)
        everything = run(ActivityScope.ALL)
        self.assertEqual(everything, clocked + combinational)

    def test_reset_phase_is_reported_separately(self):
        counter_a, counter_b, _ = _two_counters_with_zero_output()
        sim = pyrtl.Simulation(register_value_map={counter_a: 3})
        profiler = pyrtl.ActivityProfiler(reset_cycles=2)
        sim.tracer = profiler
        sim.step_multiple(nsteps=10)
        report = profiler.report()

        self.assertEqual(
            [cycle.phase for cycle in report.cycles],
            ["reset"] + ["active"] * 8,
        )
        self.assertEqual(
            report.active_total + report.reset_total,
            report.total_toggles,
        )
        self.assertEqual(report.total_toggles, 42)
        # Reset transitions never leak into the active peak/totals.
        self.assertTrue(all(cycle.cycle >= 2 for cycle in report.active_cycles()))

    def test_window_bounds_memory_but_keeps_global_peak(self):
        counter_a, _, _ = _two_counters_with_zero_output()
        sim = pyrtl.Simulation(register_value_map={counter_a: 3})
        profiler = pyrtl.ActivityProfiler(window=3)
        sim.tracer = profiler
        sim.step_multiple(nsteps=10)
        report = profiler.report()

        self.assertEqual(len(report.cycles), 3)
        self.assertEqual(
            [cycle.cycle for cycle in report.cycles], [7, 8, 9]
        )
        self.assertEqual(report.peak.toggles, 8)
        self.assertEqual(report.peak_cycle, 5)

    def test_analyze_trace_matches_live_profiling(self):
        counter_a, counter_b, _ = _two_counters_with_zero_output()
        sim = pyrtl.Simulation(
            register_value_map={counter_a: 3},
            tracer=pyrtl.SimulationTrace(wires_to_track="all"),
        )
        sim.step_multiple(nsteps=10)
        report = pyrtl.analyze_trace(sim.tracer)
        self.assertEqual(report.active_total, 42)
        self.assertEqual(report.peak.toggles, 8)

    def test_fast_simulation_tracer_path(self):
        inp = pyrtl.Input(2, "inp")
        reg = pyrtl.Register(2, "reg")
        reg.next <<= inp
        sim = pyrtl.FastSimulation()
        profiler = pyrtl.ActivityProfiler()
        sim.tracer = profiler
        for value in [1, 2, 3, 0]:
            sim.step({"inp": value})
        report = profiler.report()
        self.assertEqual(
            report.cycle_totals(),
            [(1, 3), (2, 3), (3, 3)],
        )

    def test_grouping_by_clock_and_boundary(self):
        counter_a, _, _ = _two_counters_with_zero_output()
        sim = pyrtl.Simulation(register_value_map={counter_a: 3})
        profiler = pyrtl.ActivityProfiler(scope=ActivityScope.ALL)
        sim.tracer = profiler
        sim.step_multiple(nsteps=10)
        report = profiler.report()
        self.assertIn(pyrtl.DEFAULT_CLOCK, report.by_clock())
        self.assertIn(pyrtl.NO_CLOCK, report.by_clock())
        self.assertIn(Boundary.REGISTER, report.by_boundary())
        self.assertIn(Boundary.COMBINATIONAL, report.by_boundary())

    def test_hotspot_locates_specific_nets(self):
        counter_a, counter_b, _ = _two_counters_with_zero_output()
        sim = pyrtl.Simulation(register_value_map={counter_a: 3})
        profiler = pyrtl.ActivityProfiler()
        sim.tracer = profiler
        sim.step_multiple(nsteps=10)
        report = profiler.report()
        hottest = {net.name for net, _ in report.hottest_nets()}
        self.assertIn("counter_a[0]", hottest)
        self.assertIn("counter_b[0]", hottest)

    def test_undetermined_values_are_reported_not_guessed(self):
        inp = pyrtl.Input(1, "inp")
        out = pyrtl.Output(1, "out")
        out <<= inp
        profiler = pyrtl.ActivityProfiler()
        profiler.record({"inp": 0, "out": 0})  # baseline
        profiler.record({"inp": 1, "out": 1})  # real transition
        # An undetermined bit must not be counted as a zero or a toggle.
        profiler.record({"inp": None, "out": None})
        report = profiler.report()
        self.assertEqual(report.unknown_intervals, 1)
        # inp and out are folded onto one physical bit, so one unknown bit, not two.
        self.assertEqual(report.unknown_bits_total(), 1)
        self.assertEqual(report.active_total, 1)

    def test_constants_are_excluded_by_default(self):
        inp = pyrtl.Input(2, "inp")
        out = pyrtl.Output(2, "out")
        out <<= inp + pyrtl.Const(3, 2)
        profiler = pyrtl.ActivityProfiler(scope=ActivityScope.ALL)
        profiler.record({"inp": 0, "out": 3})
        profiler.record({"inp": 1, "out": 0})
        report = profiler.report()
        constant_nets = [
            net for net in report.netlist if net.boundary is Boundary.CONSTANT
        ]
        self.assertTrue(constant_nets)
        self.assertTrue(
            all(report.total_by_net.get(net.id, 0) == 0 for net in constant_nets)
        )

    def test_memory_read_port_is_a_distinct_physical_net(self):
        addr = pyrtl.Input(2, "addr")
        mem = pyrtl.MemBlock(bitwidth=4, addrwidth=2, name="mem")
        data = pyrtl.Output(4, "data")
        data <<= mem[addr]
        block = pyrtl.working_block()
        self.assertTrue(block.logic_subset("m"))
        netlist = pyrtl.PhysicalNetlist()
        # The asynchronous read data is not folded into the address input.
        self.assertNotEqual(
            netlist.net_for("addr", 0).id,
            netlist.net_for("data", 0).id,
        )
        self.assertIs(netlist.net_for("data", 0).boundary, Boundary.OUTPUT)


class TestReportComparison(unittest.TestCase):
    def setUp(self):
        pyrtl.reset_working_block()

    def test_pre_and_post_synthesis_peak_aligns(self):
        inp_a = pyrtl.Input(3, "a")
        inp_b = pyrtl.Input(3, "b")
        result = pyrtl.Output(4, "res")
        result <<= inp_a + inp_b
        original_block = pyrtl.working_block()

        stimuli = {"a": [1, 2, 3, 7, 0], "b": [4, 1, 6, 7, 3]}
        sim = pyrtl.Simulation(
            tracer=pyrtl.SimulationTrace(
                wires_to_track="all", block=original_block
            )
        )
        sim.step_multiple(provided_inputs=stimuli)
        original_report = pyrtl.analyze_trace(
            sim.tracer, block=original_block
        )

        pyrtl.synthesize()
        synthesized_block = pyrtl.optimize()
        synth_sim = pyrtl.Simulation(
            block=synthesized_block,
            tracer=pyrtl.SimulationTrace(
                wires_to_track="all", block=synthesized_block
            ),
        )
        synth_sim.step_multiple(provided_inputs=stimuli)
        synthesized_report = pyrtl.analyze_trace(
            synth_sim.tracer, block=synthesized_block
        )

        self.assertEqual(
            original_report.peak_cycle, synthesized_report.peak_cycle
        )
        self.assertEqual(
            original_report.peak.toggles, synthesized_report.peak.toggles
        )
        comparison = original_report.compare(synthesized_report)
        self.assertTrue(comparison["mapping"])
        for net_id, other_id in comparison["mapping"].items():
            self.assertEqual(
                comparison["self"][net_id],
                comparison["other"][other_id],
            )


if __name__ == "__main__":
    unittest.main()
