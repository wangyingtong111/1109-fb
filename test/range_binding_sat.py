"""Directed cycle-accurate Yosys SAT scenario for RangeBindingTop."""

import os
import shutil
import sys
from pathlib import Path
import subprocess

TEST_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TEST_DIR))

from gateforge.compiler import CompileModuleToString
from gateforge.core import RenderOptions
from range_binding import RangeBindingTop

BUILD_DIR = Path(os.environ.get(
    "RANGE_BINDING_BUILD_DIR",
    str(TEST_DIR / "workspace" / "range_binding_sat"),
))


def find_yosys() -> Path | None:
    for env_name in ("GATEFORGE_YOSYS", "YOSYS"):
        env_path = os.environ.get(env_name)
        if env_path and Path(env_path).exists():
            return Path(env_path)
    found = shutil.which("yosys")
    if found:
        return Path(found)
    return None


YOSYS = find_yosys()
VERILOG = BUILD_DIR / "range_binding_scenario.v"
SCRIPT = BUILD_DIR / "scenario.ys"
VCD = BUILD_DIR / "range_binding_scenario.vcd"
LOG = BUILD_DIR / "sat_scenario.log"
TRACE = BUILD_DIR / "scenario_trace.txt"

N_CYCLES = 40

WIDTHS = {
    "CLK": 1,
    "RST": 1,
}
for channel in ("a", "b"):
    WIDTHS.update({
        f"{channel}_pause": 1,
        f"{channel}_cfg_commit": 1,
        f"{channel}_cfg_lo": 4,
        f"{channel}_cfg_width": 4,
        f"{channel}_cfg_min": 8,
        f"{channel}_cfg_max": 8,
        f"{channel}_req_valid": 1,
        f"{channel}_req_data": 16,
        f"{channel}_req_null": 1,
        f"{channel}_diag_start": 1,
        f"{channel}_diag_data": 16,
        f"{channel}_diag_confirm": 1,
        f"{channel}_entry_addr": 4,
    })

DEFAULT_CONFIG = {
    "a": (0, 4, 0, 10),
    "b": (5, 6, 0, 42),
}


def default_cycle():
    cycle = {name: 0 for name in WIDTHS}
    cycle["CLK"] = 1
    for channel, (lo, width, minimum, maximum) in DEFAULT_CONFIG.items():
        cycle[f"{channel}_cfg_lo"] = lo
        cycle[f"{channel}_cfg_width"] = width
        cycle[f"{channel}_cfg_min"] = minimum
        cycle[f"{channel}_cfg_max"] = maximum
    return cycle


cycles = [default_cycle() for _ in range(N_CYCLES)]


def set_cycle(cycle_number, **changes):
    cycles[cycle_number - 1].update(changes)


for cycle_number in range(1, 4):
    set_cycle(cycle_number, RST=1)

set_cycle(5, a_req_valid=1, a_req_null=1, a_req_data=0)
set_cycle(6, a_entry_addr=0)

set_cycle(7, a_req_valid=1, a_req_null=0, a_req_data=0x000A)
set_cycle(8, a_entry_addr=1)

set_cycle(9, a_req_valid=1, a_req_null=0, a_req_data=0x000B)
set_cycle(10, a_entry_addr=2)

set_cycle(11, b_req_valid=1, b_req_null=0, b_req_data=10 << 5)
set_cycle(12, b_entry_addr=0)

set_cycle(13, a_req_valid=1, a_req_data=0x0005,
          b_req_valid=1, b_req_data=5 << 5)
set_cycle(14, a_entry_addr=3, b_entry_addr=1)

for cycle_number in range(16, 21):
    set_cycle(cycle_number, a_pause=1)

set_cycle(17, a_req_valid=1, a_req_data=0x000F,
          b_req_valid=1, b_req_data=1 << 5)
set_cycle(18, a_entry_addr=4,
          b_req_valid=1, b_req_data=2 << 5)
set_cycle(19, b_req_valid=1, b_req_data=3 << 5)
set_cycle(20, a_pause=0)

set_cycle(21, b_diag_start=1, b_diag_data=7 << 5)
for cycle_number in range(21, 27):
    set_cycle(cycle_number, b_diag_data=7 << 5)
set_cycle(22, b_entry_addr=8,
          b_req_valid=1, b_req_data=4 << 5)
set_cycle(23, b_req_valid=1, b_req_data=5 << 5)
set_cycle(25, b_diag_confirm=1)
set_cycle(26, b_entry_addr=8)

set_cycle(27, a_req_valid=1, a_req_data=0x00F0)
for cycle_number in range(28, 34):
    set_cycle(cycle_number,
              a_cfg_lo=4, a_cfg_width=4, a_cfg_min=0, a_cfg_max=15,
              a_req_data=0x00F0)
set_cycle(28, a_cfg_commit=1)
for cycle_number in range(29, 32):
    set_cycle(cycle_number, a_req_valid=1)

set_cycle(34, a_cfg_commit=1, a_cfg_lo=0, a_cfg_width=0,
          a_cfg_min=0, a_cfg_max=10)
set_cycle(35, a_req_valid=1, a_req_data=0x00F0,
          a_cfg_lo=4, a_cfg_width=4, a_cfg_min=0, a_cfg_max=15)
set_cycle(36, a_cfg_commit=1, a_cfg_lo=0, a_cfg_width=4,
          a_cfg_min=0, a_cfg_max=10)


def format_value(name, value):
    width = WIDTHS[name]
    if width == 1:
        return str(value)
    return f"{width}'h{value:x}"


def compile_design():
    output = CompileModuleToString(RangeBindingTop, renderOptions=RenderOptions(
        indent="    ", prohibitUndeclaredNets=False), moduleName="RangeBindingTop")
    VERILOG.write_text(output, encoding="utf-8")


def write_script():
    constraints = []
    for cycle_number, cycle in enumerate(cycles, start=1):
        for name, value in cycle.items():
            constraints.extend(["-set-at", str(cycle_number), name,
                                format_value(name, value)])
    sat_args = [
        "sat", "-seq", str(N_CYCLES), "-set-init-zero",
        "-show-ports",
        "-dump_vcd", str(VCD).replace("\\", "/"),
    ]
    sat_args.extend(constraints)
    script = "\n".join([
        f"read_verilog -sv {str(VERILOG).replace(chr(92), '/')}",
        "prep -top RangeBindingTop",
        "memory_map",
        " ".join(sat_args),
        "",
    ])
    SCRIPT.write_text(script, encoding="utf-8")


def run_yosys():
    with LOG.open("w", encoding="utf-8", errors="replace") as log:
        proc = subprocess.run([str(YOSYS), "-s", str(SCRIPT)],
                              cwd=BUILD_DIR, stdout=log, stderr=subprocess.STDOUT)
    log_text = LOG.read_text(encoding="utf-8", errors="replace")
    if "Dumping SAT model to VCD file" not in log_text or not VCD.exists():
        raise RuntimeError("Yosys SAT scenario did not produce VCD\n" +
                           log_text[-12000:])
    return log_text


def parse_vcd(path):
    name_to_id = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("$var"):
            parts = line.split()
            if len(parts) >= 5:
                signal_id = parts[3]
                name = parts[4].lstrip("\\")
                name_to_id[name] = signal_id

    values = {}
    snapshots = {}
    current_time = None
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            if current_time is not None:
                snapshots[current_time] = dict(values)
            current_time = int(line[1:])
            continue
        if line.startswith("$"):
            continue
        if " " in line and line[0] == "b":
            bits, signal_id = line.split()[:2]
            values[signal_id] = int(bits[1:], 2)
        elif len(line) > 1 and line[0] in "01xz" and line[1:].startswith("v"):
            values[line[1:]] = int(line[0])
    if current_time is not None:
        snapshots[current_time] = dict(values)
    return name_to_id, snapshots


class Checker:
    def __init__(self, name_to_id, snapshots):
        self.names = name_to_id
        self.frames = snapshots
        self.lines = []

    def value(self, time, signal):
        signal_id = self.names[signal]
        return self.frames[time][signal_id]

    def check(self, time, signal, expected, label=None):
        actual = self.value(time, signal)
        label = label or f"t{time}:{signal}"
        self.lines.append(f"{'PASS' if actual == expected else 'FAIL'} {label} "
                          f"expected={expected} actual={actual}")
        if actual != expected:
            raise AssertionError(self.lines[-1])

    def check_many(self, time, expectations, prefix=""):
        for signal, expected in expectations.items():
            self.check(time, signal, expected, f"{prefix}t{time}:{signal}")


def verify(checker):
    checker.check_many(4, {
        "a_entry_status": 0, "a_state": 0, "a_rsp_valid": 0,
        "b_entry_status": 0, "b_state": 0,
    }, "reset")

    checker.check_many(5, {"a_req_ready": 1}, "null-request")
    checker.check_many(6, {
        "a_rsp_valid": 1, "a_rsp_status": 1, "a_rsp_data": 0,
        "a_rsp_clip": 3, "a_rsp_lo": 0, "a_rsp_width": 4,
        "a_state": 1, "a_active_count": 1,
        "a_entry_status": 1, "a_entry_value": 0,
        "a_entry_lo": 0, "a_entry_width": 4, "a_entry_clip": 3,
    }, "explicit-null")

    checker.check_many(8, {
        "a_rsp_valid": 1, "a_rsp_data": 10, "a_rsp_raw": 10,
        "a_rsp_status": 3, "a_rsp_clip": 0, "a_rsp_lo": 0,
        "a_rsp_width": 4, "a_state": 3, "a_active_count": 2,
        "a_entry_status": 3, "a_entry_value": 10, "a_entry_clip": 0,
    }, "a-legal-boundary")

    checker.check_many(10, {
        "a_rsp_valid": 1, "a_rsp_data": 10, "a_rsp_raw": 11,
        "a_rsp_clip": 2, "a_rsp_status": 3,
        "a_entry_status": 3, "a_entry_value": 10, "a_entry_clip": 2,
    }, "a-high-clip")

    checker.check_many(12, {
        "b_rsp_valid": 1, "b_rsp_data": 10, "b_rsp_raw": 10,
        "b_rsp_status": 3, "b_rsp_clip": 0, "b_rsp_lo": 5,
        "b_rsp_width": 6, "b_state": 3, "b_active_count": 1,
        "b_entry_status": 3, "b_entry_value": 10,
        "b_entry_lo": 5, "b_entry_width": 6,
        "b_entry_clip": 0,
        "a_rsp_data": 10, "a_rsp_clip": 2, "a_rsp_lo": 0,
        "a_rsp_width": 4,
    }, "same-display-different-position")

    checker.check_many(14, {
        "a_rsp_valid": 1, "a_rsp_data": 5, "a_rsp_lo": 0,
        "a_rsp_width": 4, "a_rsp_clip": 0,
        "b_rsp_valid": 1, "b_rsp_data": 5, "b_rsp_lo": 5,
        "b_rsp_width": 6, "b_rsp_clip": 0,
        "a_entry_status": 3, "a_entry_value": 5, "a_entry_lo": 0,
        "b_entry_status": 3, "b_entry_value": 5, "b_entry_lo": 5,
    }, "simultaneous-multi-value")

    checker.check_many(16, {"a_req_ready": 0, "a_pause": 1}, "pause-isolation")
    checker.check_many(18, {
        "a_req_ready": 0, "a_state": 3, "a_active_count": 4,
        "a_entry_status": 0,
        "b_rsp_valid": 1, "b_rsp_data": 1, "b_state": 3,
    }, "paused-a-b-back-to-back-1")
    checker.check_many(19, {"b_rsp_valid": 1, "b_rsp_data": 2}, "b-throughput-2")
    checker.check_many(20, {
        "b_rsp_valid": 1, "b_rsp_data": 3,
        "a_pause": 0, "a_req_ready": 1, "a_state": 3,
    }, "b-throughput-3-resume-a")

    checker.check_many(22, {
        "b_diag_state": 2, "b_diag_busy": 1, "b_diag_value": 7,
        "b_diag_clip": 0, "b_diag_lo": 5, "b_diag_width": 6,
        "b_entry_status": 2, "b_entry_value": 7, "b_entry_lo": 5,
    }, "diagnostic-pending")
    checker.check_many(23, {"b_rsp_valid": 1, "b_rsp_data": 4,
                            "b_diag_state": 2, "b_diag_busy": 1},
                       "diagnostic-does-not-stall-1")
    checker.check_many(24, {"b_rsp_valid": 1, "b_rsp_data": 5,
                            "b_diag_state": 2},
                       "diagnostic-does-not-stall-2")
    checker.check_many(26, {
        "b_diag_state": 3, "b_diag_busy": 0,
        "b_entry_status": 3,
    }, "diagnostic-confirmed")

    checker.check_many(28, {
        "a_rsp_valid": 1, "a_rsp_data": 0, "a_rsp_raw": 0,
        "a_rsp_lo": 0, "a_rsp_width": 4, "a_rsp_clip": 0,
        "a_cfg_commit": 1, "a_req_ready": 0,
    }, "before-control-change-same-data")
    checker.check_many(29, {"a_cfg_busy": 1, "a_req_ready": 0}, "switch-wait-1")
    checker.check_many(30, {"a_cfg_busy": 1, "a_req_ready": 0}, "switch-wait-2")
    checker.check_many(31, {"a_cfg_busy": 0, "a_req_ready": 1}, "switch-ready")
    checker.check_many(32, {
        "a_rsp_valid": 1, "a_rsp_data": 15, "a_rsp_raw": 15,
        "a_rsp_lo": 4, "a_rsp_width": 4, "a_rsp_clip": 0,
        "a_state": 3,
    }, "control-change-same-data-new-binding")

    checker.check_many(35, {
        "a_cfg_error": 1, "a_state": 4,
    }, "illegal-width-readable")
    checker.check_many(36, {
        "a_cfg_error": 1, "a_state": 3,
        "a_rsp_valid": 1, "a_rsp_data": 15, "a_rsp_lo": 4,
        "a_rsp_width": 4,
    }, "illegal-commit-keeps-bound-config")
    checker.check_many(37, {"a_cfg_error": 0}, "legal-config-restore")


def run_sat_scenario(yosys_exe: str | Path | None = None):
    global YOSYS
    if yosys_exe is not None:
        YOSYS = Path(yosys_exe)
    if YOSYS is None or not YOSYS.exists():
        raise FileNotFoundError("Yosys executable is required for the RangeBinding SAT scenario")
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    compile_design()
    write_script()
    run_yosys()
    names, frames = parse_vcd(VCD)
    checker = Checker(names, frames)
    verify(checker)
    TRACE.write_text("\n".join(checker.lines) + "\nSAT_SCENARIO_PASS\n",
                     encoding="utf-8")
    return checker.lines, VCD, LOG


def main():
    checks, vcd, _log = run_sat_scenario()
    print("\n".join(checker.lines))
    print("SAT_SCENARIO_PASS", len(checks), "checks")
    print("VCD", vcd)


if __name__ == "__main__":
    main()
