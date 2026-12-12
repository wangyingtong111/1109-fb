Simulating a Migen design
#########################

Migen allows you to easily simulate your FHDL design and interface it with arbitrary Python code. The simulator is written in pure Python and interprets the FHDL structure directly without using an external Verilog simulator.

Migen lets you write testbenches using Python's generator functions. Such testbenches execute concurrently with the FHDL simulator, and communicate with it using the ``yield`` statement. There are four basic patterns:

    #. Reads: the state of the signal at the current time can be queried using ``(yield signal)``;
    #. Writes: the state of the signal after the next clock cycle can be set using ``(yield signal.eq(value))``;
    #. Clocking: simulation can be advanced by one clock cycle using ``yield``;
    #. Composition: control can be transferred to another testbench function using ``yield from run_other()``.

A testbench can be run using the ``run_simulation`` function from ``migen.sim``; ``run_simulation(dut, bench)`` runs the generator function ``bench`` against the logic defined in an FHDL module ``dut``.

Passing the ``vcd_name="file.vcd"`` argument to ``run_simulation`` will cause it to write a VCD
dump of the signals inside ``dut`` to ``file.vcd``.

For a ``Module`` design, the dump follows the real submodule instance tree.  Signals with the
same leaf name in different instances are therefore declared in separate nested
``$scope`` blocks and remain unambiguous through their instance path.  Power-on values,
including non-zero reset values of signals that never change, are written to the
``$dumpvars`` section.  Time markers are written only when a traced signal changes at a new
simulation time, while changes committed at the same time share one marker and keep a
deterministic order.

Use ``vcd_signals`` to export only a signal, a ``Record``, or a nested iterable of signals.
When only one branch is selected, same-named signals from other branches are omitted.  Pass
``vcd_hierarchical=False`` to keep the historical flat output with namespace-disambiguated
names such as ``sample0`` and ``sample1``.  A raw FHDL fragment also uses the flat layout by
default.  The lower-level ``migen.sim.vcd.VCDWriter`` two-argument call remains compatible
with the original flat writer; hierarchical output can additionally be configured with
``module``/``signals``, an explicit ``hierarchy`` mapping, or ``VCDWriter.add_signal``.

Examples
********

For example, consider this module::

  class ORGate(Module):
    def __init__(self):
      self.a = Signal()
      self.b = Signal()
      self.x = Signal()

      ###

      self.comb += self.x.eq(self.a | self.b)

It could be simulated together with the following testbench::

  dut = ORGate()

  def testbench():
    yield dut.a.eq(0)
    yield dut.b.eq(0)
    yield
    assert (yield dut.x) == 0

    yield dut.a.eq(0)
    yield dut.b.eq(1)
    yield
    assert (yield dut.x) == 1

  run_simulation(dut, testbench())

This is, of course, quite verbose, and individual steps can be factored into a separate function::

  dut = ORGate()

  def check_case(a, b, x):
    yield dut.a.eq(a)
    yield dut.b.eq(b)
    yield
    assert (yield dut.x) == x

  def testbench():
    yield from check_case(0, 0, 0)
    yield from check_case(0, 1, 1)
    yield from check_case(1, 0, 1)
    yield from check_case(1, 1, 1)

  run_simulation(dut, testbench())

Pitfalls
********

There are, unfortunately, some basic mistakes that can produce very puzzling results.

When calling other testbenches, it is important to not forget the ``yield from``. If it is omitted, the call would silently do nothing.

When writing to a signal, it is important that nothing else should drive the signal concurrently. If that is not the case, the write would silently do nothing.
