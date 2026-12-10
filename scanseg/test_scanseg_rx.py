"""Acceptance tests for the scanline segment receiver.

Covers the three required sample classes:
* a stream that exactly fills lines,
* a segment that crosses the line boundary (truncation),
* segments adjacent to an empty line (zero-length newline),
plus idle cycles, zero-length no-ops and Verilog conversion.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from myhdl import (Signal, ResetSignal, intbv, instance, delay,
                   Simulation, StopSimulation, toVerilog)

from scanseg_rx import (scanseg_rx, ST_NONE, ST_OK, ST_TRUNC, ST_EMPTY)

LINE_WIDTH = 8
LEN_W = 5
LINE_W = 12
COL_W = (LINE_WIDTH - 1).bit_length()


def run_stream(cmds, post_idle=1):
    """Drive commands (len, newline) or None (idle), one per clock.

    Returns one record per cycle:
    (valid, status, line, col, len, trunc, eol).
    """
    clk = Signal(bool(0))
    reset = ResetSignal(0, active=0, isasync=True)
    cmd_valid = Signal(bool(0))
    cmd_len = Signal(intbv(0)[LEN_W:])
    cmd_newline = Signal(bool(0))
    cmd_ready = Signal(bool(0))
    out_valid = Signal(bool(0))
    out_status = Signal(intbv(0)[2:])
    out_line = Signal(intbv(0)[LINE_W:])
    out_col = Signal(intbv(0)[COL_W:])
    out_len = Signal(intbv(0)[LEN_W:])
    out_trunc = Signal(bool(0))
    out_eol = Signal(bool(0))

    dut = scanseg_rx(clk, reset,
                     cmd_valid, cmd_len, cmd_newline, cmd_ready,
                     out_valid, out_status, out_line, out_col,
                     out_len, out_trunc, out_eol,
                     LINE_WIDTH=LINE_WIDTH, LEN_W=LEN_W, LINE_W=LINE_W)

    records = []

    def capture():
        records.append((int(out_valid), int(out_status), int(out_line),
                        int(out_col), int(out_len), int(out_trunc),
                        int(out_eol)))

    @instance
    def clkgen():
        while True:
            clk.next = not clk
            yield delay(5)

    @instance
    def stimulus():
        reset.next = 0
        cmd_valid.next = 0
        yield delay(12)
        reset.next = 1
        yield clk.posedge
        yield delay(1)
        for cmd in cmds:
            if cmd is None:
                cmd_valid.next = 0
            else:
                cmd_valid.next = 1
                cmd_len.next = cmd[0]
                cmd_newline.next = bool(cmd[1])
            yield clk.negedge
            capture()
            yield clk.posedge
            yield delay(1)
        cmd_valid.next = 0
        for _ in range(post_idle):
            yield clk.negedge
            capture()
            yield clk.posedge
            yield delay(1)
        raise StopSimulation

    sim = Simulation(dut, clkgen, stimulus)
    sim.run()
    return records


def test_exact_fill():
    """Segments exactly fill each line; the next line starts on the
    immediately following clock with no bubble."""
    got = run_stream([(3, 0), (5, 0), (4, 0), (4, 0)])
    want = [
        (1, ST_OK, 0, 0, 3, 0, 0),
        (1, ST_OK, 0, 3, 5, 0, 1),  # fills line 0 -> eol
        (1, ST_OK, 1, 0, 4, 0, 0),  # next line starts next clock
        (1, ST_OK, 1, 4, 4, 0, 1),  # fills line 1
        (0, ST_NONE, 2, 0, 0, 0, 0),
    ]
    assert got == want


def test_cross_line_boundary():
    """An overlong segment is clamped to the remaining positions, the
    truncation is visible, and the successor starts at column 0 of the
    next line (the dropped tail is not charged to it)."""
    got = run_stream([(6, 0), (5, 0), (3, 0)])
    want = [
        (1, ST_OK, 0, 0, 6, 0, 0),
        (1, ST_TRUNC, 0, 6, 2, 1, 1),  # only 2 of 5 fit
        (1, ST_OK, 1, 0, 3, 0, 0),     # not (1, 3, ...): no left gap
        (0, ST_NONE, 1, 3, 0, 0, 0),
    ]
    assert got == want


def test_empty_line_neighbour():
    """A zero-length newline consumes no pixel but the following
    segment's position shows the empty line really happened."""
    got = run_stream([(2, 1), (0, 1), (3, 0), (1, 0)])
    want = [
        (1, ST_OK, 0, 0, 2, 0, 1),    # newline ends line 0
        (1, ST_EMPTY, 1, 0, 0, 0, 1),  # empty line 1
        (1, ST_OK, 2, 0, 3, 0, 0),    # lands on line 2
        (1, ST_OK, 2, 3, 1, 0, 0),
        (0, ST_NONE, 2, 4, 0, 0, 0),
    ]
    assert got == want


def test_idle_and_zero_length_noop():
    """Idle cycles report ST_NONE; a zero-length command without a
    newline marker consumes nothing and moves nothing."""
    got = run_stream([None, (0, 0), (1, 0)], post_idle=0)
    want = [
        (0, ST_NONE, 0, 0, 0, 0, 0),
        (1, ST_OK, 0, 0, 0, 0, 0),
        (1, ST_OK, 0, 0, 1, 0, 0),  # position untouched by the no-op
    ]
    assert got == want


def test_passthrough_lengths():
    """A normal in-bounds stream keeps its original lengths."""
    got = run_stream([(1, 0), (2, 0), (3, 0)], post_idle=0)
    want = [
        (1, ST_OK, 0, 0, 1, 0, 0),
        (1, ST_OK, 0, 1, 2, 0, 0),
        (1, ST_OK, 0, 3, 3, 0, 0),
    ]
    assert got == want


def test_verilog_conversion(tmp_path):
    """The block converts to synthesizable Verilog (small counters and
    combinational logic only, no latches)."""
    clk = Signal(bool(0))
    reset = ResetSignal(0, active=0, isasync=True)
    cmd_valid = Signal(bool(0))
    cmd_len = Signal(intbv(0)[LEN_W:])
    cmd_newline = Signal(bool(0))
    cmd_ready = Signal(bool(0))
    out_valid = Signal(bool(0))
    out_status = Signal(intbv(0)[2:])
    out_line = Signal(intbv(0)[LINE_W:])
    out_col = Signal(intbv(0)[COL_W:])
    out_len = Signal(intbv(0)[LEN_W:])
    out_trunc = Signal(bool(0))
    out_eol = Signal(bool(0))

    dut = scanseg_rx(clk, reset,
                     cmd_valid, cmd_len, cmd_newline, cmd_ready,
                     out_valid, out_status, out_line, out_col,
                     out_len, out_trunc, out_eol,
                     LINE_WIDTH=LINE_WIDTH, LEN_W=LEN_W, LINE_W=LINE_W)

    cwd = os.getcwd()
    os.chdir(str(tmp_path))
    try:
        toVerilog(dut)
    finally:
        os.chdir(cwd)

    verilog = (tmp_path / "scanseg_rx.v").read_text()
    assert "always @(posedge clk" in verilog
    assert "latch" not in verilog.lower()


if __name__ == "__main__":
    import tempfile
    from pathlib import Path

    test_exact_fill()
    test_cross_line_boundary()
    test_empty_line_neighbour()
    test_idle_and_zero_length_noop()
    test_passthrough_lengths()
    with tempfile.TemporaryDirectory() as tmp:
        test_verilog_conversion(Path(tmp))
    print("all scanseg_rx tests passed")
