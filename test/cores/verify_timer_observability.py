#!/usr/bin/env python3
"""Reproduce the Verilog waveform and synthesis checks for the extended Timer.

This script is intentionally not named ``test_*.py`` so the normal pytest suite does not require
Icarus Verilog/Yosys.  It generates a CSR-bus wrapper, runs the Icarus testbench in
``timer_observability_tb.v``, and synthesizes queue depths 0..4 with Yosys.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

BUILD_DIR = REPO_ROOT / "build" / "timer_observability"
TB_PATH = REPO_ROOT / "test" / "cores" / "timer_observability_tb.v"
VCD_PATH = BUILD_DIR / "timer_observability.vcd"


def require_tool(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        raise RuntimeError(f"required tool not found in PATH: {name}")
    return path


def run_command(command: list[str], log_path: Path, timeout: int = 180) -> str:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    with log_path.open("wb") as log_file:
        result = subprocess.run(
            command,
            cwd=REPO_ROOT,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            timeout=timeout,
        )
    log_text = log_path.read_text(encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise RuntimeError(
            f"command failed ({result.returncode}): {' '.join(command)}\n{log_text[-4000:]}"
        )
    return log_text


def generate_verilog() -> None:
    from migen.fhdl.verilog import convert

    from litex.gen import LiteXModule
    from litex.soc.cores.timer import Timer
    from litex.soc.interconnect.csr_bus import CSRBank, Interface

    class TimerCSRTop(LiteXModule):
        def __init__(self, width: int, depth: int):
            self.bus = Interface(data_width=32, address_width=16)
            self.timer = Timer(width=width, pending_depth=depth)
            self.bank = CSRBank(self.timer.get_csrs(), bus=self.bus, paging=0x800)

    def write_top(name: str, width: int, depth: int) -> None:
        top = TimerCSRTop(width, depth)
        ios = {top.bus.adr, top.bus.re, top.bus.we, top.bus.dat_w, top.bus.dat_r}
        convert(top, name=name, ios=ios).write(str(BUILD_DIR / f"{name}.v"))

    # Width 8 keeps the waveform and simulation small while exercising all CSR groups.
    write_top("timer_csr_top", width=8, depth=2)

    # Width 16 matches the default Timer and makes queue scaling easy to count.
    for depth in range(5):
        write_top(f"timer_csr_d{depth}", width=16, depth=depth)


def run_verilog_waveform_check() -> dict:
    iverilog = require_tool("iverilog")
    vvp = require_tool("vvp")
    sim_vvp = BUILD_DIR / "timer_csr_sim.vvp"

    compile_log = run_command(
        [
            iverilog, "-g2012", "-Wall",
            "-o", str(sim_vvp),
            str(BUILD_DIR / "timer_csr_top.v"),
            str(TB_PATH),
        ],
        BUILD_DIR / "iverilog.log",
    )
    sim_log = run_command([vvp, str(sim_vvp)], BUILD_DIR / "vvp.log")

    if "TIMER_VERILOG_CHECK_PASSED" not in sim_log:
        raise RuntimeError("Icarus testbench did not report TIMER_VERILOG_CHECK_PASSED")
    if "FAIL:" in sim_log:
        raise RuntimeError("Icarus testbench reported one or more FAIL lines")
    if not VCD_PATH.is_file() or VCD_PATH.stat().st_size == 0:
        raise RuntimeError(f"VCD waveform was not created or is empty: {VCD_PATH}")

    return {
        "compile_warning_only_time_units": "no explicit time unit" in compile_log,
        "simulation_passed": True,
        "vcd": str(VCD_PATH.relative_to(REPO_ROOT)),
        "vcd_bytes": VCD_PATH.stat().st_size,
        "log": str((BUILD_DIR / "vvp.log").relative_to(REPO_ROOT)),
    }


def synthesize_depth_configs() -> list[dict]:
    yosys = require_tool("yosys")
    results = []

    # The waveform top is also synthesized as the full functional CSR configuration.
    targets = [("timer_csr_top", 2)] + [(f"timer_csr_d{depth}", depth) for depth in range(5)]
    seen = set()
    for name, depth in targets:
        if name in seen:
            continue
        seen.add(name)
        verilog_path = BUILD_DIR / f"{name}.v"
        json_path = BUILD_DIR / f"{name}.json"
        log_path = BUILD_DIR / f"yosys_{name}.log"
        command = (
            f"read_verilog {verilog_path.as_posix()}; "
            "synth -flatten; check; "
            f"write_json {json_path.as_posix()}"
        )
        run_command([yosys, "-p", command], log_path, timeout=240)

        module = next(iter(json.loads(json_path.read_text(encoding="utf-8"))["modules"].values()))
        cells = Counter(cell["type"] for cell in module.get("cells", {}).values())
        dlatch_cells = sum(count for cell_type, count in cells.items()
                           if "DLATCH" in cell_type.upper() or cell_type == "$dlatch")
        dff_cells = sum(count for cell_type, count in cells.items() if "DFF" in cell_type.upper())
        if dlatch_cells != 0:
            raise RuntimeError(f"{name}: found {dlatch_cells} inferred latch cells")

        results.append({
            "config": name,
            "queue_depth": depth if name.startswith("timer_csr_d") else 2,
            "dlatch_cells": dlatch_cells,
            "dff_cells": dff_cells,
            "total_cells": len(module.get("cells", {})),
            "json": str(json_path.relative_to(REPO_ROOT)),
            "log": str(log_path.relative_to(REPO_ROOT)),
        })

    depth_results = [item for item in results if item["config"].startswith("timer_csr_d")]
    for previous, current in zip(depth_results, depth_results[1:]):
        if current["dff_cells"] < previous["dff_cells"]:
            raise RuntimeError("flip-flop count did not grow with queue depth")
    return results


def tool_versions() -> dict:
    versions = {}
    for tool, arguments in (("yosys", ["-V"]), ("iverilog", ["-V"]), ("vvp", ["-V"])):
        path = shutil.which(tool)
        if path:
            try:
                result = subprocess.run([path, *arguments], capture_output=True, text=True, timeout=20)
                versions[tool] = (result.stdout or result.stderr).splitlines()[0]
            except Exception as exc:  # pragma: no cover - diagnostic only
                versions[tool] = f"version unavailable: {exc}"
    return versions


def main() -> int:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Generating Verilog under {BUILD_DIR}")
    generate_verilog()

    print("Running Icarus Verilog waveform check")
    waveform = run_verilog_waveform_check()
    print(json.dumps(waveform, indent=2))

    print("Running Yosys latch/scale checks")
    synthesis = synthesize_depth_configs()
    for item in synthesis:
        print(f"  {item['config']}: depth={item['queue_depth']} "
              f"dlatch={item['dlatch_cells']} dff={item['dff_cells']}")

    summary = {
        "status": "passed",
        "tool_versions": tool_versions(),
        "waveform": waveform,
        "synthesis": synthesis,
    }
    summary_path = BUILD_DIR / "verification_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
    print(f"Wrote {summary_path.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
