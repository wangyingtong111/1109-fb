#!/usr/bin/env python3
"""Regenerate the RTL, run the directed simulation, and synthesize two depths."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from async_fifo_boundary import build_verilog


def find_tool(name):
    exe = shutil.which(name)
    if exe:
        return exe

    suffix = ".exe" if os.name == "nt" else ""
    for root in [HERE, *HERE.parents]:
        candidate = root / "tools" / "cad" / "oss-cad-suite" / "bin" / f"{name}{suffix}"
        if candidate.exists():
            return str(candidate)
    raise RuntimeError(f"could not find {name!r}; add it to PATH or the oss-cad-suite tree")


def run(cmd, *, input_text=None, cwd=HERE):
    env = os.environ.copy()
    tool_dir = str(Path(find_tool("yosys")).parent)
    env["PATH"] = tool_dir + os.pathsep + env.get("PATH", "")
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        input=input_text,
        text=True,
        capture_output=True,
        env=env,
    )
    if proc.returncode != 0:
        sys.stderr.write(proc.stdout)
        sys.stderr.write(proc.stderr)
        raise RuntimeError(f"command failed: {' '.join(map(str, cmd))}")
    return proc


def generate(depth, name, output):
    text = build_verilog(width=16, depth=depth, name=name)
    output.write_text(text + "\n", encoding="utf-8")


def synthesize(rtl_path, top, log_path):
    script = f"read_verilog {rtl_path.name}\nsynth -top {top}\nstat -json\n"
    proc = run([find_tool("yosys"), "-"], input_text=script)
    log = proc.stdout + proc.stderr
    log_path.write_text(log, encoding="utf-8")

    match = re.search(r"\n\{\n\s+\"creator\":", log)
    if match is None:
        raise RuntimeError("could not locate Yosys stat JSON")
    start = log.index("{", match.start())
    stats, _ = json.JSONDecoder().raw_decode(log[start:])

    design = stats["design"]
    cells = design["num_cells_by_type"]
    latches = {k: v for k, v in cells.items() if "LATCH" in k.upper()}
    inferred_latches = [
        line for line in log.splitlines()
        if re.search(r"(?<!No )Latch inferred", line)
    ]
    if latches or inferred_latches:
        raise RuntimeError(f"unexpected latch in {top}: {latches or inferred_latches}")

    dff_types = [k for k in cells if k.startswith("$_DFF")]
    control_flops = sum(cells[k] for k in dff_types if not k.startswith("$_DFFE"))
    storage_flops = sum(cells[k] for k in dff_types if k.startswith("$_DFFE"))
    return {
        "total_cells": design["num_cells"],
        "storage_flops": storage_flops,
        "control_flops": control_flops,
        "latches": 0,
        "log": log_path.name,
    }


def main():
    depth8_rtl = HERE / "async_fifo_boundary.v"
    depth16_rtl = HERE / "async_fifo_boundary_d16.v"
    generate(8, "async_fifo_boundary", depth8_rtl)
    generate(16, "async_fifo_boundary_d16", depth16_rtl)

    build = HERE / "build"
    build.mkdir(exist_ok=True)
    iverilog = find_tool("iverilog")
    vvp = find_tool("vvp")
    run([
        iverilog,
        "-g2012",
        "-o", str(build / "tb_async_fifo_boundary.vvp"),
        str(depth8_rtl),
        str(HERE / "tb_async_fifo_boundary.v"),
    ])
    sim = run([vvp, str(build / "tb_async_fifo_boundary.vvp")])
    print(sim.stdout, end="")
    if "PASS @" not in sim.stdout:
        raise RuntimeError("directed simulation did not print PASS")

    d8 = synthesize(depth8_rtl, "async_fifo_boundary", HERE / "synthesis_depth8.log")
    d16 = synthesize(depth16_rtl, "async_fifo_boundary_d16", HERE / "synthesis_depth16.log")

    if d16["storage_flops"] != 2 * d8["storage_flops"]:
        raise RuntimeError("depth 16 storage did not scale by exactly 2x")
    if d16["control_flops"] - d8["control_flops"] > 16:
        raise RuntimeError("control flop growth is larger than expected")

    summary = [
        "PASS: directed multi-clock simulation",
        f"depth 8 : total_cells={d8['total_cells']}, "
        f"storage_flops={d8['storage_flops']}, "
        f"control_flops={d8['control_flops']}, latches={d8['latches']}",
        f"depth 16: total_cells={d16['total_cells']}, "
        f"storage_flops={d16['storage_flops']}, "
        f"control_flops={d16['control_flops']}, latches={d16['latches']}",
        "storage doubles exactly with depth; control flops grow by "
        f"{d16['control_flops'] - d8['control_flops']}",
    ]
    text = "\n".join(summary) + "\n"
    (HERE / "verification_report.txt").write_text(text, encoding="utf-8")
    print(text, end="")


if __name__ == "__main__":
    main()
