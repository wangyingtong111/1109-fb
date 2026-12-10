import io
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from gateforge.compiler import CompileModule
from test.sample_statistics import SampleStatisticsModule


def compile_design(max_samples: int = 256, data_width: int = 12,
                    module_name: str = "SampleStatisticsModule"):
    output = io.StringIO()
    result = CompileModule(
        SampleStatisticsModule,
        output,
        moduleName=module_name,
        moduleKwargs={"data_width": data_width, "max_samples": max_samples},
    )
    return output.getvalue(), result


def find_yosys():
    candidates = [
        os.environ.get("YOSYS"),
        r"E:\GSB\lowlevel-formal-20261209\tools\cad\oss-cad-suite\bin\yosys.exe",
        r"F:\GSB\batches\lowlevel-formal-20261209\tools\cad\oss-cad-suite\bin\yosys.exe",
        shutil.which("yosys"),
        "/usr/bin/yosys",
        "/opt/oss-cad-suite/bin/yosys",
    ]
    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate)
        if not path.exists():
            continue
        try:
            probe = subprocess.run(
                [str(path), "-V"], capture_output=True, text=True, timeout=20
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if probe.returncode == 0 and "Yosys" in probe.stdout + probe.stderr:
            return path
    return None


def build_check_harness():
    operations = []

    def drive(data=0, valid=0, start=0, end=0, read=0):
        operations.append(("drive", {
            "data": data, "valid": valid, "start": start, "end": end, "read": read,
        }))

    def check(**expected):
        operations.append(("check", expected))

    check(report_valid=0, report_count=0, report_sum=0, report_status=0)

    drive(data=123, valid=1, end=1)
    check(report_valid=1, report_count=1, report_sum=123, report_min=123,
          report_max=123, report_range=0, report_status=2)
    drive(read=1)
    check(report_valid=0)

    drive(start=1)
    check(segment_active=1, report_valid=0)
    drive(end=1)
    check(report_valid=1, report_count=0, report_sum=0, report_min=0,
          report_max=0, report_range=0, report_status=1)

    drive(data=4095, valid=1, start=1)
    check(report_count=0, report_sum=0, report_status=1, report_valid=1)
    drive(data=2000, valid=1)
    check(report_count=0, report_sum=0, report_status=1, report_valid=1)
    drive(read=1)
    check(report_valid=0)

    drive(end=1)
    check(report_count=2, report_sum=6095, report_min=2000, report_max=4095,
          report_range=2095, report_status=4, report_valid=1)
    drive(read=1)
    check(report_valid=0)

    drive(data=4095, valid=1, start=1, end=1)
    check(report_count=1, report_sum=4095, report_min=4095, report_max=4095,
          report_range=0, report_status=6, report_valid=1)
    drive(read=1)
    check(report_valid=0)

    drive(data=123, valid=1, start=1)
    check(segment_active=1, report_valid=0)
    drive(end=1)
    check(report_count=1, report_sum=123, report_min=123, report_max=123,
          report_range=0, report_status=2, report_valid=1)
    drive(read=1)

    drive(start=1)
    drive(data=10, valid=1)
    drive(data=20, valid=1)
    drive(data=4095, valid=1, end=1)
    check(report_count=3, report_sum=4125, report_min=10, report_max=4095,
          report_range=4085, report_status=4, report_valid=1)
    drive(read=1)

    drive(data=100, valid=1, start=1)
    for _ in range(255):
        drive(data=100, valid=1)
    drive(end=1)
    check(report_valid=1, report_count=256, report_sum=25600, report_min=100,
          report_max=100, report_range=0, report_status=0)
    for _ in range(3):
        drive()
    check(report_count=256, report_sum=25600, report_range=0, report_valid=1)
    drive(read=1)

    drive(data=99, valid=1, start=1)
    for index in range(1, 256):
        drive(data=101 if index % 2 else 99, valid=1)
    drive(end=1)
    check(report_count=256, report_sum=25600, report_min=99, report_max=101,
          report_range=2, report_status=0, report_valid=1)
    drive(read=1)

    drive(data=4095, valid=1, start=1)
    for _ in range(255):
        drive(data=4095, valid=1)
    drive(end=1)
    check(report_count=256, report_sum=1048320, report_min=4095, report_max=4095,
          report_range=0, report_status=4, report_valid=1)
    drive(read=1)

    state_width = max(1, (len(operations) + 2).bit_length())
    done_state = len(operations)
    lines = [
        "module sample_stats_check(",
        "    input clk,",
        "    input rst,",
        "    output reg done,",
        "    output reg [31:0] errors",
        ");",
        "    wire report_valid;",
        "    wire [8:0] report_count;",
        "    wire [19:0] report_sum;",
        "    wire [11:0] report_min;",
        "    wire [11:0] report_max;",
        "    wire [11:0] report_range;",
        "    wire [3:0] report_status;",
        "    wire segment_active;",
        "",
        "    reg [11:0] drive_sample;",
        "    reg drive_valid;",
        "    reg drive_start;",
        "    reg drive_end;",
        "    reg drive_read;",
        f"    reg [{state_width - 1}:0] state;",
        "",
        "    SampleStatisticsModule dut (",
        "        .clk(clk), .rst(rst), .sample(drive_sample),",
        "        .sample_valid(drive_valid), .segment_start(drive_start),",
        "        .segment_end(drive_end), .report_read(drive_read),",
        "        .report_valid(report_valid), .report_count(report_count),",
        "        .report_sum(report_sum), .report_min(report_min),",
        "        .report_max(report_max), .report_range(report_range),",
        "        .report_status(report_status), .segment_active(segment_active)",
        "    );",
        "",
        "    always @* begin",
        "        drive_sample = 12'd0;",
        "        drive_valid = 1'b0;",
        "        drive_start = 1'b0;",
        "        drive_end = 1'b0;",
        "        drive_read = 1'b0;",
        "        case (state)",
    ]

    for state_id, (kind, payload) in enumerate(operations):
        if kind != "drive":
            continue
        lines.extend([
            f"            {state_id}: begin",
            f"                drive_sample = 12'd{payload['data']};",
            f"                drive_valid = 1'b{payload['valid']};",
            f"                drive_start = 1'b{payload['start']};",
            f"                drive_end = 1'b{payload['end']};",
            f"                drive_read = 1'b{payload['read']};",
            "            end",
        ])

    lines.extend([
        "            default: begin end",
        "        endcase",
        "    end",
        "",
        "    always @(posedge clk) begin",
        "        if (rst) begin",
        "            state <= 0;",
        "            errors <= 32'd0;",
        "            done <= 1'b0;",
        "        end else begin",
        "            case (state)",
    ])

    for state_id, (kind, payload) in enumerate(operations):
        if kind != "check":
            continue
        conditions = " || ".join(f"({signal} !== {expected})"
                                 for signal, expected in payload.items())
        lines.append(f"                {state_id}: begin")
        lines.append(f"                    if ({conditions}) begin")
        for signal, expected in payload.items():
            lines.append(
                f"                        if ({signal} !== {expected}) "
                f"$display(\"FAIL state={state_id} {signal}: "
                f"actual=%0d expected={expected}\", {signal});"
            )
        lines.extend([
            "                        errors <= errors + 32'd1;",
            "                    end",
            f"                    state <= {state_id + 1};",
            "                end",
        ])

    lines.extend([
        f"                {done_state}: begin",
        "                    done <= 1'b1;",
        "                    if (!done) "
        "$display(\"SAMPLE_STATISTICS_YOSYS_RESULT errors=%0d\", errors);",
        "                end",
        "                default: state <= state + 1;",
        "            endcase",
        "        end",
        "    end",
        "endmodule",
        "",
    ])
    return "\n".join(lines), len(operations)


class SampleStatisticsCompilationTests(unittest.TestCase):
    def test_default_configuration_compiles_without_warnings(self):
        verilog, result = compile_design()
        self.assertEqual(result.warnings, [])
        self.assertIn("module SampleStatisticsModule(", verilog)
        for port in ("clk", "rst", "sample", "sample_valid", "segment_start",
                     "segment_end", "report_read", "report_valid",
                     "report_count", "report_sum", "report_min", "report_max",
                     "report_range", "report_status", "segment_active"):
            self.assertIn(port, verilog)
        self.assertRegex(verilog, r"output reg\[8:0\]\s+report_count")
        self.assertRegex(verilog, r"output reg\[19:0\]\s+report_sum")
        self.assertEqual(verilog.count("always @(posedge clk)"), 1)
        self.assertNotIn("always_latch", verilog)
        self.assertNotRegex(verilog, r"(?m)^\s*reg\s+\[[^\]]+\]\s+\w+\s*\[")

    def test_doubled_capacity_only_widens_scalar_state(self):
        small, small_result = compile_design(256, module_name="Stats256")
        large, large_result = compile_design(512, module_name="Stats512")
        self.assertEqual(small_result.warnings, [])
        self.assertEqual(large_result.warnings, [])
        self.assertRegex(small, r"reg\[8:0\]\s+live_count")
        self.assertRegex(large, r"reg\[9:0\]\s+live_count")
        self.assertRegex(small, r"reg\[19:0\]\s+live_sum")
        self.assertRegex(large, r"reg\[20:0\]\s+live_sum")
        self.assertEqual(small.count("reg["), large.count("reg["))
        self.assertNotIn("always_latch", large)
        self.assertNotRegex(large, r"(?m)^\s*reg\s+\[[^\]]+\]\s+\w+\s*\[")

    def test_independent_integer_reference_distinguishes_equal_sums(self):
        stable = [100] * 256
        fluctuating = [99 if index % 2 == 0 else 101 for index in range(256)]
        full_scale = [4095] * 256

        self.assertEqual(sum(stable), sum(fluctuating))
        self.assertEqual(sum(stable), 25600)
        self.assertEqual((min(stable), max(stable)), (100, 100))
        self.assertEqual((min(fluctuating), max(fluctuating)), (99, 101))
        self.assertEqual(max(fluctuating) - min(fluctuating), 2)
        self.assertEqual(sum(full_scale), 1_048_320)
        self.assertLessEqual(sum(full_scale), (1 << 20) - 1)

        for max_samples in (256, 512):
            count_width = max(1, max_samples.bit_length())
            sum_width = 12 + (max_samples - 1).bit_length()
            self.assertGreaterEqual(
                (1 << sum_width) - 1, max_samples * 4095)
            self.assertGreaterEqual((1 << count_width) - 1, max_samples)


@unittest.skipIf(find_yosys() is None, "Yosys is not available")
class SampleStatisticsYosysTests(unittest.TestCase):
    def test_cycle_accurate_scenarios_and_resource_scaling(self):
        yosys = find_yosys()
        harness, operation_count = build_check_harness()
        dut, compile_result = compile_design()
        self.assertEqual(compile_result.warnings, [])

        with tempfile.TemporaryDirectory(prefix="sample-stats-yosys-") as temp:
            temp_dir = Path(temp)
            dut_path = temp_dir / "dut.v"
            harness_path = temp_dir / "check.v"
            script_path = temp_dir / "sim.ys"
            dut_path.write_text(dut, encoding="utf-8")
            harness_path.write_text(harness, encoding="utf-8")
            script_path.write_text(
                f"read_verilog {dut_path}\n"
                f"read_verilog {harness_path}\n"
                "proc\n"
                f"sim -q -clock clk -reset rst -rstlen 2 "
                f"-n {operation_count + 256} sample_stats_check\n",
                encoding="utf-8",
            )
            env = os.environ.copy()
            env["PATH"] = (
                f"{yosys.parent}{os.pathsep}{yosys.parent.parent / 'lib'}"
                f"{os.pathsep}{env.get('PATH', '')}"
            )
            simulation = subprocess.run(
                [str(yosys), "-s", script_path],
                cwd=temp_dir, env=env, capture_output=True,
                text=True, encoding="utf-8", errors="replace", timeout=180,
            )
            self.assertEqual(
                simulation.returncode, 0,
                msg=simulation.stdout[-8000:] + simulation.stderr[-4000:],
            )
            match = re.search(
                r"SAMPLE_STATISTICS_YOSYS_RESULT errors=(\d+)",
                simulation.stdout,
            )
            self.assertIsNotNone(match, msg=simulation.stdout[-8000:])
            self.assertEqual(match.group(1), "0",
                             msg=simulation.stdout[-8000:])

            resource_counts = {}
            resource_bits = {}
            for max_samples, top_name in ((256, "Stats256"), (512, "Stats512")):
                variant, variant_result = compile_design(
                    max_samples, module_name=top_name)
                self.assertEqual(variant_result.warnings, [])
                variant_path = temp_dir / f"{top_name}.v"
                stat_script = temp_dir / f"stat_{top_name}.ys"
                stat_log = temp_dir / f"stat_{top_name}.log"
                variant_path.write_text(variant, encoding="utf-8")
                stat_script.write_text(
                    f"read_verilog {variant_path}\nproc\nopt\nstat -width\n",
                    encoding="utf-8",
                )
                stats = subprocess.run(
                    [str(yosys), "-s", stat_script],
                    cwd=temp_dir, env=env, capture_output=True,
                    text=True, encoding="utf-8", errors="replace", timeout=180,
                )
                stat_log.write_text(stats.stdout + stats.stderr, encoding="utf-8")
                self.assertEqual(stats.returncode, 0, msg=stats.stdout[-4000:])
                self.assertIsNone(
                    re.search(r"(?m)^\s*\d+\s+\$dlatch(?:_\d+)?\s*$", stats.stdout))
                self.assertIsNone(
                    re.search(r"(?m)^\s*\d+\s+\$mem(?:_\d+)?\s*$", stats.stdout))
                cells = 0
                bits = 0
                for count_text, cell_type, width_text in re.findall(
                        r"(?m)^\s*(\d+)\s+\$(sdff(?:e)?)(?:_(\d+))?\s*$",
                        stats.stdout):
                    count = int(count_text)
                    width = int(width_text or "1")
                    cells += count
                    bits += count * width
                resource_counts[max_samples] = cells
                resource_bits[max_samples] = bits

            self.assertEqual(resource_counts[256], resource_counts[512])
            self.assertLess(resource_bits[512], 2 * resource_bits[256])
            self.assertLessEqual(resource_bits[512] - resource_bits[256], 8)


if __name__ == "__main__":
    unittest.main()
