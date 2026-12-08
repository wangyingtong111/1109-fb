import json
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from myhdl import Simulation, Signal, StopSimulation, TristateSignal, delay, instance
from myhdl._block import block
from myhdl._intbv import intbv
from myhdl.multi_source_pin import (
    phase_swapped_trace,
    required_two_source_trace,
    resolve_open_drain,
    multi_source_open_drain_pin,
)


REPO_ROOT = Path(__file__).resolve().parents[4]
TEST_ROOT = REPO_ROOT / "build" / "multi_source_pin" / "pytest"


def make_work_dir(label):
    TEST_ROOT.mkdir(parents=True, exist_ok=True)
    work_dir = TEST_ROOT / f"{label}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    work_dir.mkdir()
    return work_dir


def cad_bin_dirs():
    directories = []
    environment_file = REPO_ROOT / ".gsb-environment.json"
    if environment_file.is_file():
        try:
            environment = json.loads(environment_file.read_text(encoding="utf-8"))
            toolchain_root = Path(environment.get("toolchain_root", ""))
            if str(toolchain_root):
                directories.append(toolchain_root / "cad" / "oss-cad-suite" / "bin")
        except (json.JSONDecodeError, OSError):
            pass
    for parent in Path(__file__).resolve().parents:
        directories.append(parent / "tools" / "cad" / "oss-cad-suite" / "bin")
    return [path for path in directories if path.is_dir()]


def tool_path(name):
    found = shutil.which(name)
    if found:
        return found
    executable = name + (".exe" if os.name == "nt" else "")
    for directory in cad_bin_dirs():
        candidate = directory / executable
        if candidate.is_file():
            return str(candidate)
    return None


def run_tool(command, cwd, timeout=180):
    env = os.environ.copy()
    tool_dirs = [str(path) for path in cad_bin_dirs()]
    if tool_dirs:
        env["PATH"] = os.pathsep.join(tool_dirs) + os.pathsep + env.get("PATH", "")
    env.setdefault("PYTHONUTF8", "1")
    return subprocess.run(
        command,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def convert_pin(work_dir, source_count=2, module_name="multi_source_pin"):
    requests = Signal(intbv(0)[source_count:])
    reset_mask = Signal(intbv(0)[source_count:])
    pin = TristateSignal(True)
    controller_mask = Signal(intbv(0)[source_count:])
    block_instance = multi_source_open_drain_pin(
        requests, reset_mask, pin, controller_mask
    )
    block_instance.convert(
        hdl="Verilog", path=str(work_dir), name=module_name
    )
    verilog_path = work_dir / f"{module_name}.v"
    return verilog_path, verilog_path.read_text(encoding="utf-8")


def run_python_records(trace, source_count=2):
    requests = Signal(intbv(0)[source_count:])
    reset_mask = Signal(intbv(0)[source_count:])
    pin = TristateSignal(True)
    controller_mask = Signal(intbv(0)[source_count:])
    records = []

    @block
    def bench():
        dut = multi_source_open_drain_pin(
            requests, reset_mask, pin, controller_mask
        )

        @instance
        def stimulus():
            for sample in trace:
                requests.next = int(sample["requests"])
                reset_mask.next = int(sample.get("reset_mask", 0))
                yield delay(1)
                pin_value = pin.val
                records.append(
                    {
                        "time": int(sample["time"]),
                        "requests": int(requests.val),
                        "reset_mask": int(reset_mask.val),
                        "controller_mask": int(controller_mask.val),
                        "pin_level": 1 if pin_value is None else int(pin_value),
                    }
                )
            raise StopSimulation

        return dut, stimulus

    Simulation(bench()).run()
    return records


def write_trace_testbench(path, trace, source_count, module_name, testbench_name):
    lines = [
        "`timescale 1ns/1ps",
        f"module {testbench_name};",
        f"    reg [{source_count - 1}:0] requests;",
        f"    reg [{source_count - 1}:0] reset_mask;",
        f"    wire [{source_count - 1}:0] controller_mask;",
        "    wire pin;",
        "    pullup (pin);",
        f"    {module_name} dut (",
        "        .requests(requests),",
        "        .reset_mask(reset_mask),",
        "        .pin(pin),",
        "        .controller_mask(controller_mask)",
        "    );",
        "    initial begin",
    ]
    for sample in trace:
        time = int(sample["time"])
        requests_value = int(sample["requests"])
        reset_value = int(sample.get("reset_mask", 0))
        lines.extend(
            [
                f"        requests = {source_count}'b{requests_value:0{source_count}b};",
                f"        reset_mask = {source_count}'b{reset_value:0{source_count}b};",
                "        #1;",
                f'        $display("TRACE {time} %b %b %b %b", requests,',
                "                         reset_mask, controller_mask, pin);",
            ]
        )
    lines.extend(
        [
            '        $display("TRACE_DONE");',
            "        $finish;",
            "    end",
            "endmodule",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="ascii")


TRACE_PATTERN = re.compile(
    r"TRACE\s+(\d+)\s+([01xz]+)\s+([01xz]+)\s+([01xz]+)\s+([01xz]+)"
)


def parse_trace_output(output):
    records = []
    for line in output.splitlines():
        match = TRACE_PATTERN.search(line)
        if match:
            time, requests, reset_mask, controller_mask, pin = match.groups()
            records.append(
                {
                    "time": int(time),
                    "requests": int(requests, 2),
                    "reset_mask": int(reset_mask, 2),
                    "controller_mask": int(controller_mask, 2),
                    "pin_level": int(pin, 2),
                }
            )
    return records


def run_icarus_trace(work_dir, trace, verilog_path, module_name, label, source_count=2):
    iverilog = tool_path("iverilog")
    vvp = tool_path("vvp")
    if iverilog is None or vvp is None:
        pytest.skip("Icarus Verilog is not available")
    testbench_path = work_dir / f"tb_{label}.v"
    testbench_name = f"tb_{label}"
    write_trace_testbench(
        testbench_path, trace, source_count, module_name, testbench_name
    )
    sim_path = work_dir / f"sim_{label}.vvp"
    compile_result = run_tool(
        [
            iverilog,
            "-g2012",
            "-Wall",
            "-o",
            sim_path.name,
            verilog_path.name,
            testbench_path.name,
        ],
        work_dir,
    )
    assert compile_result.returncode == 0, compile_result.stdout + compile_result.stderr
    sim_result = run_tool([vvp, sim_path.name], work_dir)
    assert sim_result.returncode == 0, sim_result.stdout + sim_result.stderr
    records = parse_trace_output(sim_result.stdout)
    assert len(records) == len(trace), sim_result.stdout
    return records


def assert_records_match(records, trace):
    assert len(records) == len(trace)
    for record, sample in zip(records, trace):
        expected = resolve_open_drain(sample)
        assert record["time"] == int(sample["time"])
        assert record["controller_mask"] == expected.controller_mask
        assert record["pin_level"] == expected.pin_level


def test_generated_verilog_is_one_module_with_linear_ports():
    work_dir = make_work_dir("structure")
    verilog_path, text = convert_pin(work_dir, source_count=2)
    assert verilog_path.is_file()
    assert text.count("module multi_source_pin (") == 1
    assert text.count("endmodule") == 1
    assert "input [1:0] requests;" in text
    assert "input [1:0] reset_mask;" in text
    assert "inout pin;" in text
    assert "output [1:0] controller_mask;" in text
    sensitivity_match = re.search(r"always\s*@\(([^)]*)\)", text)
    assert sensitivity_match is not None
    sensitivity_signals = set(re.findall(r"[A-Za-z_]\w*", sensitivity_match.group(1)))
    assert {"requests", "reset_mask"} <= sensitivity_signals
    assert "controller_mask = (requests & (~reset_mask));" in text
    assert "pad_driver = 0;" in text
    assert "pad_driver = 'bz;" in text
    assert "assign pin = pad_driver;" in text


def test_icarus_canonical_and_phase_swap_match_python_simulation():
    iverilog = tool_path("iverilog")
    vvp = tool_path("vvp")
    if iverilog is None or vvp is None:
        pytest.skip("Icarus Verilog is not available")

    work_dir = make_work_dir("icarus")
    trace = required_two_source_trace()
    swapped = phase_swapped_trace()
    verilog_path, _ = convert_pin(work_dir, source_count=2)

    python_records = run_python_records(trace)
    python_swapped = run_python_records(swapped)
    verilog_records = run_icarus_trace(
        work_dir, trace, verilog_path, "multi_source_pin", "canonical"
    )
    verilog_swapped = run_icarus_trace(
        work_dir, swapped, verilog_path, "multi_source_pin", "phase_swapped"
    )

    assert_records_match(verilog_records, trace)
    assert_records_match(verilog_swapped, swapped)

    for python_record, verilog_record in zip(python_records, verilog_records):
        for key in ("time", "requests", "reset_mask", "controller_mask", "pin_level"):
            assert python_record[key] == verilog_record[key]
    for python_record, verilog_record in zip(python_swapped, verilog_swapped):
        for key in ("time", "requests", "reset_mask", "controller_mask", "pin_level"):
            assert python_record[key] == verilog_record[key]

    by_time = {record["time"]: record for record in verilog_records}
    assert by_time[4]["pin_level"] == 0
    assert by_time[4]["controller_mask"] == 0b10
    assert by_time[6]["pin_level"] == 1
    assert by_time[9]["pin_level"] == 0
    assert by_time[9]["controller_mask"] == 0b10
    assert by_time[12]["pin_level"] == 0
    assert by_time[12]["controller_mask"] == 0b01


@pytest.mark.parametrize("source_count", [1, 2, 4, 8])
def test_yosys_has_no_latch_and_linear_port_bits(source_count):
    yosys = tool_path("yosys")
    if yosys is None:
        pytest.skip("Yosys is not available")

    work_dir = make_work_dir(f"yosys-n{source_count}")
    module_name = f"multi_source_pin_n{source_count}"
    verilog_path, text = convert_pin(work_dir, source_count, module_name)

    assert f"input [{source_count - 1}:0] requests;" in text
    assert f"input [{source_count - 1}:0] reset_mask;" in text
    assert f"output [{source_count - 1}:0] controller_mask;" in text
    assert "inout pin;" in text
    expected_port_bits = 3 * source_count + 1

    latch_result = run_tool(
        [
            yosys,
            "-Q",
            "-p",
            (
                f"read_verilog {verilog_path.name}; "
                f"synth -top {module_name}; "
                "select -assert-none t:$dlatch"
            ),
        ],
        work_dir,
        timeout=240,
    )
    assert latch_result.returncode == 0, latch_result.stdout + latch_result.stderr

    stats_result = run_tool(
        [
            yosys,
            "-Q",
            "-p",
            f"read_verilog {verilog_path.name}; proc; opt; stat -json",
        ],
        work_dir,
        timeout=240,
    )
    assert stats_result.returncode == 0, stats_result.stdout + stats_result.stderr
    start = stats_result.stdout.find("{")
    stats, _ = json.JSONDecoder().raw_decode(stats_result.stdout[start:])
    module_stats = stats["modules"][f"\\{module_name}"]
    assert module_stats["num_port_bits"] == expected_port_bits
