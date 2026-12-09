"""End-to-end verification for optional tagged write replay generation."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))

TEST_DIR = Path(__file__).resolve().parent
WORK_DIR = TEST_DIR / "run.out" / "verify"
RDL_FILE = TEST_DIR / "replay_block.rdl"
TB_FILE = TEST_DIR / "tb_replay.sv"
UDP_FILE = REPO_ROOT / "hdl-src" / "regblock_udps.rdl"


def _tool(name: str) -> str:
    executable = shutil.which(name)
    if executable:
        return executable
    cad_bin = Path(os.environ.get("GSB_CAD_BIN", ""))
    candidate = cad_bin / f"{name}.exe"
    if candidate.is_file():
        return str(candidate)
    raise RuntimeError(f"Required tool '{name}' was not found")


def _run(argv: list[str], *, cwd: Path, timeout: int = 120) -> subprocess.CompletedProcess[str]:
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


def export_design() -> None:
    from systemrdl import RDLCompiler

    from peakrdl_regblock import RegblockExporter
    from peakrdl_regblock.cpuif.passthrough import PassthroughCpuif
    from peakrdl_regblock.udps import ALL_UDPS

    WORK_DIR.mkdir(parents=True, exist_ok=True)
    compiler = RDLCompiler()
    for udp in ALL_UDPS:
        compiler.register_udp(udp)
    compiler.compile_file(str(UDP_FILE))
    compiler.compile_file(str(RDL_FILE))
    top = compiler.elaborate()

    RegblockExporter().export(
        top,
        str(WORK_DIR),
        cpuif_cls=PassthroughCpuif,
        module_name="replay_block",
        package_name="replay_pkg",
        address_width=16,
        err_if_bad_addr=True,
        err_if_bad_rw=True,
        write_replay=True,
        write_replay_tag_width=2,
        write_replay_generation_width=2,
    )


def flatten_with_yosys() -> None:
    yosys = _tool("yosys")
    flat_file = WORK_DIR / "flat.v"
    recipe = (
        "read_slang --top replay_block replay_pkg.sv replay_block.sv; "
        "synth -top replay_block; "
        "select -assert-none t:$dlatch t:$adlatch; "
        "check -assert; "
        f"write_verilog -noattr {flat_file.name}; "
        "stat"
    )
    result = _run([yosys, "-Q", "-T", "-m", "slang", "-p", recipe], cwd=WORK_DIR)
    if result.returncode != 0 or not flat_file.is_file():
        raise RuntimeError("Yosys flatten/latch check failed")


def run_simulation() -> None:
    iverilog = _tool("iverilog")
    vvp = _tool("vvp")
    vvp_file = WORK_DIR / "replay.vvp"

    compile_result = _run(
        [
            iverilog,
            "-g2012",
            "-Wall",
            "-o",
            str(vvp_file),
            str(WORK_DIR / "flat.v"),
            str(TB_FILE),
        ],
        cwd=WORK_DIR,
    )
    if compile_result.returncode != 0:
        raise RuntimeError("iverilog compilation failed")

    sim_result = _run([vvp, str(vvp_file)], cwd=WORK_DIR, timeout=60)
    if sim_result.returncode != 0 or "REPLAY_TEST_PASS" not in sim_result.stdout:
        raise RuntimeError("replay simulation did not pass")


def main() -> int:
    export_design()
    flatten_with_yosys()
    run_simulation()
    print("WRITE_REPLAY_VERIFICATION_PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
