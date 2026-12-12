import unittest
import os
import tempfile
import sys
import subprocess

from migen.sim.vcd import VCDWriter


class _FakeSignal:
    """A signal-like object with a fully controlled backtrace.

    The VCD writer only needs the identity, width, reset value, name
    override and backtrace of a signal; using fakes keeps the hierarchy
    tests independent of the source-location based tracer.
    """
    def __init__(self, name, backtrace, reset=0, width=1, name_override=None):
        self.duid = id(self)
        self.name_override = name_override
        self.backtrace = backtrace
        self.nbits = width
        self.signed = False
        self.related = None
        self.variable = False
        self.attr = set()

        class _Reset:
            def __init__(self, value):
                self.value = value

        self.reset = _Reset(reset)

    def __len__(self):
        return self.nbits

    def __hash__(self):
        return id(self)


# Backtraces as produced by the tracer, with the adjacent same-name DUT pair
# (class frame followed by variable frame) marking the design root.
BT_A = [("dut", 0), ("top", 0), ("top", 0), ("a", 0),
        ("leaf", 0), ("sample", 0)]
BT_B = [("dut", 0), ("top", 1), ("top", 0), ("b", 0),
        ("leaf", 1), ("sample", 1)]
BT_NESTED = [("dut", 0), ("top", 2), ("top", 0), ("m", 0),
             ("middle", 0), ("sub", 0), ("leaf", 2), ("sample", 2)]


# A self-contained simulation program run in a clean subprocess so the signal
# tracer does not pick up pytest's call frames when building backtraces.
_CHILD_PROGRAM = r'''
import sys
from migen.fhdl.module import Module
from migen.fhdl.structure import Signal
from migen.fhdl.tools import list_signals
from migen.sim.core import Simulator


class Leaf(Module):
    def __init__(self, reset):
        self.sample = Signal(reset=reset)


class Top(Module):
    def __init__(self):
        self.a = Leaf(1)
        self.b = Leaf(0)
        self.held = Signal(reset=1)
        self.comb += self.held.eq(1)
        self.sync += self.a.sample.eq(0)
        self.sync += self.b.sample.eq(1)


mode, path = sys.argv[1], sys.argv[2]
dut = Top()
fragment = dut.get_fragment()

if mode == "full":
    sim = Simulator(fragment, (lambda: (yield))(), vcd_name=path)
else:
    selected = [
        s for s in sorted(list_signals(fragment), key=lambda x: x.duid)
        if any(name == "a" for name, _ in s.backtrace)
    ]
    sim = Simulator(fragment, (lambda: (yield))(),
                    vcd_name=path, vcd_signals=selected)
sim.run()
sim.close()
'''


def _run_child(mode, path):
    subprocess.check_call(
        [sys.executable, "-c", _CHILD_PROGRAM, mode, path])


class VcdWriter(unittest.TestCase):

    def get_file_path(self, dir):
        return os.path.join(dir, self.id() + ".vcd")

    def check_expectation(self, filename, expectation):
        self.vcd.close()
        with open(filename, 'r') as f:
            self.assertMultiLineEqual(expectation, f.read())

    def test_empty(self):

        expected_content = (
            "$dumpvars\n"
            "$end\n"
        )

        with tempfile.TemporaryDirectory() as dir:
            filename = self.get_file_path(dir)
            self.vcd = VCDWriter(filename)
            self.check_expectation(filename, expected_content)

    def test_module_name(self):

        expected_content = (
            "$scope module name1 $end\n"
            "$enddefinitions $end\n"
            "$dumpvars\n"
            "$end\n"
        )

        with tempfile.TemporaryDirectory() as dir:
            filename = self.get_file_path(dir)
            self.vcd = VCDWriter(filename, module_name="name1")
            self.check_expectation(filename, expected_content)

    def _write(self, writer, path):
        writer.close()
        with open(path) as f:
            return f.read()

    def test_hierarchical_same_leaf_name(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "h.vcd")
            a = _FakeSignal("sample", BT_A, reset=1)
            b = _FakeSignal("sample", BT_B, reset=0)
            writer = VCDWriter(path, module_name="top",
                               signals=[a, b], root_name="top")
            content = self._write(writer, path)

            self.assertIn("$scope module a $end\n$var wire 1 ! sample $end",
                          content)
            self.assertIn("$scope module b $end\n$var wire 1 \" sample $end",
                          content)
            # Both signals keep their real owning scope and distinct codes.
            self.assertEqual(content.count("$var wire 1"), 2)

    def test_hierarchical_two_level_nesting(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "n.vcd")
            sig = _FakeSignal("sample", BT_NESTED, reset=1)
            writer = VCDWriter(path, module_name="top",
                               signals=[sig], root_name="top")
            content = self._write(writer, path)
            self.assertIn(
                "$scope module m $end\n"
                "$scope module sub $end\n"
                "$var wire 1 ! sample $end\n"
                "$upscope $end\n"
                "$upscope $end", content)

    def test_initial_values_in_dumpvars(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "i.vcd")
            held = _FakeSignal("sample", BT_A, reset=1)
            writer = VCDWriter(path, module_name="top",
                               signals=[held], root_name="top")
            # The signal keeps its non-zero reset value and never changes.
            writer.delay(10)
            content = self._write(writer, path)

            dumpvars = content.split("$dumpvars\n", 1)[1].split("$end", 1)[0]
            self.assertEqual("1!\n", dumpvars)
            # A held signal produces no body change after the timestamp.
            self.assertNotIn("1!\n#10", content)

    def test_time_zero_and_same_timestamp_changes(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "t.vcd")
            a = _FakeSignal("sample", BT_A, reset=0)
            b = _FakeSignal("sample", BT_B, reset=1)
            writer = VCDWriter(path, module_name="top",
                               signals=[a, b], root_name="top")
            writer.delay(5)
            # Two changes at the same timestamp, ordered and distinct from the
            # reset values so they survive change deduplication.
            writer.set(a, 1)
            writer.set(b, 0)
            content = self._write(writer, path)

            dumpvars = content.split("$dumpvars\n", 1)[1].split("$end", 1)[0]
            self.assertEqual("1!\n0\"\n", dumpvars)
            self.assertIn("#0\n#5\n1!\n0\"\n", content)

    def test_pre_clock_write_updates_time_zero_value(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "p.vcd")
            a = _FakeSignal("sample", BT_A, reset=0)
            b = _FakeSignal("sample", BT_B, reset=0)
            writer = VCDWriter(path, module_name="top",
                               signals=[a, b], root_name="top")
            # A write before any clock advance redefines the time-zero value;
            # it must appear in $dumpvars and never in the timed body.
            writer.set(b, 1)
            writer.delay(5)
            content = self._write(writer, path)

            dumpvars = content.split("$dumpvars\n", 1)[1].split("$end", 1)[0]
            self.assertEqual("0!\n1\"\n", dumpvars)
            body = content.split("$dumpvars\n", 1)[1].split("$end\n", 1)[1]
            self.assertNotIn("1\"", body)

    def test_only_selected_signals_are_traced(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "s.vcd")
            a = _FakeSignal("sample", BT_A, reset=1)
            b = _FakeSignal("sample", BT_B, reset=0)
            writer = VCDWriter(path, module_name="top",
                               signals=[a], root_name="top")
            writer.delay(5)
            writer.set(b, 1)  # not part of the selection: must be ignored
            content = self._write(writer, path)

            self.assertNotIn("scope module b", content)
            self.assertEqual(content.count("$var"), 1)

    def test_flat_mode_keeps_legacy_names(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "f.vcd")
            a = _FakeSignal("sample", BT_A, reset=1)
            b = _FakeSignal("sample", BT_B, reset=0)
            writer = VCDWriter(path, module_name="top",
                               signals=[a, b], hierarchical=False)
            content = self._write(writer, path)
            self.assertIn("$var wire 1 ! a_sample $end", content)
            self.assertIn("$var wire 1 \" b_sample $end", content)

    def test_dynamic_registration_without_selection(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "d.vcd")
            sig = _FakeSignal("sample", BT_A, reset=0)
            writer = VCDWriter(path)
            writer.set(sig, 1)
            writer.delay(5)
            content = self._write(writer, path)
            self.assertIn("$var wire 1 ! sample $end", content)
            self.assertIn("$dumpvars\n1!\n$end", content)

    def test_held_signal_only_accumulates_timestamps(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "h.vcd")
            sig = _FakeSignal("sample", BT_A, reset=1)
            writer = VCDWriter(path, module_name="top",
                               signals=[sig], root_name="top")
            # A long stable window (10x another window's length) must not add
            # any value record: only the necessary timestamps are emitted.
            for _ in range(100):
                writer.delay(10)
            content = self._write(writer, path)

            body = content.split("$dumpvars\n", 1)[1].split("$end\n", 1)[1]
            value_lines = [line for line in body.splitlines()
                           if not line.startswith("#")]
            self.assertEqual(value_lines, [])
            self.assertIn("#1000\n", body)

    def test_multi_signal_change_order_is_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "o.vcd")
            a = _FakeSignal("sample", BT_A, reset=0)
            b = _FakeSignal("sample", BT_B, reset=0)
            writer = VCDWriter(path, module_name="top",
                               signals=[a, b], root_name="top")
            writer.delay(10)
            writer.set(a, 1)
            writer.set(b, 1)
            writer.delay(10)
            writer.set(b, 0)
            writer.set(a, 0)
            content = self._write(writer, path)
            body = content.split("$end\n", 1)[1]
            # Within each timestamp the per-signal write order is retained.
            self.assertIn("#10\n1!\n1\"\n", body)
            self.assertIn("#20\n0\"\n0!\n", body)


class VcdSimulator(unittest.TestCase):
    def test_end_to_end_hierarchical(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sim.vcd")
            _run_child("full", path)
            with open(path) as f:
                content = f.read()
            self.assertIn("$scope module a $end", content)
            self.assertIn("$scope module b $end", content)
            self.assertEqual(content.count("sample $end"), 2)
            # The held non-zero reset signal is present in the dump.
            self.assertIn("held $end", content)

    def test_end_to_end_selection_isolation(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "sel.vcd")
            _run_child("selection", path)
            with open(path) as f:
                content = f.read()
            self.assertIn("$scope module a $end", content)
            self.assertNotIn("scope module b", content)
            self.assertEqual(content.count("$var"), 1)
