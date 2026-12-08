"""Reusable verification helpers for the saturating ALU.

This module is deliberately not named ``test_*`` so that it can also be used
by ``scripts/verify_saturating_alu.py`` without being collected as a test.
"""

import json
import shutil
import subprocess
from pathlib import Path

from amaranth.back import verilog
from amaranth.lib.alu import alu_reference
from amaranth.sim import Period, Simulator


def _read_outputs(ctx, dut):
    return (
        int(ctx.get(dut.o_result)),
        int(ctx.get(dut.o_sat)),
        int(ctx.get(dut.o_tag)),
    )


def run_python(dut, requests, ready_pattern=None, drain=6):
    """Drive ``requests`` through the DUT in the Python simulator.

    ``requests`` is a sequence of ``(op, a, b, tag, saturate)`` tuples.  The
    driver obeys ``i_ready`` and holds a request until it is accepted.
    ``ready_pattern`` is either a callable taking a cycle index or a sequence
    of downstream-ready values; the pattern defaults to always ready.

    Returns ``(rows, accepted, trace)``.  ``rows`` is the exact per-cycle
    stimulus applied to the DUT, suitable for replaying in Verilog.  ``accepted``
    contains the ``(result, sat, tag)`` tuples consumed while ``o_ready`` was
    high.  ``trace`` contains one observation per cycle for protocol checks.
    """

    if ready_pattern is None:
        ready_at = lambda cycle: 1
    elif callable(ready_pattern):
        ready_at = ready_pattern
    else:
        ready_values = list(ready_pattern)
        ready_at = lambda cycle: ready_values[cycle] if cycle < len(ready_values) else 1

    rows = []
    accepted = []
    trace = []

    sim = Simulator(dut)
    sim.add_clock(Period(MHz=1))

    async def testbench(ctx):
        index = 0
        cycle = 0

        while index < len(requests):
            op, a, b, tag, saturate = requests[index]
            ready = int(bool(ready_at(cycle)))

            ctx.set(dut.i_valid, 1)
            ctx.set(dut.i_op, op)
            ctx.set(dut.i_a, a)
            ctx.set(dut.i_b, b)
            ctx.set(dut.i_tag, tag)
            ctx.set(dut.i_saturate, saturate)
            ctx.set(dut.o_ready, ready)
            rows.append((1, ready, int(op), int(a), int(b), int(tag), int(saturate)))

            output_valid = int(ctx.get(dut.o_valid))
            input_ready = int(ctx.get(dut.i_ready))
            trace.append({
                "cycle": cycle,
                "o_valid": output_valid,
                "o_ready": ready,
                "o_result": int(ctx.get(dut.o_result)),
                "o_sat": int(ctx.get(dut.o_sat)),
                "o_tag": int(ctx.get(dut.o_tag)),
                "i_ready": input_ready,
            })
            if output_valid and ready:
                accepted.append(_read_outputs(ctx, dut))

            await ctx.tick()
            if input_ready:
                index += 1
            cycle += 1

        for _ in range(drain):
            ctx.set(dut.i_valid, 0)
            ctx.set(dut.o_ready, 1)
            rows.append((0, 1, 0, 0, 0, 0, 0))

            output_valid = int(ctx.get(dut.o_valid))
            trace.append({
                "cycle": cycle,
                "o_valid": output_valid,
                "o_ready": 1,
                "o_result": int(ctx.get(dut.o_result)),
                "o_sat": int(ctx.get(dut.o_sat)),
                "o_tag": int(ctx.get(dut.o_tag)),
                "i_ready": int(ctx.get(dut.i_ready)),
            })
            if output_valid:
                accepted.append(_read_outputs(ctx, dut))

            await ctx.tick()
            cycle += 1

    sim.add_testbench(testbench)
    sim.run()
    return rows, accepted, trace


def expected_outputs(width, requests):
    """Reference results for ``requests``, in acceptance order."""

    outputs = []
    for op, a, b, tag, saturate in requests:
        result, sat = alu_reference(width, op, a, b, saturate)
        outputs.append((result, sat, tag))
    return outputs


def make_stimulus_text(rows, width, tag_width):
    data_mask = (1 << width) - 1
    tag_mask = (1 << tag_width) - 1
    return "\n".join(
        "{:x} {:x} {:x} {:x} {:x} {:x} {:x}".format(
            valid & 1, ready & 1, op & 0xf,
            a & data_mask, b & data_mask, tag & tag_mask, saturate & 1,
        )
        for valid, ready, op, a, b, tag, saturate in rows
    ) + "\n"


def _testbench_source(module_name, width, tag_width):
    return f"""
`timescale 1ns/1ps

module tb;
    localparam integer W = {width};
    localparam integer T = {tag_width};

    reg clk = 1'b0;
    reg rst = 1'b1;
    reg i_valid;
    reg [3:0] i_op;
    reg signed [W-1:0] i_a;
    reg signed [W-1:0] i_b;
    reg [T-1:0] i_tag;
    reg i_saturate;
    reg o_ready;

    wire i_ready;
    wire o_valid;
    wire signed [W-1:0] o_result;
    wire o_sat;
    wire [T-1:0] o_tag;

    integer fd;
    integer ofd;
    integer n;
    integer cycle = 0;
    reg [0:0] f_valid;
    reg [0:0] f_ready;
    reg [3:0] f_op;
    reg [W-1:0] f_a;
    reg [W-1:0] f_b;
    reg [T-1:0] f_tag;
    reg [0:0] f_sat;

    {module_name} dut(
        .clk(clk),
        .rst(rst),
        .i_valid(i_valid),
        .i_ready(i_ready),
        .i_op(i_op),
        .i_a(i_a),
        .i_b(i_b),
        .i_tag(i_tag),
        .i_saturate(i_saturate),
        .o_valid(o_valid),
        .o_ready(o_ready),
        .o_result(o_result),
        .o_sat(o_sat),
        .o_tag(o_tag)
    );

    always #5 clk = ~clk;

    always @(posedge clk) begin
        cycle <= cycle + 1;
        if (o_valid && o_ready) begin
            $fdisplay(ofd, "%0d %0d %0d %0d", cycle, $signed(o_result), o_sat, o_tag);
        end
    end

    initial begin
        rst = 1;
        i_valid = 0;
        i_op = 0;
        i_a = 0;
        i_b = 0;
        i_tag = 0;
        i_saturate = 0;
        o_ready = 0;

        ofd = $fopen("accepted.txt", "w");
        fd = $fopen("stimulus.txt", "r");

        @(posedge clk);
        @(negedge clk);
        rst = 0;
        while (!$feof(fd)) begin
            n = $fscanf(fd, "%h %h %h %h %h %h %h", f_valid, f_ready, f_op,
                        f_a, f_b, f_tag, f_sat);
            if (n == 7) begin
                i_valid = f_valid;
                o_ready = f_ready;
                i_op = f_op;
                i_a = f_a;
                i_b = f_b;
                i_tag = f_tag;
                i_saturate = f_sat;
                @(negedge clk);
            end
        end

        $fclose(fd);
        repeat (3) @(negedge clk);
        $fclose(ofd);
        $finish;
    end
endmodule
"""


def run_iverilog(verilog_text, rows, width, tag_width, workdir, module_name="saturating_alu"):
    """Compile the generated Verilog with a testbench and return accepted outputs."""

    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / "dut.v").write_text(verilog_text, encoding="utf-8")
    (workdir / "tb.v").write_text(
        _testbench_source(module_name, width, tag_width), encoding="utf-8")
    (workdir / "stimulus.txt").write_text(
        make_stimulus_text(rows, width, tag_width), encoding="utf-8")

    iverilog = shutil.which("iverilog")
    vvp = shutil.which("vvp")
    if iverilog is None or vvp is None:
        raise RuntimeError("iverilog and vvp are required for the Verilog simulation")

    compile_result = subprocess.run(
        [iverilog, "-g2012", "-o", "tb.vvp", "tb.v", "dut.v"],
        cwd=workdir, check=True, capture_output=True, text=True,
    )
    run_result = subprocess.run(
        [vvp, "tb.vvp"],
        cwd=workdir, check=True, capture_output=True, text=True,
    )
    if compile_result.stderr.strip():
        (workdir / "iverilog.stderr").write_text(compile_result.stderr, encoding="utf-8")
    if run_result.stderr.strip():
        (workdir / "vvp.stderr").write_text(run_result.stderr, encoding="utf-8")

    accepted = []
    cycles = []
    for line in (workdir / "accepted.txt").read_text(encoding="utf-8").splitlines():
        fields = line.split()
        if len(fields) != 4:
            continue
        cycle, result, sat, tag = (int(field) for field in fields)
        cycles.append(cycle)
        accepted.append((result, sat, tag))
    return accepted, cycles


def convert_verilog(dut, module_name="saturating_alu"):
    return verilog.convert(dut, name=module_name)


def _cell_width(cell):
    value = cell.get("parameters", {}).get("WIDTH", "1")
    return int(value, 2) if isinstance(value, str) else int(value)


def _netname_bits(module, names):
    bits = set()
    for name, info in module.get("netnames", {}).items():
        base = name.replace("\\", "").split(".")[-1]
        if base in names:
            bits.update(info["bits"])
    return bits


def read_json_metrics(path):
    module = json.loads(Path(path).read_text(encoding="utf-8"))["modules"]["saturating_alu"]
    cells = module["cells"]
    control_bits = _netname_bits(module, {"head", "tail", "count"})
    control_dff_cells = 0
    control_dff_bits = 0
    total_dff_cells = 0
    total_dff_bits = 0
    for cell in cells.values():
        if cell["type"] not in ("$dff", "$sdff", "$adff", "$aldff", "$dffe"):
            continue
        width = _cell_width(cell)
        total_dff_cells += 1
        total_dff_bits += width
        q_bits = set(cell["connections"].get("Q", ()))
        if q_bits & control_bits:
            control_dff_cells += 1
            control_dff_bits += width

    latches = [
        name for name, cell in cells.items()
        if "latch" in cell["type"].lower()
    ]
    return {
        "cells": len(cells),
        "dff_cells": total_dff_cells,
        "dff_bits": total_dff_bits,
        "control_dff_cells": control_dff_cells,
        "control_dff_bits": control_dff_bits,
        "latches": latches,
    }


def run_yosys(verilog_text, width, tag_width, workdir, module_name="saturating_alu"):
    """Synthesize the design and return RTL and gate-level metrics."""

    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / "dut.v").write_text(verilog_text, encoding="utf-8")

    yosys = shutil.which("yosys")
    if yosys is None:
        raise RuntimeError("yosys is required for synthesis")

    rtl_script = "\n".join([
        "read_verilog dut.v",
        "proc",
        "opt_clean",
        "write_json rtl.json",
    ])
    (workdir / "rtl.ys").write_text(rtl_script, encoding="utf-8")
    rtl_result = subprocess.run(
        [yosys, "-s", "rtl.ys"],
        cwd=workdir, check=True, capture_output=True, text=True,
    )
    (workdir / "rtl.log").write_text(rtl_result.stdout + rtl_result.stderr, encoding="utf-8")

    synth_script = "\n".join([
        "read_verilog dut.v",
        f"synth -top {module_name}",
        "check",
        "select -assert-none t:$_DLATCH_* t:$dlatch",
        "stat",
        "write_json synth.json",
    ])
    (workdir / "synth.ys").write_text(synth_script, encoding="utf-8")
    synth_result = subprocess.run(
        [yosys, "-s", "synth.ys"],
        cwd=workdir, check=True, capture_output=True, text=True,
    )
    (workdir / "yosys.log").write_text(synth_result.stdout + synth_result.stderr, encoding="utf-8")

    rtl = read_json_metrics(workdir / "rtl.json")
    gate = read_json_metrics(workdir / "synth.json")
    stat_lines = []
    stat_started = False
    for line in synth_result.stdout.splitlines():
        if line.strip().startswith("=== ") and "stat" not in line:
            continue
        if "Number of cells:" in line:
            stat_started = True
        if stat_started:
            stat_lines.append(line.rstrip())
    return {"width": width, "tag_width": tag_width, "rtl": rtl, "gate": gate, "stat": "\n".join(stat_lines)}
