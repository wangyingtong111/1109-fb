import subprocess
import sys
from pathlib import Path

import pytest

from .verify_replay import _tool


TEST_DIR = Path(__file__).resolve().parent
VERIFY_SCRIPT = TEST_DIR / "verify_replay.py"
REPO_ROOT = TEST_DIR.parents[1]


def test_tagged_write_replay_end_to_end() -> None:
    try:
        _tool("yosys")
        _tool("iverilog")
        _tool("vvp")
    except RuntimeError as e:
        pytest.skip(str(e))

    result = subprocess.run(
        [sys.executable, "-B", str(VERIFY_SCRIPT)],
        cwd=TEST_DIR.parents[1],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    print(result.stdout)
    if result.stderr:
        print(result.stderr, file=sys.stderr)
    assert result.returncode == 0, result.stderr
    assert "REPLAY_TEST_PASS" in result.stdout
    assert "WRITE_REPLAY_VERIFICATION_PASS" in result.stdout


def test_replay_is_opt_in() -> None:
    from systemrdl import RDLCompiler

    from peakrdl_regblock import RegblockExporter
    from peakrdl_regblock.cpuif.passthrough import PassthroughCpuif
    from peakrdl_regblock.udps import ALL_UDPS

    compiler = RDLCompiler()
    for udp in ALL_UDPS:
        compiler.register_udp(udp)
    compiler.compile_file(str(REPO_ROOT / "hdl-src" / "regblock_udps.rdl"))
    compiler.compile_file(str(TEST_DIR / "replay_block.rdl"))
    top = compiler.elaborate()

    output_dir = TEST_DIR / "run.out" / "opt_in_default"
    output_dir.mkdir(parents=True, exist_ok=True)
    for stale in output_dir.glob("*.sv"):
        stale.unlink()

    RegblockExporter().export(
        top,
        str(output_dir),
        cpuif_cls=PassthroughCpuif,
        module_name="replay_block",
        package_name="replay_pkg",
        address_width=16,
    )
    text = (output_dir / "replay_block.sv").read_text(encoding="utf-8")
    assert "wr_replay" not in text
    assert "peakrdl_write_replay_tracker" not in text
    assert "s_cpuif_wr_ack" in text
