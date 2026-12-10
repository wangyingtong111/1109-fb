import io
import subprocess
import sys
import unittest
from pathlib import Path

TEST_DIR = Path(__file__).resolve().parent
if str(TEST_DIR) not in sys.path:
    sys.path.insert(0, str(TEST_DIR))

from gateforge.compiler import CompileModule, CompileModuleToString
from range_binding import (
    RangeChannelConfig,
    RangeBindingTop,
)
import range_binding_sat


class RangeBindingCompileTests(unittest.TestCase):

    def test_compiles_without_warnings_and_keeps_channels_separate(self):
        output = io.StringIO()
        result = CompileModule(RangeBindingTop, output)
        verilog = output.getvalue()

        self.assertEqual(result.warnings, [])
        self.assertIn("module RangeBindingTop(", verilog)
        self.assertIn("reg[2:0] a_entry_status_mem[8:0];", verilog)
        self.assertIn("reg[2:0] b_entry_status_mem[8:0];", verilog)
        self.assertIn("assign a_req_ready =", verilog)
        self.assertIn("assign b_req_ready =", verilog)
        self.assertIn("a_entry_status_mem[a_entry_addr]", verilog)
        self.assertIn("b_entry_status_mem[b_entry_addr]", verilog)
        self.assertNotIn("always_latch", verilog)

    def test_equal_spec_instances_still_bind_their_own_parameters(self):
        same_spec_a = RangeChannelConfig("a", bit_low=5, bit_width=6,
                                        value_min=0, value_max=42)
        same_spec_b = RangeChannelConfig("b", bit_low=5, bit_width=6,
                                        value_min=0, value_max=42)
        verilog = CompileModuleToString(
            RangeBindingTop,
            moduleName="SameSpecRangeTop",
            moduleKwargs={
                "config_a": same_spec_a,
                "config_b": same_spec_b,
            },
        )

        self.assertIn("a_cfg_lo_r <= 4'h5;", verilog)
        self.assertIn("b_cfg_lo_r <= 4'h5;", verilog)
        self.assertIn("a_cfg_width_r <= 4'h6;", verilog)
        self.assertIn("b_cfg_width_r <= 4'h6;", verilog)
        self.assertIn("a_cfg_max_r <= 8'h2a;", verilog)
        self.assertIn("b_cfg_max_r <= 8'h2a;", verilog)
        self.assertIn("reg[2:0] a_entry_status_mem[8:0];", verilog)
        self.assertIn("reg[2:0] b_entry_status_mem[8:0];", verilog)


@unittest.skipIf(range_binding_sat.find_yosys() is None,
                 "Yosys is required for RangeBinding synthesis/SAT checks")
class RangeBindingYosysTests(unittest.TestCase):

    def test_synthesis_check_has_no_latches(self):
        yosys = range_binding_sat.find_yosys()
        build_dir = TEST_DIR / "workspace" / "range_binding_test"
        build_dir.mkdir(parents=True, exist_ok=True)
        verilog_path = build_dir / "range_binding.v"
        verilog_path.write_text(
            CompileModuleToString(RangeBindingTop,
                                  moduleName="RangeBindingTop"),
            encoding="utf-8",
        )

        script = (
            f"read_verilog -sv {verilog_path.as_posix()}; "
            "synth -top RangeBindingTop -flatten -noabc; check; stat"
        )
        proc = subprocess.run(
            [str(yosys), "-p", script],
            cwd=build_dir,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=120,
        )

        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("Found and reported 0 problems", proc.stdout)
        self.assertNotIn("$_DLATCH", proc.stdout)
        self.assertNotIn("Creating latch", proc.stdout)

    def test_directed_multi_instance_scenario(self):
        checks, vcd_path, log_path = range_binding_sat.run_sat_scenario()

        self.assertGreaterEqual(len(checks), 100)
        self.assertTrue(all(check.startswith("PASS ") for check in checks))
        self.assertTrue(vcd_path.exists() and vcd_path.stat().st_size > 0)
        self.assertIn("SAT_SCENARIO_PASS",
                      (TEST_DIR / "workspace" / "range_binding_sat"
                       / "scenario_trace.txt").read_text(encoding="utf-8"))
        self.assertTrue(log_path.exists())


if __name__ == "__main__":
    unittest.main()
