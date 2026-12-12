import os
import re
import tempfile
import unittest
from pathlib import Path

from migen import Module, Signal, run_simulation
from migen.fhdl import verilog
from migen.sim.vcd import VCDWriter, flatten_signals


class VcdReader:
    def __init__(self, text):
        self.text = text
        self.vars = {}
        self.code_paths = {}
        self.dump = {}
        self.events = []
        self._parse(text)

    def _decode_value(self, line, codes):
        if line.startswith("b"):
            bits, code = line.split()
            return code, int(bits[1:], 2)
        for code in sorted(codes, key=len, reverse=True):
            if line.endswith(code):
                return code, int(line[:-len(code)])
        raise ValueError("cannot decode VCD value: {!r}".format(line))

    def _parse(self, text):
        stack = []
        current_time = 0
        in_dumpvars = False
        codes = set()
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith("$scope"):
                stack.append(line.split()[2])
            elif line == "$upscope $end":
                stack.pop()
            elif line.startswith("$var"):
                parts = line.split()
                width, code, name = int(parts[2]), parts[3], parts[4]
                path = tuple(stack + [name])
                self.vars[path] = code
                self.code_paths[code] = path
                codes.add(code)
            elif line == "$dumpvars":
                in_dumpvars = True
            elif line == "$end" and in_dumpvars:
                in_dumpvars = False
            elif line.startswith("#"):
                current_time = int(line[1:])
            elif line.startswith("$"):
                continue
            else:
                code, value = self._decode_value(line, codes)
                if in_dumpvars:
                    self.dump[code] = value
                else:
                    self.events.append((current_time, code, value))

    def events_for(self, code):
        return [(time, value) for time, event_code, value in self.events
                if event_code == code]

    def batches(self):
        batches = {}
        for time, code, value in self.events:
            batches.setdefault(time, []).append((code, value))
        return batches


def cycles(count):
    def generator():
        for _ in range(count):
            yield
    return generator()


def sibling_design():
    design = Module()
    design.submodules.left = left = Module()
    design.submodules.right = right = Module()
    left.sample = Signal(3, reset=4, name="sample")
    right.sample = Signal(3, reset=2, name="sample")
    left.sync += left.sample.eq(left.sample + 1)
    right.sync += right.sample.eq(right.sample)
    return design, left, right


def run_vcd(testcase, design, testbench, **kwargs):
    temporary = tempfile.TemporaryDirectory()
    testcase.addCleanup(temporary.cleanup)
    filename = os.path.join(temporary.name, "capture.vcd")
    run_simulation(design, testbench, vcd_name=filename, **kwargs)
    text = Path(filename).read_text(encoding="ascii")
    return VcdReader(text), text, filename


class Leaf(Module):
    def __init__(self, reset):
        self.sample = Signal(3, reset=reset)
        self.sync += self.sample.eq(self.sample + 1)


class Middle(Module):
    def __init__(self, reset):
        self.leaf = Leaf(reset)
        self.submodules.leaf = self.leaf
        self.shared_sample = self.leaf.sample


class NestedTop(Module):
    def __init__(self):
        self.mid = Middle(5)
        self.submodules.mid = self.mid
        self.top_alias = self.mid.leaf.sample


class HierarchicalVcdTests(unittest.TestCase):
    def test_sibling_names_paths_initial_values_and_samples(self):
        design, _left, _right = sibling_design()
        reader, text, _path = run_vcd(self, design, cycles(8))

        left_path = ("Module", "left", "sample")
        right_path = ("Module", "right", "sample")
        self.assertIn(left_path, reader.vars)
        self.assertIn(right_path, reader.vars)
        left_code = reader.vars[left_path]
        right_code = reader.vars[right_path]
        self.assertNotEqual(left_code, right_code)
        self.assertEqual(reader.dump[left_code], 4)
        self.assertEqual(reader.dump[right_code], 2)
        self.assertEqual(reader.events_for(right_code), [])

        left_events = reader.events_for(left_code)
        self.assertEqual([time for time, _value in left_events],
                         [5, 15, 25, 35, 45, 55, 65, 75, 85])
        self.assertEqual([value for _time, value in left_events],
                         [5, 6, 7, 0, 1, 2, 3, 4, 5])
        self.assertEqual(text.count("$scope module"), text.count("$upscope $end"))
        self.assertIn("$enddefinitions $end", text)

    def test_selecting_one_branch_excludes_other_names(self):
        design, _left, right = sibling_design()
        reader, text, _path = run_vcd(
            self, design, cycles(4), vcd_signals=[right.sample])
        self.assertEqual(list(reader.vars), [("Module", "right", "sample")])
        code = reader.vars[("Module", "right", "sample")]
        self.assertEqual(reader.dump[code], 2)
        self.assertEqual(reader.events_for(code), [])
        self.assertNotIn("$scope module left", text)
        self.assertNotIn("sample0", text)
        self.assertNotIn("sample1", text)

        design, left, _right = sibling_design()
        reader, _text, _path = run_vcd(
            self, design, cycles(4), vcd_signals=[left.sample])
        code = reader.vars[("Module", "left", "sample")]
        self.assertEqual(reader.dump[code], 4)
        self.assertEqual([value for _time, value in reader.events_for(code)],
                         [5, 6, 7, 0, 1])

    def test_signal_referenced_through_two_levels_is_declared_once(self):
        reader, _text, _path = run_vcd(self, NestedTop(), cycles(3))
        sample_paths = [path for path in reader.vars if path[-1] == "sample"]
        self.assertEqual(sample_paths, [("NestedTop", "mid", "leaf", "sample")])
        code = reader.vars[sample_paths[0]]
        self.assertEqual(reader.dump[code], 5)
        values = [value for _time, value in reader.events_for(code)]
        self.assertEqual(values[:3], [6, 7, 0])
        self.assertEqual(values[-1], 1)

    def test_simultaneous_changes_share_marker_and_keep_order(self):
        design = Module()
        design.submodules.unit = unit = Module()
        alpha = Signal(2, reset=0, name="alpha")
        beta = Signal(2, reset=0, name="beta")
        unit.alpha = alpha
        unit.beta = beta
        unit.sync += [alpha.eq(alpha + 1), beta.eq(beta + 2)]

        reader, _text, _path = run_vcd(
            self, design, cycles(2), vcd_signals=[alpha, beta])
        alpha_code = reader.vars[("Module", "unit", "alpha")]
        beta_code = reader.vars[("Module", "unit", "beta")]
        batches = reader.batches()
        self.assertEqual(batches[5], [(alpha_code, 1), (beta_code, 2)])
        self.assertEqual(batches[15], [(alpha_code, 2), (beta_code, 0)])
        self.assertEqual(reader.events_for(alpha_code),
                         [(5, 1), (15, 2), (25, 3)])
        self.assertEqual(reader.events_for(beta_code),
                         [(5, 2), (15, 0), (25, 2)])

    def test_hierarchy_is_deterministic_across_runs(self):
        texts = []
        for _ in range(2):
            design, _left, _right = sibling_design()
            _reader, text, _path = run_vcd(self, design, cycles(4))
            texts.append(text)
        self.assertEqual(texts[0], texts[1])

    def test_quiet_windows_emit_only_necessary_markers(self):
        with tempfile.TemporaryDirectory() as directory:
            filename = os.path.join(directory, "quiet.vcd")
            writer = VCDWriter(filename)
            busy = Signal(4, reset=0, name="busy")
            quiet = Signal(4, reset=7, name="quiet")
            writer.add_signal(busy, path=("block",), name="busy")
            writer.add_signal(quiet, path=("block",), name="quiet")
            writer.set(quiet, 7)
            writer.delay(10)
            writer.set(busy, 1)
            writer.flush()
            writer.delay(10)
            writer.flush()
            writer.delay(10)
            writer.set(busy, 2)
            writer.close()
            text = Path(filename).read_text(encoding="ascii")

        reader = VcdReader(text)
        busy_code = reader.vars[("top", "block", "busy")]
        quiet_code = reader.vars[("top", "block", "quiet")]
        self.assertEqual(reader.dump[quiet_code], 7)
        self.assertEqual(reader.events_for(quiet_code), [])
        self.assertEqual(reader.events_for(busy_code), [(10, 1), (30, 2)])
        markers = re.findall(r"^#\d+$", text, flags=re.MULTILINE)
        self.assertEqual(markers, ["#0", "#10", "#30"])

    def test_flat_output_keeps_legacy_names_and_values(self):
        design, _left, _right = sibling_design()
        reader, text, _path = run_vcd(
            self, design, cycles(4), vcd_hierarchical=False)
        self.assertIn("$scope module Module $end", text)
        self.assertIn("$var wire 3 ! sample0 $end", text)
        self.assertIn('$var wire 3 " sample1 $end', text)
        self.assertIn("$dumpvars\nb100 !\nb010 \"", text)
        self.assertNotIn("$scope module left", text)
        self.assertEqual(reader.dump[reader.vars[("Module", "sample0")]], 4)
        self.assertEqual(reader.dump[reader.vars[("Module", "sample1")]], 2)

    def test_flatten_signals_accepts_nested_selection(self):
        first = Signal()
        second = Signal()
        self.assertEqual(flatten_signals([first, [second]]), [first, second])

    def test_verilog_generation_remains_compatible(self):
        design, _left, _right = sibling_design()
        generated = str(verilog.convert(design))
        self.assertRegex(generated, r"reg\s+\[2:0\]\s+\w*sample\w*\s*=\s*3'd4;")
        self.assertRegex(generated, r"reg\s+\[2:0\]\s+\w*sample\w*\s*=\s*3'd2;")
        self.assertIn("posedge sys_clk", generated)


if __name__ == "__main__":
    unittest.main()
