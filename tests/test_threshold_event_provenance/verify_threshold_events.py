"""End-to-end verification for the threshold provenance event ledger."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

TEST_DIR = Path(__file__).resolve().parent
REPO_ROOT = TEST_DIR.parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

RDL_FILE = TEST_DIR / "threshold_integration.rdl"
INTEGRATION_TB = TEST_DIR / "tb_threshold_integration.sv"
INTEGRATION_ADAPTER = TEST_DIR / "integration_adapter.sv"
UNIT_TB = TEST_DIR / "tb_threshold_event.sv"
DEPTH3_TB = TEST_DIR / "tb_threshold_event_depth3.sv"
LEDGER_RTL = REPO_ROOT / "src" / "peakrdl_regblock" / "threshold_events" / "threshold_event_ledger.sv"
UDP_FILE = REPO_ROOT / "hdl-src" / "regblock_udps.rdl"

OUT_ROOT = TEST_DIR / "run.out"
INTEGRATION_DIR = OUT_ROOT / "integration"
UNIT_DIR = OUT_ROOT / "unit"
DEPTH3_DIR = OUT_ROOT / "unit_depth3"


def tool(name: str) -> str:
    executable = shutil.which(name)
    if executable:
        return executable
    candidates = [
        Path(os.environ.get("GSB_CAD_BIN", "")),
        Path(r"F:\GSB\batches\lowlevel-formal-20261209\tools\cad\oss-cad-suite\bin"),
        Path(r"F:\GSB\batches\lowlevel-formal-20261209-uid76102\tools\cad\oss-cad-suite\bin"),
    ]
    for directory in candidates:
        candidate = directory / f"{name}.exe"
        if candidate.is_file():
            return str(candidate)
    raise RuntimeError(f"Required tool '{name}' was not found")


def run_command(argv: list[str], cwd: Path, timeout: int = 180) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        argv,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    if result.stdout:
        print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    return result


def export_integration_design() -> None:
    from systemrdl import RDLCompiler

    from peakrdl_regblock import RegblockExporter
    from peakrdl_regblock.cpuif.passthrough import PassthroughCpuif
    from peakrdl_regblock.udps import ALL_UDPS

    INTEGRATION_DIR.mkdir(parents=True, exist_ok=True)
    compiler = RDLCompiler()
    for udp in ALL_UDPS:
        compiler.register_udp(udp)
    compiler.compile_file(str(UDP_FILE))
    compiler.compile_file(str(RDL_FILE))
    top = compiler.elaborate()

    RegblockExporter().export(
        top,
        str(INTEGRATION_DIR),
        cpuif_cls=PassthroughCpuif,
        module_name="threshold_event_block",
        package_name="threshold_event_pkg",
        address_width=8,
        err_if_bad_addr=True,
        err_if_bad_rw=True,
        threshold_event_provenance=True,
        threshold_event_depth=8,
        threshold_event_seq_width=24,
        threshold_event_version_width=16,
        threshold_event_drop_width=16,
    )


def run_unit_test() -> None:
    UNIT_DIR.mkdir(parents=True, exist_ok=True)
    iverilog = tool("iverilog")
    vvp = tool("vvp")
    vvp_file = UNIT_DIR / "unit.vvp"
    compile_result = run_command(
        [iverilog, "-g2012", "-Wall", "-o", str(vvp_file), str(LEDGER_RTL), str(UNIT_TB)],
        cwd=UNIT_DIR,
    )
    if compile_result.returncode != 0:
        raise RuntimeError("unit test compilation failed")
    sim_result = run_command([vvp, str(vvp_file)], cwd=UNIT_DIR, timeout=60)
    if sim_result.returncode != 0 or "THRESHOLD_EVENT_TEST_PASS" not in sim_result.stdout:
        raise RuntimeError("unit provenance test failed")

def run_depth3_test() -> None:
    DEPTH3_DIR.mkdir(parents=True, exist_ok=True)
    iverilog = tool("iverilog")
    vvp = tool("vvp")
    vvp_file = DEPTH3_DIR / "depth3.vvp"
    compile_result = run_command(
        [iverilog, "-g2012", "-Wall", "-o", str(vvp_file), str(LEDGER_RTL), str(DEPTH3_TB)],
        cwd=DEPTH3_DIR,
    )
    if compile_result.returncode != 0:
        raise RuntimeError("depth-3 unit test compilation failed")
    sim_result = run_command([vvp, str(vvp_file)], cwd=DEPTH3_DIR, timeout=60)
    if sim_result.returncode != 0 or "THRESHOLD_EVENT_DEPTH3_PASS" not in sim_result.stdout:
        raise RuntimeError("depth-3 unit provenance test failed")


def run_integration_test() -> None:
    iverilog = tool("iverilog")
    vvp = tool("vvp")
    vvp_file = INTEGRATION_DIR / "integration.vvp"
    flat_file = INTEGRATION_DIR / "flat.v"
    compile_result = run_command(
        [
            iverilog,
            "-g2012",
            "-Wall",
            "-o",
            str(vvp_file),
            str(flat_file),
            str(INTEGRATION_TB),
        ],
        cwd=INTEGRATION_DIR,
    )
    if compile_result.returncode != 0 or not vvp_file.is_file():
        raise RuntimeError("flat integration test compilation failed")
    sim_result = run_command([vvp, str(vvp_file)], cwd=INTEGRATION_DIR, timeout=60)
    if sim_result.returncode != 0 or "THRESHOLD_INTEGRATION_TEST_PASS" not in sim_result.stdout:
        raise RuntimeError("generated integration test failed")


def synthesize_integration_design() -> None:
    yosys = tool("yosys")
    flat_file = INTEGRATION_DIR / "flat.v"
    recipe = (
        "read_slang --top threshold_integration_adapter "
        f"{(INTEGRATION_DIR / 'threshold_event_pkg.sv').as_posix()} "
        f"{(INTEGRATION_DIR / 'threshold_event_block.sv').as_posix()} "
        f"{INTEGRATION_ADAPTER.as_posix()}; "
        "synth -top threshold_integration_adapter; "
        "select -assert-none t:$dlatch t:$adlatch; "
        "check -assert; "
        f"write_verilog -noattr {flat_file.name}; "
        "stat"
    )
    result = run_command(
        [yosys, "-Q", "-T", "-m", "slang", "-p", recipe],
        cwd=INTEGRATION_DIR,
        timeout=240,
    )
    if result.returncode != 0 or not flat_file.is_file():
        raise RuntimeError("Yosys synthesis/latch check failed")


def main() -> int:
    run_unit_test()
    run_depth3_test()
    export_integration_design()
    synthesize_integration_design()
    run_integration_test()
    print("THRESHOLD_EVENT_VERIFICATION_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
