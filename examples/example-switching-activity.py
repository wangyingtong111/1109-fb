# Example: Switching-activity analysis for a dynamic power budget.
import pyrtl


# Two internal counters keep switching even though the only external output is tied
# to zero. A report based purely on outputs would claim there is no activity at all.
pyrtl.reset_working_block()
counter_a = pyrtl.Register(4, "counter_a")
counter_b = pyrtl.Register(4, "counter_b")
counter_a.next <<= counter_a + 1
counter_b.next <<= counter_b + 7

data_out = pyrtl.Output(1, "data_out")
data_out <<= 0

# Two named views of the same register value. They add printed names but not a real
# signal: after connectivity folding they share one physical net.
view_one = pyrtl.WireVector(4, "view_one")
view_two = pyrtl.WireVector(4, "view_two")
view_one <<= counter_a
view_two <<= view_one

sim = pyrtl.Simulation(register_value_map={counter_a: 3})
profiler = pyrtl.ActivityProfiler(window=4)
sim.tracer = profiler
sim.step_multiple(nsteps=10)

report = profiler.report()
print(report.format_report())
print()
print("Aliases sharing counter_a[0]:", profiler.netlist.aliases("counter_a", 0))
print("Per-cycle toggles (retained window):", report.cycle_totals())
print("Hottest nets on the peak cycle:",
      [(net.name, count) for net, count in report.hottest_nets(4)])

# The unselected combinational datapaths can be metered on their own.
comb_sim = pyrtl.Simulation(register_value_map={counter_a: 3})
comb_profiler = pyrtl.ActivityProfiler(scope=pyrtl.ActivityScope.COMBINATIONAL)
comb_sim.tracer = comb_profiler
comb_sim.step_multiple(nsteps=10)
print("Combinational-only toggles:", comb_profiler.report().active_total)
