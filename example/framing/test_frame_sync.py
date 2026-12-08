"""Directed and conversion tests for the frame synchronizer."""

import contextlib
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from myhdl import (
    ResetSignal,
    Signal,
    Simulation,
    StopSimulation,
    always,
    delay,
    instance,
    intbv,
)


HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from frame_sync import (  # noqa: E402
    HOLDOVER,
    LOCKED,
    SEARCH,
    VERIFY,
    frame_sync,
)


DEFAULT_PARAMS = dict(
    frame_len=8,
    phase_window=1,
    acquire_frames=2,
    holdover_frames=2,
)

MIN_PARAMS = dict(
    frame_len=4,
    phase_window=1,
    acquire_frames=2,
    holdover_frames=1,
)


def make_dut(params):
    clk = Signal(bool(0))
    reset_n = ResetSignal(0, active=0, isasync=False)
    start_pulse = Signal(bool(0))
    frame_pos = Signal(intbv(0, min=0, max=params["frame_len"]))
    sync_state = Signal(intbv(SEARCH, min=0, max=4))
    lock_event = Signal(bool(0))
    loss_event = Signal(bool(0))
    dut = frame_sync(
        clk,
        reset_n,
        start_pulse,
        frame_pos,
        sync_state,
        lock_event,
        loss_event,
        **params,
    )
    return clk, reset_n, start_pulse, frame_pos, sync_state, lock_event, loss_event, dut


def sim_trace(params, pulse_cycles, num_cycles, reset_cycles=()):
    clk, reset_n, start_pulse, frame_pos, sync_state, lock_event, loss_event, dut = make_dut(
        params
    )

    pulses = set(pulse_cycles)
    resets = set(reset_cycles)
    trace = []

    @always(delay(5))
    def clock():
        clk.next = not clk

    @instance
    def stimulus():
        reset_n.next = 0
        start_pulse.next = 0
        for _ in range(3):
            yield clk.posedge
        for cycle in range(num_cycles):
            yield clk.negedge
            reset_n.next = int(cycle not in resets)
            start_pulse.next = int(cycle in pulses)
            yield clk.posedge
            yield delay(1)
            trace.append(
                (
                    cycle,
                    int(sync_state),
                    int(frame_pos),
                    int(lock_event),
                    int(loss_event),
                )
            )
        raise StopSimulation()

    Simulation(dut, clock, stimulus).run(quiet=1)
    return trace


def _trace_dict(trace):
    return {entry[0]: entry[1:] for entry in trace}


def _find_tool(name):
    path = shutil.which(name)
    if path:
        return path
    pytest.skip("%s is required for the Verilog checks" % name)


@contextlib.contextmanager
def _workdir():
    path = Path.cwd() / (".frame_sync_test_%d" % time.time_ns())
    os.mkdir(str(path))
    try:
        yield path
    finally:
        shutil.rmtree(str(path), ignore_errors=True)


def _convert_verilog(params, directory):
    clk, reset_n, start_pulse, frame_pos, sync_state, lock_event, loss_event, dut = make_dut(
        params
    )
    dut.convert(hdl="Verilog", path=str(directory), name="frame_sync")
    return directory / "frame_sync.v"


def _write_testbench(directory, params, pulse_cycles, num_cycles, reset_cycles):
    width = max(1, (params["frame_len"] - 1).bit_length())
    pulse_terms = " || ".join("(cycle == %d)" % c for c in pulse_cycles) or "0"
    reset_terms = " || ".join("(cycle == %d)" % c for c in reset_cycles) or "0"
    tb = """\
module tb;
  reg clk = 0;
  reg reset_n = 0;
  reg start_pulse = 0;
    wire [{width_minus_one}:0] frame_pos;
  wire [1:0] sync_state;
  wire lock_event;
  wire loss_event;
  integer cycle;

  frame_sync dut (
    .clk(clk),
    .reset_n(reset_n),
    .start_pulse(start_pulse),
    .frame_pos(frame_pos),
    .sync_state(sync_state),
    .lock_event(lock_event),
    .loss_event(loss_event)
  );

  always #5 clk = ~clk;

  initial begin
    repeat (3) @(posedge clk);
    for (cycle = 0; cycle < {num_cycles}; cycle = cycle + 1) begin
      @(negedge clk);
      reset_n = !({reset_terms});
      start_pulse = ({pulse_terms});
      @(posedge clk);
      #1;
      $display("TRACE %0d %0d %0d %0d %0d",
               cycle, sync_state, frame_pos, lock_event, loss_event);
    end
    $finish;
  end
endmodule
""".format(
        width_minus_one=width - 1,
        num_cycles=num_cycles,
        pulse_terms=pulse_terms,
        reset_terms=reset_terms,
    )
    path = directory / "tb_frame_sync.v"
    path.write_text(tb, encoding="ascii")
    return path


def verilog_trace(directory, params, pulse_cycles, num_cycles, reset_cycles=()):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    verilog = _convert_verilog(params, directory)
    tb = _write_testbench(
        directory, params, pulse_cycles, num_cycles, reset_cycles
    )
    iverilog = _find_tool("iverilog")
    vvp = _find_tool("vvp")
    executable = directory / "sim.vvp"
    compile_result = subprocess.run(
        [iverilog, "-g2012", "-o", str(executable), str(verilog), str(tb)],
        capture_output=True,
        text=True,
    )
    assert compile_result.returncode == 0, compile_result.stdout + compile_result.stderr
    result = subprocess.run(
        [vvp, str(executable)],
        check=True,
        capture_output=True,
        text=True,
    )
    trace = []
    for line in result.stdout.splitlines():
        if line.startswith("TRACE "):
            fields = [int(field) for field in line.split()[1:]]
            trace.append(tuple(fields))
    return trace


def test_clean_input_locks_and_reports_frame_position():
    trace = sim_trace(DEFAULT_PARAMS, [0, 8, 16, 24, 32], 40)
    by_cycle = _trace_dict(trace)

    assert by_cycle[0][0] == VERIFY
    assert by_cycle[0][1] == 0
    for cycle in range(0, 8):
        assert by_cycle[cycle][0] == VERIFY
        assert by_cycle[cycle][1] == cycle % 8

    assert by_cycle[8] == (LOCKED, 0, 1, 0)
    for cycle in range(9, 40):
        assert by_cycle[cycle][0] == LOCKED
        assert by_cycle[cycle][1] == cycle % 8

    lock_cycles = [entry[0] for entry in trace if entry[3]]
    assert lock_cycles == [8]


def test_close_extra_pulses_do_not_take_over():
    trace = sim_trace(DEFAULT_PARAMS, [0, 1, 7, 8, 9, 16, 24], 26)
    by_cycle = _trace_dict(trace)

    for cycle in range(0, 8):
        assert by_cycle[cycle][0] == VERIFY
    assert by_cycle[1][1] == 1
    assert by_cycle[7][1] == 7

    assert by_cycle[8] == (LOCKED, 0, 1, 0)
    assert by_cycle[9][0] == LOCKED
    assert by_cycle[9][1] == 1
    assert by_cycle[16] == (LOCKED, 0, 0, 0)
    assert by_cycle[24] == (LOCKED, 0, 0, 0)

    lock_cycles = [entry[0] for entry in trace if entry[3]]
    assert lock_cycles == [8]


def test_missing_frame_holds_old_phase_then_relocks():
    trace = sim_trace(DEFAULT_PARAMS, [0, 8, 16, 24, 40, 48], 50)
    by_cycle = _trace_dict(trace)

    assert by_cycle[8] == (LOCKED, 0, 1, 0)
    assert by_cycle[24][0] == LOCKED

    # The expected boundary is cycle 32.  With a one-clock window the miss is
    # visible at cycle 34, and the old phase keeps counting through holdover.
    assert by_cycle[33][0] == LOCKED
    assert by_cycle[34][0] == HOLDOVER
    for cycle in range(34, 40):
        assert by_cycle[cycle][0] == HOLDOVER
        assert by_cycle[cycle][1] == cycle % 8

    assert by_cycle[40] == (LOCKED, 0, 1, 0)
    assert by_cycle[41][0] == LOCKED
    assert by_cycle[41][1] == 1
    assert all(entry[4] == 0 for entry in trace)


def test_holdover_expires_and_reattaches_to_new_phase():
    pulses = [0, 8, 16, 24] + [27, 35, 43, 51, 59, 67, 75]
    trace = sim_trace(DEFAULT_PARAMS, pulses, 80)
    by_cycle = _trace_dict(trace)

    assert by_cycle[8] == (LOCKED, 0, 1, 0)
    for cycle in range(24, 32):
        assert by_cycle[cycle][0] == LOCKED

    # Three consecutive missing boundaries expire two tolerated frames.
    assert by_cycle[33][0] == LOCKED
    assert by_cycle[34][0] == HOLDOVER
    assert by_cycle[42][0] == HOLDOVER
    assert by_cycle[50] == (SEARCH, 2, 0, 1)

    # The next pulse starts a new candidate, and the following one locks it.
    assert by_cycle[51] == (VERIFY, 0, 0, 0)
    assert by_cycle[59] == (LOCKED, 0, 1, 0)
    for cycle in range(59, 80):
        assert by_cycle[cycle][0] == LOCKED
        assert by_cycle[cycle][1] == (cycle - 51) % 8

    lock_cycles = [entry[0] for entry in trace if entry[3]]
    loss_cycles = [entry[0] for entry in trace if entry[4]]
    assert lock_cycles == [8, 59]
    assert loss_cycles == [50]


def test_reset_discards_pre_reset_phase_evidence():
    trace = sim_trace(
        DEFAULT_PARAMS, [0, 8, 16, 24, 32, 40], 42, reset_cycles=(18, 19)
    )
    by_cycle = _trace_dict(trace)

    assert by_cycle[8] == (LOCKED, 0, 1, 0)
    assert by_cycle[16][0] == LOCKED
    assert by_cycle[18] == (SEARCH, 0, 0, 0)
    assert by_cycle[19] == (SEARCH, 0, 0, 0)

    # A pulse at the old boundary does not instantly restore lock: the first
    # re-lock needs a fresh candidate and a fresh confirmation.
    assert by_cycle[24] == (VERIFY, 0, 0, 0)
    for cycle in range(25, 32):
        assert by_cycle[cycle][0] == VERIFY
        assert by_cycle[cycle][1] == (cycle - 24) % 8
    assert by_cycle[32] == (LOCKED, 0, 1, 0)

    lock_cycles = [entry[0] for entry in trace if entry[3]]
    assert lock_cycles == [8, 32]


def test_minimum_legal_frame_and_acquire_threshold_still_lock_fast():
    trace = sim_trace(MIN_PARAMS, [0, 4, 8, 12, 16], 20)
    by_cycle = _trace_dict(trace)

    assert by_cycle[0] == (VERIFY, 0, 0, 0)
    assert by_cycle[4] == (LOCKED, 0, 1, 0)
    for cycle in range(4, 20):
        assert by_cycle[cycle][0] == LOCKED
        assert by_cycle[cycle][1] == cycle % 4


def test_true_minimum_frame_length_two_still_locks():
    params = dict(
        frame_len=2,
        phase_window=0,
        acquire_frames=2,
        holdover_frames=1,
    )
    trace = sim_trace(params, [0, 2, 4, 6, 8], 10)
    by_cycle = _trace_dict(trace)

    assert by_cycle[0] == (VERIFY, 0, 0, 0)
    assert by_cycle[2] == (LOCKED, 0, 1, 0)
    for cycle in range(2, 10):
        assert by_cycle[cycle][0] == LOCKED
        assert by_cycle[cycle][1] == cycle % 2


def test_single_pulse_acquisition_is_rejected():
    with pytest.raises(ValueError):
        make_dut(dict(DEFAULT_PARAMS, acquire_frames=1))


def test_myhdl_and_verilog_traces_match():
    scenarios = [
        ("clean", DEFAULT_PARAMS, [0, 8, 16, 24, 32], (), 40),
        ("glitch", DEFAULT_PARAMS, [0, 1, 7, 8, 9, 16, 24], (), 26),
        ("missing", DEFAULT_PARAMS, [0, 8, 16, 24, 40, 48], (), 50),
        (
            "exit",
            DEFAULT_PARAMS,
            [0, 8, 16, 24, 27, 35, 43, 51, 59, 67, 75],
            (),
            80,
        ),
        ("reset", DEFAULT_PARAMS, [0, 8, 16, 24, 32, 40], (18, 19), 42),
        ("minimum", MIN_PARAMS, [0, 4, 8, 12, 16], (), 20),
    ]
    for name, params, pulses, resets, num_cycles in scenarios:
        with _workdir() as work:
            python_trace = sim_trace(params, pulses, num_cycles, resets)
            verilog = verilog_trace(work, params, pulses, num_cycles, resets)
            assert python_trace == verilog, name


def _synthesize(directory, params):
    directory.mkdir(parents=True, exist_ok=True)
    verilog = _convert_verilog(params, directory)
    yosys = _find_tool("yosys")
    script = (
        "read_verilog %s; synth -top frame_sync; "
        "select -assert-none t:$dlatch t:$_DLATCH_*; stat"
    ) % verilog.name
    result = subprocess.run(
        [yosys, "-Q", "-p", script],
        cwd=str(directory),
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise AssertionError(result.stdout + result.stderr)
    assert not re.search(r"latch inferred", result.stdout, re.IGNORECASE)
    return result.stdout


def _count_flip_flops(yosys_output):
    total = 0
    for line in yosys_output.splitlines():
        match = re.match(r"\s*(\d+)\s+(\S+)\s*$", line)
        if not match:
            continue
        count, cell = match.groups()
        if "DFF" in cell or "SDFF" in cell:
            total += int(count)
    return total


def test_synthesis_is_latch_free_and_counter_size_scales_logarithmically():
    with _workdir() as work:
        small = _synthesize(Path(work) / "n8", DEFAULT_PARAMS)
        large = _synthesize(
            Path(work) / "n64", dict(DEFAULT_PARAMS, frame_len=64)
        )

    ff_small = _count_flip_flops(small)
    ff_large = _count_flip_flops(large)

    # Frame position is the only counter whose width follows frame_len:
    # 3 bits for 8 and 6 bits for 64.  Allow a couple of implementation
    # registers around the state machine, but do not allow a frame-sized
    # register bank or memory.
    assert ff_small > 0 and ff_large > 0
    assert ff_large - ff_small <= 8
    assert ff_large - ff_small >= 3
    assert "Number of memories:" not in large

