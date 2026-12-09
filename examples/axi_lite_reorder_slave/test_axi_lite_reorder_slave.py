from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest


HERE = Path(__file__).resolve().parent
RTL = HERE / "axi_lite_reorder_slave.v"
DIRECTED_TB = HERE / "tb_axi_lite_reorder_slave.v"
RANDOM_TB = HERE / "tb_axi_lite_reorder_random.v"
THROUGHPUT_TB = HERE / "tb_axi_lite_reorder_throughput.v"


yosys = shutil.which("yosys")
pytestmark = pytest.mark.skipif(yosys is None, reason="Yosys is required for the cycle-accurate RTL checks")


def run_yosys(tb_path: Path, top: str, cycles: int, seed: int | None = None) -> str:
    assert yosys is not None
    script_parts = [
        f"read_verilog -sv {RTL.as_posix()} {tb_path.as_posix()}",
    ]
    if seed is not None:
        script_parts.append(f"chparam -set SEED {seed} {top}")
    script_parts.extend(
        [
            f"hierarchy -top {top}",
            "proc",
            f"sim -zinit -clock clk -reset rst -rstlen 4 -n {cycles} {top}",
        ]
    )
    result = subprocess.run(
        [yosys, "-p", "; ".join(script_parts)],
        check=False,
        capture_output=True,
        text=True,
        timeout=180,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "ERROR:" not in output, output
    return output


def test_directed_reorder_and_reset_records():
    output = run_yosys(
        DIRECTED_TB,
        "tb_axi_lite_reorder_slave",
        cycles=900,
    )
    assert "RUN_RECORD aw=8 w=8 commit=7 b=7 ar=7 r=7 " \
           "data_errors=0 b_stability_errors=0 " \
           "early_response_errors=0 b_valid_drop_errors=0" in output
    assert "RUN_PASS axi_lite_reorder_slave" in output


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_randomized_interleaving_reference_model(seed):
    output = run_yosys(
        RANDOM_TB,
        "tb_axi_lite_reorder_random",
        cycles=3000,
        seed=seed,
    )
    assert f"RANDOM_RECORD seed={seed} txn=24 commits=24 b=24 reads=24 errors=0" in output
    assert f"RANDOM_PASS seed={seed}" in output


def test_back_to_back_per_cycle_capacity():
    output = run_yosys(
        THROUGHPUT_TB,
        "tb_axi_lite_reorder_throughput",
        cycles=200,
    )
    assert "THROUGHPUT_RECORD txn=16 aw=16 w=16 b=16" in output
    assert "gap_errors=0" in output
    assert "THROUGHPUT_PASS" in output
