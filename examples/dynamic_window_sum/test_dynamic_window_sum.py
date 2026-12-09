from __future__ import annotations

import dataclasses
import os
import random
import shutil
import subprocess
from pathlib import Path

import pytest


HERE = Path(__file__).resolve().parent
RTL_PATH = HERE / "dynamic_window_sum.v"


def _resolve_tool(executable_name: str) -> Path | None:
    candidate_roots: list[Path] = []
    env_root = os.environ.get("OSS_CAD_SUITE_ROOT")
    if env_root:
        candidate_roots.append(Path(env_root))
    candidate_roots.append(
        Path(
            r"E:\GSB\lowlevel-formal-20261209\tools\cad"
            r"\oss-cad-suite"
        )
    )

    for root in candidate_roots:
        candidate = root / "bin" / executable_name
        if candidate.is_file():
            return candidate

    found = shutil.which(executable_name)
    return Path(found) if found else None


IVERILOG = _resolve_tool("iverilog.exe") or _resolve_tool("iverilog")
VVP = _resolve_tool("vvp.exe") or _resolve_tool("vvp")
IVL_BASE = IVERILOG.parents[1] / "lib" / "ivl" if IVERILOG else None

pytestmark = pytest.mark.skipif(
    IVERILOG is None or VVP is None,
    reason="Icarus Verilog (iverilog/vvp) is required",
)


@dataclasses.dataclass(frozen=True)
class Config:
    data_width: int = 8
    max_window: int = 6
    tag_width: int = 2
    round_width: int = 2
    fifo_depth: int = 4
    sum_width: int = 8

    @property
    def window_width(self) -> int:
        return max(1, self.max_window.bit_length())

    @property
    def acc_width(self) -> int:
        return self.data_width + self.window_width

    @property
    def tag_mask(self) -> int:
        return (1 << self.tag_width) - 1

    @property
    def round_mask(self) -> int:
        return (1 << self.round_width) - 1

    @property
    def sum_mask(self) -> int:
        return (1 << self.sum_width) - 1


@dataclasses.dataclass
class Cycle:
    rst: bool = False
    round_reset: bool = False
    status_clear: bool = False
    valid: bool = False
    data: int = 0
    window: int = 1
    tag: int = 0
    ready: bool = True


class GoldenWindowSum:
    def __init__(self, config: Config):
        self.config = config
        self.ring: list[int] = []
        self.queue: list[dict[str, int]] = []
        self.round_id = 1
        self.overflow_sticky = False
        self.observations: list[dict[str, int]] = []
        self.events: list[tuple[int, dict[str, int]]] = []
        self.last_accept = False

    def effective_window(self, requested: int) -> int:
        if requested == 0:
            return 1
        return min(requested, self.config.max_window)

    def step(self, index: int, cycle: Cycle) -> dict[str, int]:
        config = self.config
        pre_valid = bool(self.queue)
        head = self.queue[0] if pre_valid else None
        output_pop = pre_valid and cycle.ready
        fifo_full = len(self.queue) >= config.fifo_depth
        push_allowed = not fifo_full or output_pop
        sample_ready = (
            not cycle.rst and not cycle.round_reset and push_allowed
        )
        accepted = bool(cycle.valid and sample_ready)
        self.last_accept = accepted
        effective_window = self.effective_window(cycle.window)

        observation = {
            "cycle": index,
            "sample_ready": int(sample_ready),
            "result_valid": int(pre_valid),
            "result_sum": head["sum"] if head else 0,
            "result_window": head["window"] if head else 0,
            "result_count": head["count"] if head else 0,
            "result_tag": head["tag"] if head else 0,
            "result_round": head["round"] if head else 0,
            "result_overflow": head["overflow"] if head else 0,
            "overflow_sticky": int(self.overflow_sticky),
            "sample_count": len(self.ring),
            "active_window": effective_window,
            "output_count": len(self.queue),
            "round_current": self.round_id,
        }

        if output_pop:
            consumed = self.queue.pop(0)
            self.events.append((index, consumed))

        if cycle.rst:
            self.ring.clear()
            self.queue.clear()
            self.round_id = 1
            self.overflow_sticky = False
        else:
            if accepted:
                data_mask = (1 << config.data_width) - 1
                self.ring.append(cycle.data & data_mask)
                if len(self.ring) > config.max_window:
                    self.ring.pop(0)

                selected = self.ring[-effective_window:]
                exact_sum = sum(selected)
                count = len(selected)
                overflow = (
                    exact_sum >= (1 << config.sum_width)
                    if config.sum_width < config.acc_width
                    else False
                )
                payload = {
                    "sum": exact_sum & config.sum_mask,
                    "window": effective_window,
                    "count": count,
                    "tag": cycle.tag & config.tag_mask,
                    "round": self.round_id & config.round_mask,
                    "overflow": int(overflow),
                }
                self.queue.append(payload)

                if cycle.status_clear:
                    self.overflow_sticky = False
                elif overflow:
                    self.overflow_sticky = True
            elif cycle.status_clear:
                self.overflow_sticky = False

            if cycle.round_reset:
                self.round_id = (
                    self.round_id + 1
                ) & config.round_mask
                self.ring.clear()

        self.observations.append(observation)
        return observation


class CycleBuilder:
    def __init__(self, config: Config):
        self.golden = GoldenWindowSum(config)
        self.cycles: list[Cycle] = []
        self.index = 0

    def tick(self, **kwargs: object) -> tuple[Cycle, bool]:
        cycle = Cycle(**kwargs)  # type: ignore[arg-type]
        self.golden.step(self.index, cycle)
        self.cycles.append(cycle)
        self.index += 1
        return cycle, self.golden.last_accept

    def reset(self, cycles: int = 2) -> None:
        for _ in range(cycles):
            self.tick(rst=True, valid=False, ready=False)


def send_sample(
    builder: CycleBuilder,
    value: int,
    window: int,
    tag: int = 0,
    ready: bool = True,
    **kwargs: object,
) -> tuple[Cycle, bool]:
    return builder.tick(
        valid=True,
        data=value,
        window=window,
        tag=tag,
        ready=ready,
        **kwargs,
    )


def empty_cycle(
    builder: CycleBuilder,
    window: int = 1,
    ready: bool = True,
    **kwargs: object,
) -> None:
    builder.tick(valid=False, window=window, ready=ready, **kwargs)


def drain_outputs(builder: CycleBuilder, cycles: int) -> None:
    for _ in range(cycles):
        empty_cycle(builder, window=1, ready=True)


def build_narrative() -> tuple[list[Cycle], GoldenWindowSum, Config]:
    config = Config(
        data_width=8,
        max_window=6,
        tag_width=2,
        round_width=2,
        fifo_depth=4,
        sum_width=16,
    )
    builder = CycleBuilder(config)
    builder.reset(2)

    for value in (10, 20, 30, 40, 50, 60):
        send_sample(builder, value, 6, tag=0)
    empty_cycle(builder, window=6)

    send_sample(builder, 70, 2, tag=1)
    send_sample(builder, 80, 2, tag=1)
    send_sample(builder, 90, 2, tag=2)
    empty_cycle(builder, window=2)

    send_sample(builder, 100, 5, tag=2)
    send_sample(builder, 110, 5, tag=0)
    drain_outputs(builder, 10)

    drain_outputs(builder, config.fifo_depth + 2)
    empty_cycle(builder, ready=False)

    for value, window, tag in (
        (1, 3, 0),
        (2, 3, 1),
        (3, 3, 2),
        (4, 3, 3),
    ):
        send_sample(builder, value, window, tag=tag, ready=False)

    assert len(builder.golden.queue) == config.fifo_depth
    builder.tick(round_reset=True, valid=False, ready=False)
    assert builder.golden.round_id == 2
    drain_outputs(builder, config.fifo_depth + 2)
    assert not builder.golden.queue

    send_sample(builder, 123, 2, tag=1, ready=True)
    drain_outputs(builder, 5)

    send_sample(builder, 200, 1, tag=0, ready=False)
    send_sample(builder, 201, 1, tag=1, ready=False)
    assert len(builder.golden.queue) == 2
    builder.reset(2)
    assert not builder.golden.queue
    assert builder.golden.round_id == 1

    send_sample(builder, 77, 1, tag=0, ready=True)
    drain_outputs(builder, 5)

    return builder.cycles, builder.golden, config


def build_random(seed: int) -> tuple[list[Cycle], GoldenWindowSum, Config]:
    config = Config(
        data_width=8,
        max_window=6,
        tag_width=3,
        round_width=2,
        fifo_depth=4,
        sum_width=8,
    )
    rng = random.Random(seed)
    builder = CycleBuilder(config)
    builder.reset(2)

    current: tuple[int, int, int] | None = None
    for tick_index in range(260):
        if tick_index == 100:
            builder.reset(2)
            current = None

        if current is None and rng.random() < 0.85:
            current = (
                rng.randrange(1 << config.data_width),
                rng.randint(1, config.max_window),
                rng.randrange(1 << config.tag_width),
            )

        cycle, accepted = builder.tick(
            valid=current is not None,
            data=current[0] if current is not None else 0,
            window=(
                current[1]
                if current is not None
                else rng.randint(1, config.max_window)
            ),
            tag=current[2] if current is not None else 0,
            ready=rng.random() < 0.72,
            round_reset=tick_index in (40, 150),
            status_clear=rng.random() < 0.03,
        )
        assert cycle is not None
        if accepted:
            current = None

    drain_outputs(builder, config.fifo_depth + 6)
    return builder.cycles, builder.golden, config


def build_testbench(cycles: list[Cycle], config: Config) -> str:
    cycle_count = len(cycles)
    init_lines: list[str] = []
    for index, cycle in enumerate(cycles):
        init_lines.append(f"v_rst[{index}] = 1'b{int(cycle.rst)};")
        init_lines.append(f"v_round_reset[{index}] = 1'b{int(cycle.round_reset)};")
        init_lines.append(f"v_status_clear[{index}] = 1'b{int(cycle.status_clear)};")
        init_lines.append(f"v_valid[{index}] = 1'b{int(cycle.valid)};")
        init_lines.append(f"v_ready[{index}] = 1'b{int(cycle.ready)};")
        init_lines.append(
            f"v_data[{index}] = {config.data_width}'d{cycle.data & ((1 << config.data_width) - 1)};"
        )
        init_lines.append(
            f"v_window[{index}] = {config.window_width}'d{cycle.window};"
        )
        init_lines.append(
            f"v_tag[{index}] = {config.tag_width}'d{cycle.tag & config.tag_mask};"
        )

    init_text = "\n".join(f"    {line}" for line in init_lines)

    return f"""`timescale 1ns/1ps
module tb_dynamic_window_sum;
    localparam integer DATA_WIDTH = {config.data_width};
    localparam integer MAX_WINDOW = {config.max_window};
    localparam integer TAG_WIDTH = {config.tag_width};
    localparam integer ROUND_WIDTH = {config.round_width};
    localparam integer OUTPUT_FIFO_DEPTH = {config.fifo_depth};
    localparam integer SUM_WIDTH = {config.sum_width};
    localparam integer WINDOW_WIDTH = $clog2(MAX_WINDOW + 1);
    localparam integer FIFO_COUNT_WIDTH = $clog2(OUTPUT_FIFO_DEPTH + 1);

    reg clk;
    reg rst;
    reg [DATA_WIDTH-1:0] sample_data;
    reg sample_valid;
    wire sample_ready;
    reg [WINDOW_WIDTH-1:0] window_len;
    reg [TAG_WIDTH-1:0] config_tag;
    reg round_reset;
    reg status_clear;

    wire [SUM_WIDTH-1:0] result_sum;
    wire [WINDOW_WIDTH-1:0] result_window;
    wire [WINDOW_WIDTH-1:0] result_count;
    wire [TAG_WIDTH-1:0] result_tag;
    wire [ROUND_WIDTH-1:0] result_round;
    wire result_overflow;
    wire result_valid;
    reg result_ready;

    wire overflow_sticky;
    wire [WINDOW_WIDTH-1:0] sample_count;
    wire [WINDOW_WIDTH-1:0] active_window;
    wire [FIFO_COUNT_WIDTH-1:0] output_count;
    wire [ROUND_WIDTH-1:0] round_current;

    reg v_rst [0:{cycle_count - 1}];
    reg v_round_reset [0:{cycle_count - 1}];
    reg v_status_clear [0:{cycle_count - 1}];
    reg v_valid [0:{cycle_count - 1}];
    reg v_ready [0:{cycle_count - 1}];
    reg [DATA_WIDTH-1:0] v_data [0:{cycle_count - 1}];
    reg [WINDOW_WIDTH-1:0] v_window [0:{cycle_count - 1}];
    reg [TAG_WIDTH-1:0] v_tag [0:{cycle_count - 1}];

    dynamic_window_sum #(
        .DATA_WIDTH(DATA_WIDTH),
        .MAX_WINDOW(MAX_WINDOW),
        .TAG_WIDTH(TAG_WIDTH),
        .ROUND_WIDTH(ROUND_WIDTH),
        .OUTPUT_FIFO_DEPTH(OUTPUT_FIFO_DEPTH),
        .SUM_WIDTH(SUM_WIDTH)
    ) dut (
        .clk(clk),
        .rst(rst),
        .sample_data(sample_data),
        .sample_valid(sample_valid),
        .sample_ready(sample_ready),
        .window_len(window_len),
        .config_tag(config_tag),
        .round_reset(round_reset),
        .status_clear(status_clear),
        .result_sum(result_sum),
        .result_window(result_window),
        .result_count(result_count),
        .result_tag(result_tag),
        .result_round(result_round),
        .result_overflow(result_overflow),
        .result_valid(result_valid),
        .result_ready(result_ready),
        .overflow_sticky(overflow_sticky),
        .sample_count(sample_count),
        .active_window(active_window),
        .output_count(output_count),
        .round_current(round_current)
    );

    initial clk = 1'b0;
    always #5 clk = ~clk;

    integer cycle_index;
    initial begin
        rst = 1'b1;
        sample_valid = 1'b0;
        sample_data = {{{{DATA_WIDTH{{1'b0}}}}}};
        window_len = {{{{WINDOW_WIDTH{{1'b0}}}}}};
        config_tag = {{{{TAG_WIDTH{{1'b0}}}}}};
        round_reset = 1'b0;
        status_clear = 1'b0;
        result_ready = 1'b1;

{init_text}

        for (cycle_index = 0; cycle_index < {cycle_count}; cycle_index = cycle_index + 1) begin
            @(negedge clk);
            rst = v_rst[cycle_index];
            round_reset = v_round_reset[cycle_index];
            status_clear = v_status_clear[cycle_index];
            sample_valid = v_valid[cycle_index];
            result_ready = v_ready[cycle_index];
            sample_data = v_data[cycle_index];
            window_len = v_window[cycle_index];
            config_tag = v_tag[cycle_index];

            @(posedge clk);
            $display("CYC,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d",
                cycle_index,
                sample_ready,
                result_valid,
                result_sum,
                result_window,
                result_count,
                result_tag,
                result_round,
                result_overflow,
                overflow_sticky,
                sample_count,
                active_window,
                output_count,
                round_current);

            if (result_valid && result_ready) begin
                $display("HS,%0d,%0d,%0d,%0d,%0d,%0d,%0d",
                    cycle_index,
                    result_sum,
                    result_window,
                    result_count,
                    result_tag,
                    result_round,
                    result_overflow);
            end
        end

        #1;
        $display("FINAL,%0d,%0d,%0d,%0d",
            overflow_sticky, output_count, sample_count, round_current);
        $finish;
    end
endmodule
"""


def parse_integer(value: str) -> int | None:
    try:
        return int(value)
    except ValueError:
        return None


def parse_simulation_output(stdout: str) -> tuple[list[dict[str, int | None]], list[dict[str, int]], dict[str, int]]:
    cycles: list[dict[str, int | None]] = []
    handshakes: list[dict[str, int]] = []
    final: dict[str, int] = {}

    for line in stdout.splitlines():
        fields = line.split(",")
        if not fields or fields[0] == "":
            continue
        if fields[0] == "CYC":
            values = [parse_integer(item) for item in fields[1:]]
            cycles.append(
                {
                    "cycle": values[0],
                    "sample_ready": values[1],
                    "result_valid": values[2],
                    "result_sum": values[3],
                    "result_window": values[4],
                    "result_count": values[5],
                    "result_tag": values[6],
                    "result_round": values[7],
                    "result_overflow": values[8],
                    "overflow_sticky": values[9],
                    "sample_count": values[10],
                    "active_window": values[11],
                    "output_count": values[12],
                    "round_current": values[13],
                }
            )
        elif fields[0] == "HS":
            values = [int(item) for item in fields[1:]]
            handshakes.append(
                {
                    "cycle": values[0],
                    "sum": values[1],
                    "window": values[2],
                    "count": values[3],
                    "tag": values[4],
                    "round": values[5],
                    "overflow": values[6],
                }
            )
        elif fields[0] == "FINAL":
            values = [int(item) for item in fields[1:]]
            final = {
                "overflow_sticky": values[0],
                "output_count": values[1],
                "sample_count": values[2],
                "round_current": values[3],
            }

    return cycles, handshakes, final


def run_rtl_check(
    cycles: list[Cycle],
    golden: GoldenWindowSum,
    config: Config,
    tmp_path: Path,
) -> None:
    tmp_path.mkdir(parents=True, exist_ok=True)
    testbench_path = tmp_path / "tb_dynamic_window_sum.v"
    simulation_path = tmp_path / "dynamic_window_sum_sim.vvp"
    testbench_path.write_text(build_testbench(cycles, config), encoding="utf-8")

    compile_command = [
        str(IVERILOG),
        "-g2012",
        "-Wall",
    ]
    if IVL_BASE is not None and IVL_BASE.is_dir():
        compile_command.extend(["-B", str(IVL_BASE)])
    compile_command.extend(
        [
            "-o",
            str(simulation_path),
            str(RTL_PATH),
            str(testbench_path),
        ]
    )
    compile_result = subprocess.run(
        compile_command,
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=60,
    )
    compiler_output_exists = (
        simulation_path.is_file() and simulation_path.stat().st_size > 0
    )
    assert compile_result.returncode == 0 or compiler_output_exists, (
        "Icarus compilation failed\n"
        f"COMMAND:\n{' '.join(compile_command)}\n"
        f"STDOUT:\n{compile_result.stdout}\nSTDERR:\n{compile_result.stderr}"
    )

    run_result = subprocess.run(
        [str(VVP), "-M", "-", str(simulation_path)],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        timeout=60,
    )
    assert run_result.returncode == 0 or "FINAL," in run_result.stdout, (
        "Icarus simulation failed\n"
        f"COMMAND:\n{' '.join([str(VVP), '-M', '-', str(simulation_path)])}\n"
        f"STDOUT:\n{run_result.stdout}\nSTDERR:\n{run_result.stderr}"
    )

    rtl_cycles, rtl_handshakes, rtl_final = parse_simulation_output(
        run_result.stdout
    )

    assert len(rtl_cycles) == len(golden.observations), (
        f"cycle count mismatch: RTL={len(rtl_cycles)} "
        f"model={len(golden.observations)}\n{run_result.stdout}"
    )

    scalar_keys = (
        "sample_ready",
        "result_valid",
        "overflow_sticky",
        "sample_count",
        "active_window",
        "output_count",
        "round_current",
    )
    payload_keys = (
        "result_sum",
        "result_window",
        "result_count",
        "result_tag",
        "result_round",
        "result_overflow",
    )

    for index, (rtl_cycle, model_observation) in enumerate(
        zip(rtl_cycles, golden.observations)
    ):
        assert rtl_cycle["cycle"] == index
        for key in scalar_keys:
            assert rtl_cycle[key] == model_observation[key], (
                f"cycle {index} key {key}: RTL={rtl_cycle[key]} "
                f"model={model_observation[key]}\n"
                f"RTL line={rtl_cycle}\nstdout tail=\n{run_result.stdout[-4000:]}"
            )
        if model_observation["result_valid"]:
            for key in payload_keys:
                assert rtl_cycle[key] == model_observation[key], (
                    f"cycle {index} payload {key}: RTL={rtl_cycle[key]} "
                    f"model={model_observation[key]}\n"
                    f"RTL line={rtl_cycle}\nstdout tail=\n{run_result.stdout[-4000:]}"
                )

    handshake_keys = ("sum", "window", "count", "tag", "round", "overflow")
    rtl_handshake_events = [
        (
            handshake["cycle"],
            {key: handshake[key] for key in handshake_keys},
        )
        for handshake in rtl_handshakes
    ]
    assert rtl_handshake_events == golden.events, (
        "output handshake stream mismatch\n"
        f"RTL={rtl_handshake_events}\nMODEL={golden.events}\n"
        f"stdout tail=\n{run_result.stdout[-8000:]}"
    )

    assert rtl_final == {
        "overflow_sticky": int(golden.overflow_sticky),
        "output_count": len(golden.queue),
        "sample_count": len(golden.ring),
        "round_current": golden.round_id,
    }, f"final state mismatch: RTL={rtl_final} model={golden}"


def test_narrative_window_changes_backpressure_and_reset(tmp_path: Path) -> None:
    cycles, golden, config = build_narrative()

    payloads = [payload for _, payload in golden.events]
    by_sum = {
        (payload["sum"], payload["window"], payload["count"], payload["round"])
        for payload in payloads
    }

    assert (130, 2, 2, 1) in by_sum
    assert (150, 2, 2, 1) in by_sum
    assert (170, 2, 2, 1) in by_sum
    assert (400, 5, 5, 1) in by_sum
    assert (450, 5, 5, 1) in by_sum
    assert (211, 3, 3, 1) in by_sum
    assert (113, 3, 3, 1) in by_sum
    assert (6, 3, 3, 1) in by_sum
    assert (9, 3, 3, 1) in by_sum
    assert (123, 2, 1, 2) in by_sum
    assert (77, 1, 1, 1) in by_sum

    short_change_event = next(
        payload
        for payload in payloads
        if payload["sum"] == 130
        and payload["window"] == 2
        and payload["tag"] == 1
    )
    assert short_change_event["count"] == 2

    retained_expansion_event = next(
        payload
        for payload in payloads
        if payload["sum"] == 400
        and payload["window"] == 5
        and payload["tag"] == 2
    )
    assert retained_expansion_event["count"] == 5

    old_round_pending = [
        payload for payload in payloads if payload["round"] == 1 and payload["tag"] == 3
    ]
    assert old_round_pending == [
        {"sum": 9, "window": 3, "count": 3, "tag": 3, "round": 1, "overflow": 0}
    ]

    run_rtl_check(cycles, golden, config, tmp_path / "narrative")


@pytest.mark.parametrize("seed", [101, 202, 303])
def test_random_mixed_windows_and_stalls_match_rtl(
    tmp_path: Path, seed: int
) -> None:
    cycles, golden, config = build_random(seed)
    run_rtl_check(cycles, golden, config, tmp_path / f"random_{seed}")


def test_exact_accumulator_width_has_no_false_overflow(tmp_path: Path) -> None:
    config = Config(
        data_width=16,
        max_window=4,
        tag_width=2,
        round_width=2,
        fifo_depth=4,
        sum_width=19,
    )
    builder = CycleBuilder(config)
    builder.reset(2)

    for value, window, tag in (
        (1000, 4, 0),
        (2000, 4, 1),
        (3000, 2, 2),
        (4000, 2, 3),
    ):
        send_sample(builder, value, window, tag=tag, ready=True)
    drain_outputs(builder, 8)

    assert all(payload["overflow"] == 0 for _, payload in builder.golden.events)
    run_rtl_check(cycles=builder.cycles, golden=builder.golden, config=config,
                  tmp_path=tmp_path / "exact_width")


def test_pending_output_spans_shortening_and_expansion(
    tmp_path: Path,
) -> None:
    config = Config(
        data_width=8,
        max_window=8,
        tag_width=2,
        round_width=2,
        fifo_depth=8,
        sum_width=16,
    )
    builder = CycleBuilder(config)
    builder.reset(2)

    for value in range(10, 90, 10):
        send_sample(builder, value, 8, tag=0, ready=True)
    drain_outputs(builder, 12)
    assert not builder.golden.queue

    send_sample(builder, 90, 8, tag=1, ready=False)
    send_sample(builder, 100, 3, tag=2, ready=False)
    send_sample(builder, 110, 3, tag=2, ready=False)
    send_sample(builder, 120, 6, tag=3, ready=False)

    drain_outputs(builder, 10)

    key_events = [
        payload
        for _, payload in builder.golden.events
        if payload["tag"] in (1, 2, 3)
    ]
    assert [
        (payload["sum"], payload["window"], payload["count"], payload["tag"])
        for payload in key_events
    ] == [
        (440, 8, 8, 1),
        (270, 3, 3, 2),
        (300, 3, 3, 2),
        (570, 6, 6, 3),
    ]

    run_rtl_check(
        builder.cycles,
        builder.golden,
        config,
        tmp_path / "pending_window_transitions",
    )


def test_rtl_source_file_exists() -> None:
    assert RTL_PATH.is_file()
    assert "module dynamic_window_sum" in RTL_PATH.read_text(encoding="utf-8")
