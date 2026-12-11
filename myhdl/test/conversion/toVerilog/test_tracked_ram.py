"""Verilog conversion + Icarus simulation checks for ``myhdl.tracked_ram``.

The native MyHDL semantics are covered in
``myhdl/test/core/test_tracked_ram.py``.  This module converts the block with
the production ``_ToVerilogConvertor`` and replays the retained-edge scenario
in a real Icarus Verilog simulation, parsing the clock-correlated event
table emitted by the testbench.  It also re-runs the original plain
``gate_write`` pattern from the task reproducer to lock the unchanged legacy
interface and timing (``73, 73, 73, 95``).
"""

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from myhdl import always, block, Signal, intbv
from myhdl import (tracked_ram, make_tracked_ram_signals,
                    READ_OLD, READ_NEW)

_IVERILOG = shutil.which("iverilog")
_VVP = shutil.which("vvp")
pytestmark = pytest.mark.skipif(
    not (_IVERILOG and _VVP), reason="Icarus Verilog (iverilog/vvp) not found")

_EVENT_RE = re.compile(
    r"^EVENT (\d+) r=(\S+) acc=(\S+) val=(\S+) seq=(\S+) "
    r"sa=(\S+) coll=(\S+) st=(\S+)$")

_EXPECTED_OLD = [
    (1, 73, 1, 1, 1, 2, 0, 1),   # plain accepted read of addr2 -> old 73
    (2, 73, 1, 1, 2, 2, 1, 2),   # same-cycle write 95 + read, READ_OLD -> 73
    (3, 73, 0, 1, 2, 2, 0, 3),   # re off, addr -> 3: retained 73 / HOLD
    (4, 73, 0, 1, 2, 2, 0, 3),   # second hold cycle: stable
    (5, 95, 1, 1, 3, 2, 0, 1),   # first valid read after recovery -> 95
    (6, 95, 1, 1, 4, 2, 0, 1),   # equal consecutive read, own ordinal
    (7, 95, 1, 1, 5, 2, 0, 1),   # equal consecutive read, own ordinal
]

_EXPECTED_NEW = [
    (1, 73, 1, 1, 1, 2, 1, 2),   # collision write+read 73, WRITE_FIRST -> 73
    (2, 95, 1, 1, 2, 2, 1, 2),   # collision with 95 -> same-cycle new 95
    (3, 95, 1, 1, 3, 2, 0, 1),   # plain read afterwards -> 95
    (4, 95, 0, 1, 3, 2, 0, 3),   # read disabled: new value retained / HOLD
]


_OLD_TB = r"""
`timescale 1ns/1ps
module tb_tracked_old;
  reg clk = 1'b0;
  always #5 clk = ~clk;

  reg rst = 1'b1;
  reg we = 1'b0, re = 1'b0;
  reg [1:0] addr = 2'd0;
  reg [7:0] wdata = 8'd0;
  wire [7:0] rdata;
  wire read_accept, read_valid, rw_collision;
  wire [7:0] read_seq;
  wire [1:0] read_addr, read_status;

  tracked_ram dut (
    .clk(clk), .rst(rst), .we(we), .re(re), .addr(addr), .wdata(wdata),
    .rdata(rdata), .read_accept(read_accept), .read_valid(read_valid),
    .read_seq(read_seq), .read_addr(read_addr),
    .rw_collision(rw_collision), .read_status(read_status)
  );

  task show;
    input [31:0] id;
    begin
      $display("EVENT %0d r=%0d acc=%0d val=%0d seq=%0d sa=%0d coll=%0d st=%0d",
               id, rdata, read_accept, read_valid, read_seq, read_addr,
               rw_collision, read_status);
    end
  endtask

  initial begin
    @(negedge clk);          // synchronous reset edge has completed
    rst = 1'b0;
    we = 1'b1; re = 1'b0; addr = 2'd2; wdata = 8'd73;  // write 73 to addr 2
    @(negedge clk);
    we = 1'b0; re = 1'b1; addr = 2'd2;                 // plain read
    @(negedge clk); show(1);
    we = 1'b1; wdata = 8'd95;                           // collision: write 95 + read
    @(negedge clk); show(2);
    we = 1'b0; re = 1'b0; addr = 2'd3;                 // read off, addr moves
    @(negedge clk); show(3);
    @(negedge clk); show(4);                            // stable hold window
    re = 1'b1; addr = 2'd2;                            // recovery read
    @(negedge clk); show(5);
    @(negedge clk); show(6);                           // equal reads ...
    @(negedge clk); show(7);                           // ... distinct ordinals
    $display("DONE");
    $finish;
  end
endmodule
"""

_NEW_TB = r"""
`timescale 1ns/1ps
module tb_tracked_new;
  reg clk = 1'b0;
  always #5 clk = ~clk;

  reg rst = 1'b1;
  reg we = 1'b0, re = 1'b0;
  reg [1:0] addr = 2'd0;
  reg [7:0] wdata = 8'd0;
  wire [7:0] rdata;
  wire read_accept, read_valid, rw_collision;
  wire [7:0] read_seq;
  wire [1:0] read_addr, read_status;

  tracked_ram dut (
    .clk(clk), .rst(rst), .we(we), .re(re), .addr(addr), .wdata(wdata),
    .rdata(rdata), .read_accept(read_accept), .read_valid(read_valid),
    .read_seq(read_seq), .read_addr(read_addr),
    .rw_collision(rw_collision), .read_status(read_status)
  );

  task show;
    input [31:0] id;
    begin
      $display("EVENT %0d r=%0d acc=%0d val=%0d seq=%0d sa=%0d coll=%0d st=%0d",
               id, rdata, read_accept, read_valid, read_seq, read_addr,
               rw_collision, read_status);
    end
  endtask

  initial begin
    @(negedge clk);
    rst = 1'b0;
    we = 1'b1; re = 1'b1; addr = 2'd2; wdata = 8'd73;  // collision with 73
    @(negedge clk); show(1);
    wdata = 8'd95;                                      // collision with 95
    @(negedge clk); show(2);
    we = 1'b0;                                          // plain read
    @(negedge clk); show(3);
    re = 1'b0; addr = 2'd3;                            // retain new value
    @(negedge clk); show(4);
    $display("DONE");
    $finish;
  end
endmodule
"""


@block
def gate_write(clk, write_en, read_en, addr, value_in, value_out):
    """The original task reproducer: plain gated synchronous RAM."""
    data = [Signal(intbv(0)[8:]) for _ in range(4)]

    @always(clk.posedge)
    def process():
        if write_en:
            data[int(addr)].next = value_in
        if read_en:
            value_out.next = data[int(addr)]

    return process


_CLASSIC_TB = r"""
`timescale 1ns/10ps
module tb_classic_gate_write;
  logic clk = 0, write_en, read_en;
  logic [1:0] addr;
  logic [7:0] value_in;
  wire [7:0] value_out;

  gate_write dut (
    .clk(clk), .write_en(write_en), .read_en(read_en), .addr(addr),
    .value_in(value_in), .value_out(value_out));

  always #2 clk = ~clk;

  initial begin
    write_en = 1; read_en = 0; addr = 2; value_in = 73; #4;
    write_en = 0; read_en = 1; #4 $display("%0d", value_out);
    write_en = 1; value_in = 95; #4 $display("%0d", value_out);
    write_en = 0; read_en = 0; addr = 3; #4 $display("%0d", value_out);
    read_en = 1; addr = 2; #4 $display("%0d", value_out);
    $finish;
  end
endmodule
"""


def _convert_tracked(mode, work: Path) -> Path:
    signals = make_tracked_ram_signals(width=8, depth=4, id_width=8)
    dut = tracked_ram(depth=4, width=8, read_mode=mode, **signals)
    dut.convert(hdl="Verilog", path=str(work), testbench=False)
    return work / "tracked_ram.v"


def _run_icarus(work: Path, dut_file: Path, tb_name: str, tb_source: str,
                top: str):
    (work / tb_name).write_text(tb_source, encoding="utf-8")
    compile_cmd = [_IVERILOG, "-g2012", "-s", top, "-o", "run.vvp",
                   dut_file.name, tb_name]
    compiled = subprocess.run(compile_cmd, cwd=work, capture_output=True,
                               text=True, timeout=30)
    if compiled.returncode != 0:
        pytest.fail("iverilog compile failed:\nSTDOUT:\n%s\nSTDERR:\n%s"
                    % (compiled.stdout, compiled.stderr))
    sim = subprocess.run([_VVP, "run.vvp"], cwd=work, capture_output=True,
                        text=True, timeout=30)
    if sim.returncode != 0:
        pytest.fail("vvp failed:\n%s" % sim.stderr)
    return sim.stdout


def _parse_events(output):
    rows = []
    for line in output.splitlines():
        match = _EVENT_RE.match(line.strip())
        if match:
            values = tuple(int(x) for x in match.groups())
            assert "x" not in line.lower(), "undefined (X) status in: %s" % line
            rows.append(values)
    return rows


def test_old_mode_event_table_in_icarus():
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)
        dut_file = _convert_tracked(READ_OLD, work)
        output = _run_icarus(work, dut_file, "tb_old.v", _OLD_TB,
                             "tb_tracked_old")
    rows = _parse_events(output)
    assert rows == _EXPECTED_OLD, "event table mismatch:\n%s" % output


def test_new_mode_collision_in_icarus():
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)
        dut_file = _convert_tracked(READ_NEW, work)
        output = _run_icarus(work, dut_file, "tb_new.v", _NEW_TB,
                             "tb_tracked_new")
    rows = _parse_events(output)
    assert rows == _EXPECTED_NEW, "event table mismatch:\n%s" % output


def test_generated_rtl_is_single_clocked_process_without_latches():
    for mode in (READ_OLD, READ_NEW):
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            source = _convert_tracked(mode, work).read_text(encoding="utf-8")

        assert source.count("always @(posedge clk)") == 1
        assert "always @*" not in source and "always @(*)" not in source
        assert "latch" not in source.lower()
        # Exactly one physical storage array (the RAM itself): the tracking
        # state is counters/registers only, with no per-historical-read copy.
        assert source.count("reg [7:0] mem [0:4-1];") == 1
        assert "history" not in source.lower() and "log_mem" not in source
        # All qualification state is declared as clocked registers.
        for signal in ("read_seq", "read_status", "read_accept",
                      "rw_collision", "read_valid", "read_addr"):
            assert signal in source
            assert "reg" in source
        if mode == READ_OLD:
            # Old mode: the colliding read takes the stored word (old value).
            assert "rdata <= mem[addr];" in source
            assert "rdata <= wdata;" not in source
        else:
            # New mode: the collision branch drives the same-cycle write data
            # and the plain-read branch still takes the stored word.
            assert "rdata <= wdata;" in source
            assert "rdata <= mem[addr];" in source


def test_classic_gated_ram_still_emits_original_sequence():
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)
        signals = [Signal(bool(0)), Signal(bool(0)), Signal(bool(0)),
                   Signal(intbv(0)[2:]), Signal(intbv(0)[8:]),
                   Signal(intbv(0)[8:])]
        gate_write(*signals).convert(hdl="Verilog", path=str(work),
                                     testbench=False)
        output = _run_icarus(work, work / "gate_write.v", "tb_classic.v",
                             _CLASSIC_TB, "tb_classic_gate_write")
    values = [line.strip() for line in output.splitlines()
              if re.fullmatch(r"\d+", line.strip())]
    assert values[:4] == ["73", "73", "73", "95"], output


def main():
    """Run the Icarus checks directly and print the event tables."""
    raise SystemExit(pytest.main([__file__, "-v", "-s"] + sys.argv[1:]))


if __name__ == "__main__":
    main()

