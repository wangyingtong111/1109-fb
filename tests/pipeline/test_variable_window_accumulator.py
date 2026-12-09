from __future__ import absolute_import
from __future__ import print_function

import random
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

from veriloggen.pipeline.window_accumulator import VariableWindowAccumulator


IVERILOG = shutil.which("iverilog")
VVP = shutil.which("vvp")
YOSYS = shutil.which("yosys")

pytestmark = pytest.mark.skipif(
    IVERILOG is None or VVP is None,
    reason="Icarus Verilog (iverilog/vvp) is required for this RTL regression",
)


@pytest.fixture()
def work_dir():
    root = Path(__file__).resolve().parent / ".window_rtl_tmp"
    root.mkdir(parents=True, exist_ok=True)
    directory = root / uuid.uuid4().hex
    directory.mkdir()
    try:
        yield directory
    finally:
        shutil.rmtree(directory, ignore_errors=True)
        try:
            root.rmdir()
        except OSError:
            pass


MAIN_SCENARIO = [
    # sample, valid, window, output_ready, round_clear
    (3, 1, 5, 1, 0),
    (7, 1, 5, 1, 0),
    (11, 1, 5, 1, 0),
    (13, 1, 3, 1, 0),   # window shortening and valid sample in the same beat
    (0, 0, 3, 0, 0),    # empty beat; published short result remains waiting
    (100, 0, 3, 0, 0),  # invalid sample value must not enter history
    (17, 1, 3, 0, 0),
    (19, 1, 5, 0, 0),   # widen and reuse retained history
    (0, 0, 5, 0, 0),
    (23, 1, 2, 0, 0),   # immediately excludes older samples
    (29, 1, 5, 0, 0),   # widen again to allowed retained history
    (0, 0, 5, 1, 0),
    (0, 0, 5, 1, 0),
    (31, 1, 3, 1, 0),
    (37, 1, 3, 1, 0),
    (41, 1, 5, 1, 0),
    (0, 0, 5, 1, 0),
    (0, 0, 5, 1, 0),
    (43, 1, 2, 1, 0),
    (0, 0, 2, 1, 0),
]

ROUND_SCENARIO = [
    (10, 1, 3, 0, 0),
    (20, 1, 3, 0, 0),
    (100, 1, 2, 0, 1),  # new round in the same beat as a valid sample
    (0, 0, 2, 1, 0),
    (0, 0, 2, 1, 0),
    (0, 0, 2, 1, 0),
]


def clamp_window(window, max_window):
    return max(1, min(int(window), max_window))


def simulate_reference_queue(scenario, max_window, output_depth):
    queue = []
    popped = []
    statuses = []
    accepted_total = 0
    history = []
    sequence = 0
    round_id = 0

    for cycle, (sample, valid, window, ready, round_clear) in enumerate(scenario):
        count = len(queue)
        full = count == output_depth
        pop = bool(ready and count)
        sample_ready = not (full and not ready)
        accepted = bool(valid and sample_ready)
        push = accepted and (not full or pop)

        if pop:
            popped.append(queue.pop(0))

        if round_clear:
            round_id += 1
            history = []
            sequence = 0

        if accepted:
            accepted_total += 1
            sequence += 1
            history.insert(0, sample)
            history = history[:max_window]
            used_window = clamp_window(window, max_window)
            record = (sum(history[:used_window]), used_window, sequence, round_id)
            queue.append(record)

        next_count = len(queue)
        statuses.append({
            "cycle": cycle + 1,
            "accepted_count": accepted_total,
            "history_count": len(history),
            "fifo_count": next_count,
            "sample_ready": int(sample_ready),
            "pop": int(pop),
            "push": int(push),
        })

    while queue:
        popped.append(queue.pop(0))

    return popped, statuses


def render_testbench(scenario, parameters):
    data_width = parameters["data_width"]
    window_width = parameters["window_width"]
    sum_width = parameters["sum_width"]
    sequence_width = parameters["sequence_width"]
    round_width = parameters["round_width"]
    module_name = parameters["name"]

    steps = []
    for index, (sample, valid, window, ready, round_clear) in enumerate(scenario):
        steps.append(
            "    step(%d, %d, %d, %d, %d, %d);"
            % (sample, valid, window, ready, round_clear, index)
        )
    step_calls = "\n".join(steps)

    return """`timescale 1ns/1ps

module tb;
  localparam DATA_WIDTH = {data_width};
  localparam WINDOW_WIDTH = {window_width};
  localparam SUM_WIDTH = {sum_width};
  localparam SEQUENCE_WIDTH = {sequence_width};
  localparam ROUND_WIDTH = {round_width};

  reg clk = 0;
  reg rst = 1;
  reg [DATA_WIDTH-1:0] sample = 0;
  reg sample_valid = 0;
  reg [WINDOW_WIDTH-1:0] window = 1;
  reg round_clear = 0;
  reg output_ready = 0;

  wire sample_ready;
  wire output_valid;
  wire [SUM_WIDTH-1:0] output_value;
  wire [WINDOW_WIDTH-1:0] output_window;
  wire [SEQUENCE_WIDTH-1:0] output_sequence;
  wire [ROUND_WIDTH-1:0] output_round;
  reg [SEQUENCE_WIDTH-1:0] accepted_count;
  reg [15:0] cycle_count;
  reg [WINDOW_WIDTH-1:0] history_count;
  reg [ROUND_WIDTH-1:0] round_id;
  reg [WINDOW_WIDTH-1:0] active_window;
  reg overflow;
  reg [4:0] fifo_count;
  integer tb_cycle = 0;

  {module_name} dut (
    .clk(clk), .rst(rst),
    .sample(sample), .sample_valid(sample_valid), .window(window),
    .round_clear(round_clear), .output_ready(output_ready),
    .sample_ready(sample_ready),
    .output_valid(output_valid), .output_value(output_value),
    .output_window(output_window), .output_sequence(output_sequence),
    .output_round(output_round),
    .accepted_count(accepted_count), .cycle_count(cycle_count),
    .history_count(history_count), .round_id(round_id),
    .active_window(active_window), .overflow(overflow),
    .fifo_count(fifo_count)
  );

  always #5 clk = ~clk;

  always @(posedge clk) begin
    if (!rst && sample_valid && sample_ready)
      $display("GSB_ACCEPT %0d %0d %0d", tb_cycle, sample, window);
    if (!rst && output_valid && output_ready)
      $display("GSB_POP %0d %0d %0d %0d",
               output_value, output_window, output_sequence, output_round);
  end

  task step;
    input integer s;
    input integer v;
    input integer w;
    input integer r;
    input integer rc;
    input integer idx;
    begin
      @(negedge clk);
      sample = s[DATA_WIDTH-1:0];
      sample_valid = v[0];
      window = w[WINDOW_WIDTH-1:0];
      output_ready = r[0];
      round_clear = rc[0];
      tb_cycle = idx;
      @(posedge clk);
      #1;
      $display("GSB_STATUS %0d %0d %0d %0d %0d %0d %0d",
               tb_cycle, accepted_count, cycle_count, history_count,
               fifo_count, active_window, overflow);
    end
  endtask

  initial begin
    rst = 1;
    repeat (3) @(posedge clk);
    @(negedge clk);
    rst = 0;
    #1;
{step_calls}

    sample_valid = 0;
    round_clear = 0;
    window = 2;
    output_ready = 1;
    repeat (16) @(posedge clk);
    #1;
    $display("GSB_DONE");
    $finish;
  end

  initial begin
    #100000;
    $display("GSB_TIMEOUT");
    $finish;
  end
endmodule
""".format(
        data_width=data_width,
        window_width=window_width,
        sum_width=sum_width,
        sequence_width=sequence_width,
        round_width=round_width,
        module_name=module_name,
        step_calls=step_calls,
    )


def run_rtl(tmp_path, scenario, parameters):
    dut = VariableWindowAccumulator(**parameters)
    tb_parameters = dict(parameters)
    for width_name in ("window_width", "sum_width", "sequence_width", "round_width"):
        tb_parameters.setdefault(width_name, getattr(dut, width_name))

    design_path = tmp_path / "window_accumulator.v"
    testbench_path = tmp_path / "tb_window_accumulator.v"
    sim_path = tmp_path / "trace.vvp"

    design_path.write_text(dut.to_verilog(), encoding="utf-8")
    testbench_path.write_text(
        render_testbench(scenario, tb_parameters), encoding="utf-8"
    )

    compile_result = subprocess.run(
        [IVERILOG, "-g2012", "-Wall", "-o", str(sim_path),
         str(design_path), str(testbench_path)],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert compile_result.returncode == 0, compile_result.stdout + compile_result.stderr

    simulation = subprocess.run(
        [VVP, str(sim_path)],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert simulation.returncode == 0, simulation.stdout + simulation.stderr
    assert "GSB_DONE" in simulation.stdout, simulation.stdout + simulation.stderr
    assert "GSB_TIMEOUT" not in simulation.stdout, simulation.stdout
    return simulation.stdout


def parse_events(log):
    pops = []
    statuses = []
    accepts = []
    for line in log.splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "GSB_POP":
            pops.append(tuple(map(int, parts[1:])))
        elif parts[0] == "GSB_STATUS":
            statuses.append(tuple(map(int, parts[1:])))
        elif parts[0] == "GSB_ACCEPT":
            accepts.append(tuple(map(int, parts[1:])))
    return accepts, pops, statuses


def test_main_variable_window_protocol(work_dir):
    parameters = dict(
        name="variable_window_accumulator",
        data_width=8,
        max_window=5,
        output_depth=8,
        sequence_width=16,
        cycle_width=16,
        round_width=4,
    )
    log = run_rtl(work_dir, MAIN_SCENARIO, parameters)
    accepts, pops, status_rows = parse_events(log)

    expected_pops, expected_statuses = simulate_reference_queue(
        MAIN_SCENARIO, parameters["max_window"], parameters["output_depth"]
    )

    assert len(accepts) == sum(
        valid for _sample, valid, _window, _ready, _rc in MAIN_SCENARIO
    )
    assert pops == expected_pops
    assert len(status_rows) == len(MAIN_SCENARIO)

    for row, expected in zip(status_rows, expected_statuses):
        (_cycle_tb, accepted_count, cycle_count, history_count,
         fifo_count, active_window, overflow) = row
        assert accepted_count == expected["accepted_count"]
        assert history_count == expected["history_count"]
        assert fifo_count == expected["fifo_count"]
        assert overflow == 0
        assert active_window == clamp_window(
            MAIN_SCENARIO[row[0]][2], parameters["max_window"]
        )

    cycle_counts = [row[2] for row in status_rows]
    assert cycle_counts == list(range(2, len(MAIN_SCENARIO) + 2))


def test_round_clear_separates_pending_rounds(work_dir):
    parameters = dict(
        name="round_window_accumulator",
        data_width=8,
        max_window=4,
        output_depth=4,
        sequence_width=8,
        cycle_width=16,
        round_width=4,
    )
    log = run_rtl(work_dir, ROUND_SCENARIO, parameters)
    _accepts, pops, _statuses = parse_events(log)

    assert pops == [
        (10, 3, 1, 0),
        (30, 3, 2, 0),
        (100, 2, 1, 1),
    ]


@pytest.mark.skipif(YOSYS is None, reason="Yosys is required for synthesis check")
def test_generated_design_is_latch_free(work_dir):
    parameters = dict(name="synth_window_accumulator", max_window=4, output_depth=4)
    dut = VariableWindowAccumulator(**parameters)
    design = work_dir / "window_accumulator.v"
    design.write_text(dut.to_verilog(), encoding="utf-8")

    result = subprocess.run(
        [YOSYS, "-Q", "-T", "-p",
         "read_verilog window_accumulator.v; proc; opt; "
         "select -assert-none t:$dlatch t:$adlatch; stat"],
        cwd=str(work_dir),
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_random_mixed_windows_and_backpressure(work_dir):
    rng = random.Random(76194)
    max_window = rng.randint(2, 6)
    output_depth = rng.randint(2, 8)
    scenario = []

    for _cycle in range(90):
        valid = rng.random() < 0.78
        scenario.append((
            rng.randint(0, 255),
            1 if valid else 0,
            rng.randint(1, max_window),
            1 if rng.random() < 0.65 else 0,
            0,
        ))

    for _cycle in range(output_depth + 4):
        scenario.append((0, 0, max_window, 1, 0))

    parameters = dict(
        name="random_window_accumulator",
        data_width=8,
        max_window=max_window,
        output_depth=output_depth,
        sequence_width=16,
        cycle_width=16,
        round_width=4,
    )

    log = run_rtl(work_dir, scenario, parameters)
    accepts, pops, status_rows = parse_events(log)
    expected_pops, expected_statuses = simulate_reference_queue(
        scenario, max_window, output_depth
    )

    assert pops == expected_pops
    assert len(accepts) == expected_statuses[-1]["accepted_count"]
    assert len(status_rows) == len(scenario)

    for row, expected in zip(status_rows, expected_statuses):
        assert row[1] == expected["accepted_count"]
        assert row[3] == expected["history_count"]
        assert row[4] == expected["fifo_count"]


def test_narrow_sum_overflow_is_sticky(work_dir):
    scenario = [
        (200, 1, 4, 1, 0),
        (200, 1, 4, 0, 0),
        (0, 0, 4, 0, 0),
    ]
    parameters = dict(
        name="overflow_window_accumulator",
        data_width=8,
        max_window=4,
        sum_width=4,
        output_depth=4,
    )

    log = run_rtl(work_dir, scenario, parameters)
    _accepts, _pops, status_rows = parse_events(log)

    assert status_rows[0][6] == 1
    assert all(row[6] == 1 for row in status_rows)
