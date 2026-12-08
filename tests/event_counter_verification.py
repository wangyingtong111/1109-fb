"""Cycle-accurate verification for the snapshot event counter.

Run from the repository root with either::

    python tests/event_counter_verification.py
    python -m pytest tests/test_lib_event_counter.py -q

The script builds deterministic waveforms for a narrow 8/4-bit configuration
and a wide 16/8-bit configuration, checks the Amaranth simulator against an
independent Python model, replays the same vectors through generated Verilog
with Icarus, and synthesizes both configurations with Yosys.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT))

from amaranth.back import verilog  # noqa: E402
from amaranth.lib.event_counter import SnapshotEventCounter  # noqa: E402
from amaranth.sim import Period, Simulator  # noqa: E402


KEYS = ("rst", "event", "clear", "snapshot_req", "read_en", "addr")
TRACE_FIELDS = [
    "cycle", "rst", "event", "clear", "snapshot_req", "read_en", "addr",
    "count", "round", "snapshot_count", "snapshot_round", "snapshot_valid",
    "snapshot_ack", "read_data", "read_valid", "read_ack", "clear_event",
]


@dataclass(frozen=True)
class Config:
    name: str
    width: int
    read_width: int
    round_width: int

    @property
    def segments(self) -> int:
        return (self.width + self.read_width - 1) // self.read_width

    @property
    def addr_width(self) -> int:
        return max(1, (self.segments - 1).bit_length())


CONFIGS = (
    Config("narrow_8x4", width=8, read_width=4, round_width=2),
    Config("wide_16x8", width=16, read_width=8, round_width=4),
)


@dataclass(frozen=True)
class Scenario:
    name: str
    title: str
    rows: list[dict[str, int]]
    expected_snapshot: tuple[int, int] | None = None


def configure_tool_path() -> None:
    candidates: list[Path] = []
    env_root = os.environ.get("GSB_TOOLCHAIN_ROOT")
    if env_root:
        candidates.append(Path(env_root) / "cad" / "oss-cad-suite" / "bin")

    script_path = Path(__file__).resolve()
    for parent in (script_path.parent, *script_path.parents):
        candidates.append(parent / "tools" / "cad" / "oss-cad-suite" / "bin")

    candidates.append(Path(
        r"E:\GSB\lowlevel-formal-20261209\tools\cad\oss-cad-suite\bin"
    ))

    path_parts = os.environ.get("PATH", "").split(os.pathsep)
    for candidate in candidates:
        if candidate.is_dir() and str(candidate) not in path_parts:
            os.environ["PATH"] = str(candidate) + os.pathsep + os.environ.get("PATH", "")
            path_parts = os.environ["PATH"].split(os.pathsep)


class ScenarioBuilder:
    def __init__(self, config: Config):
        self.config = config
        self.rows: list[dict[str, int]] = []

    def add(self, **values: int) -> int:
        row = {key: int(values.get(key, 0)) for key in KEYS}
        if not 0 <= row["addr"] < self.config.segments:
            raise ValueError("read address {} is out of range".format(row["addr"]))
        for key in KEYS[:-1]:
            if row[key] not in (0, 1):
                raise ValueError("{} must be binary, got {!r}".format(key, row[key]))
        self.rows.append(row)
        return len(self.rows) - 1

    def reset(self, cycles: int = 2) -> None:
        for _ in range(cycles):
            self.add(rst=1)

    def events(self, cycles: int) -> None:
        for _ in range(cycles):
            self.add(event=1)

    def idle(self, cycles: int) -> None:
        for _ in range(cycles):
            self.add()

    def snapshot(self, **values: int) -> None:
        self.add(snapshot_req=1, **values)

    def read_burst(self, addr: int, cycles: int,
                   event_pattern: tuple[int, ...] = ()) -> None:
        for index in range(cycles):
            event = event_pattern[index] if index < len(event_pattern) else 0
            self.add(read_en=1, addr=addr, event=event)


def build_atomic_read(config: Config, order: str) -> Scenario:
    builder = ScenarioBuilder(config)
    builder.reset(2)

    low_mask = (1 << config.read_width) - 1
    target = low_mask
    builder.events(target)
    builder.snapshot()

    high_addr = config.segments - 1
    low_addr = 0
    first_addr, second_addr = (high_addr, low_addr) if order == "high_first" else (
        low_addr, high_addr
    )

    builder.read_burst(first_addr, 3, (1, 0, 1))
    builder.idle(4)
    builder.events((1 << config.read_width) + 6)
    builder.read_burst(first_addr, 4, (1, 1, 0, 1))
    builder.idle(6)
    builder.events((1 << config.read_width) + 10)
    builder.read_burst(second_addr, 3, (1, 0, 1))
    builder.idle(5)
    builder.events((1 << config.read_width) + 8)
    builder.read_burst(second_addr, 4, (1, 1, 1, 0))
    builder.idle(3)

    title = "Atomic {} segment read with two low-half wraps".format(order)
    return Scenario("atomic_{}".format(order), title, builder.rows, (target, 0))


def build_clear_overlap(config: Config) -> Scenario:
    builder = ScenarioBuilder(config)
    builder.reset(2)
    builder.events(5)
    builder.add(clear=1, event=1, snapshot_req=1)
    builder.read_burst(config.segments - 1, 2)
    builder.read_burst(0, 2)
    builder.idle(2)
    return Scenario(
        "clear_event_overlap",
        "Clear and event coincide; event is assigned to the new round",
        builder.rows,
        (1, 1),
    )


def build_reset_interrupt(config: Config) -> Scenario:
    builder = ScenarioBuilder(config)
    builder.reset(2)
    builder.events(8)
    builder.add(clear=1, event=1, snapshot_req=1)
    builder.read_burst(config.segments - 1, 2)
    builder.add(rst=1, clear=1, event=1, snapshot_req=1)
    builder.reset(2)
    builder.events(3)
    builder.snapshot()
    builder.read_burst(0, 2)
    return Scenario(
        "clear_reset_interrupt",
        "Reset has priority over a clear/event/snapshot cycle",
        builder.rows,
        (3, 0),
    )


def build_new_snapshot(config: Config) -> Scenario:
    builder = ScenarioBuilder(config)
    builder.reset(2)
    builder.events(3)
    builder.snapshot()
    builder.read_burst(0, 2)
    builder.events(17)
    builder.read_burst(config.segments - 1, 2)
    builder.snapshot()
    builder.read_burst(0, 2)
    builder.read_burst(config.segments - 1, 2)
    return Scenario(
        "new_snapshot_after_read",
        "A new snapshot is requested immediately after the first read",
        builder.rows,
        (20, 0),
    )


def build_scenarios(config: Config) -> list[Scenario]:
    return [
        build_atomic_read(config, "high_first"),
        build_atomic_read(config, "low_first"),
        build_clear_overlap(config),
        build_reset_interrupt(config),
        build_new_snapshot(config),
    ]


def segment_value(value: int, addr: int, config: Config) -> int:
    shift = addr * config.read_width
    return (value >> shift) & ((1 << config.read_width) - 1)


def golden_run(rows: list[dict[str, int]], config: Config):
    count_mask = (1 << config.width) - 1
    round_mask = (1 << config.round_width) - 1

    count = 0
    round_value = 0
    snapshot_count = 0
    snapshot_round = 0
    snapshot_valid = 0
    snapshot_prev = 0
    snapshot_ack = 0
    records: list[dict[str, int]] = []
    accepts: list[dict[str, int]] = []

    for cycle, row in enumerate(rows):
        rst = row["rst"]
        event = row["event"]
        clear = row["clear"]
        snapshot_req = row["snapshot_req"]
        read_en = row["read_en"]
        addr = row["addr"]
        clear_event = clear & event

        if rst:
            count = 0
            round_value = 0
            snapshot_count = 0
            snapshot_round = 0
            snapshot_valid = 0
            snapshot_prev = 0
            snapshot_ack = 0
        else:
            take_snapshot = int(snapshot_req and not snapshot_prev)
            if clear:
                count = 1 if event else 0
                round_value = (round_value + 1) & round_mask
            elif event:
                count = (count + 1) & count_mask

            if take_snapshot:
                snapshot_count = count
                snapshot_round = round_value
                snapshot_valid = 1
                snapshot_ack = 1
            else:
                snapshot_ack = 0
            snapshot_prev = snapshot_req

        read_data = segment_value(snapshot_count, addr, config) if snapshot_valid else 0
        read_valid = snapshot_valid
        read_ack = int(read_en and snapshot_valid)

        record = {
            "cycle": cycle,
            **row,
            "count": count,
            "round": round_value,
            "snapshot_count": snapshot_count,
            "snapshot_round": snapshot_round,
            "snapshot_valid": snapshot_valid,
            "snapshot_ack": snapshot_ack,
            "read_data": read_data,
            "read_valid": read_valid,
            "read_ack": read_ack,
            "clear_event": clear_event,
        }
        records.append(record)
        if read_ack:
            accepts.append({
                "cycle": cycle,
                "addr": addr,
                "data": read_data,
                "snapshot_count": snapshot_count,
                "snapshot_round": snapshot_round,
            })

    return records, accepts


def run_amaranth(rows: list[dict[str, int]], config: Config,
                 vcd_path: Path | None = None):
    dut = SnapshotEventCounter(
        config.width,
        read_width=config.read_width,
        round_width=config.round_width,
    )
    simulator = Simulator(dut)
    simulator.add_clock(Period(MHz=1), domain=dut.clock_domain)
    records: list[dict[str, int]] = []
    accepts: list[dict[str, int]] = []

    async def testbench(ctx):
        for cycle, row in enumerate(rows):
            ctx.set(dut.rst, row["rst"])
            ctx.set(dut.event, row["event"])
            ctx.set(dut.clear, row["clear"])
            ctx.set(dut.snapshot_req, row["snapshot_req"])
            ctx.set(dut.read_en, row["read_en"])
            ctx.set(dut.read_addr, row["addr"])
            await ctx.tick(dut.clock_domain)

            record = {
                "cycle": cycle,
                **row,
                "count": int(ctx.get(dut.count)),
                "round": int(ctx.get(dut.round)),
                "snapshot_count": int(ctx.get(dut.snapshot_count)),
                "snapshot_round": int(ctx.get(dut.snapshot_round)),
                "snapshot_valid": int(ctx.get(dut.snapshot_valid)),
                "snapshot_ack": int(ctx.get(dut.snapshot_ack)),
                "read_data": int(ctx.get(dut.read_data)),
                "read_valid": int(ctx.get(dut.read_valid)),
                "read_ack": int(ctx.get(dut.read_ack)),
                "clear_event": int(ctx.get(dut.clear_event)),
            }
            records.append(record)
            if record["read_ack"]:
                accepts.append({
                    "cycle": cycle,
                    "addr": record["addr"],
                    "data": record["read_data"],
                    "snapshot_count": record["snapshot_count"],
                    "snapshot_round": record["snapshot_round"],
                })

    simulator.add_testbench(testbench)
    traces = [
        dut.clk, dut.rst, dut.event, dut.clear, dut.clear_event, dut.count,
        dut.round, dut.snapshot_req, dut.snapshot_prev, dut.snapshot_ack,
        dut.snapshot_valid, dut.snapshot_count, dut.snapshot_round,
        dut.read_addr, dut.read_en, dut.read_data, dut.read_valid, dut.read_ack,
    ]
    if vcd_path is not None:
        vcd_path.parent.mkdir(parents=True, exist_ok=True)
        with simulator.write_vcd(str(vcd_path), traces=traces):
            simulator.run()
    else:
        simulator.run()
    return records, accepts


def assert_records_match(actual: list[dict[str, int]],
                         expected: list[dict[str, int]]) -> None:
    if len(actual) != len(expected):
        raise AssertionError("trace length {} != golden {}".format(len(actual), len(expected)))
    for index, (actual_row, expected_row) in enumerate(zip(actual, expected)):
        for field in TRACE_FIELDS:
            if (field == "read_data" and actual_row["read_ack"] == 0 and
                    expected_row["read_ack"] == 0 and
                    actual_row[field] is None):
                continue
            if actual_row[field] != expected_row[field]:
                raise AssertionError(
                    "cycle {} field {}: RTL={!r} golden={!r} row={!r}".format(
                        index, field, actual_row[field], expected_row[field], expected_row
                    )
                )


def low_half_carries(records: list[dict[str, int]], config: Config) -> int:
    low_mask = (1 << config.read_width) - 1
    carries = 0
    for index, record in enumerate(records[1:], start=1):
        previous = records[index - 1]
        if (record["event"] and not record["rst"] and not record["clear"] and
                (previous["count"] & low_mask) == low_mask):
            carries += 1
    return carries


def validate_narrative(config: Config, scenario: Scenario,
                        records: list[dict[str, int]],
                        accepts: list[dict[str, int]]) -> dict:
    result = {
        "cycles": len(records),
        "accepted_reads": len(accepts),
        "low_half_carries": low_half_carries(records, config),
        "reads_by_addr": {},
    }

    by_addr: dict[int, set[int]] = {}
    for accept in accepts:
        by_addr.setdefault(accept["addr"], set()).add(accept["data"])
    result["reads_by_addr"] = {str(addr): sorted(values) for addr, values in by_addr.items()}

    if scenario.name.startswith("atomic_"):
        if result["low_half_carries"] < 2:
            raise AssertionError(
                "{} only observed {} low-half carries".format(
                    scenario.name, result["low_half_carries"]
                )
            )
        if len(by_addr) != config.segments:
            raise AssertionError("{} did not read every segment".format(scenario.name))
        for addr, values in by_addr.items():
            if len(values) != 1:
                raise AssertionError(
                    "{} address {} changed snapshot data: {}".format(
                        scenario.name, addr, sorted(values)
                    )
                )
        expected_count, expected_round = scenario.expected_snapshot
        for accept in accepts:
            if accept["snapshot_count"] != expected_count:
                raise AssertionError("snapshot count drifted in {}".format(scenario.name))
            if accept["snapshot_round"] != expected_round:
                raise AssertionError("snapshot round drifted in {}".format(scenario.name))

    if scenario.name == "clear_event_overlap":
        collision = next(row for row in records if row["clear"] and row["event"])
        collision_rule = (
            collision["count"], collision["round"], collision["clear_event"]
        )
        if collision_rule != (1, 1, 1):
            raise AssertionError("clear/event rule failed: {}".format(collision))
        if collision["snapshot_count"] != 1 or collision["snapshot_round"] != 1:
            raise AssertionError("collision snapshot did not identify new round")
        reconstructed = 0
        for accept in accepts:
            reconstructed |= accept["data"] << (accept["addr"] * config.read_width)
        if reconstructed != 1:
            raise AssertionError("clear overlap reads reconstruct {}".format(reconstructed))

    if scenario.name == "clear_reset_interrupt":
        clear_row = next(row for row in records if row["clear"] and row["event"] and not row["rst"])
        reset_row = next(row for row in records if row["rst"] and row["clear"] and row["event"])
        if (clear_row["count"], clear_row["round"], clear_row["snapshot_valid"]) != (1, 1, 1):
            raise AssertionError("clear before reset was not observable")
        if (reset_row["count"], reset_row["round"], reset_row["snapshot_valid"],
                reset_row["snapshot_ack"]) != (0, 0, 0, 0):
            raise AssertionError("reset did not interrupt clear snapshot: {}".format(reset_row))

    if scenario.name == "new_snapshot_after_read":
        snapshot_cycles = [row["cycle"] for row in records if row["snapshot_ack"]]
        if len(snapshot_cycles) < 2:
            raise AssertionError("expected two accepted snapshots")
        first_snapshot_cycle = snapshot_cycles[0]
        second_snapshot_cycle = snapshot_cycles[1]
        first_reads = [a for a in accepts if a["cycle"] < second_snapshot_cycle]
        second_reads = [a for a in accepts if a["cycle"] > second_snapshot_cycle]
        if not first_reads or not second_reads:
            raise AssertionError("missing reads around new snapshot")
        first_values = {a["snapshot_count"] for a in first_reads}
        second_values = {a["snapshot_count"] for a in second_reads}
        if first_values != {3} or second_values != {20}:
            raise AssertionError(
                "snapshot generations mixed: first={}, second={}".format(
                    first_values, second_values
                )
            )

    return result


VERILOG_TB_TEMPLATE = r'''`timescale 1ns/1ps

module tb_event_counter;
    localparam integer W = __WIDTH__;
    localparam integer RW = __READ_WIDTH__;
    localparam integer R = __ROUND_WIDTH__;
    localparam integer ROWS = __ROWS__;

    reg clk = 1'b0;
    reg rst = 1'b0;
    reg event_in = 1'b0;
    reg clear = 1'b0;
    reg snapshot_req = 1'b0;
    reg read_en = 1'b0;
    reg [__ADDR_WIDTH__-1:0] read_addr = {__ADDR_WIDTH__{1'b0}};

    wire clear_event;
    wire [W-1:0] count;
    wire [R-1:0] round;
    wire snapshot_ack;
    wire snapshot_valid;
    wire [W-1:0] snapshot_count;
    wire [R-1:0] snapshot_round;
    wire [RW-1:0] read_data;
    wire read_valid;
    wire read_ack;

    event_counter dut (
        .clk(clk),
        .rst(rst),
        .event_i(event_in),
        .clear(clear),
        .clear_event(clear_event),
        .count(count),
        .round(round),
        .snapshot_req(snapshot_req),
        .snapshot_ack(snapshot_ack),
        .snapshot_valid(snapshot_valid),
        .snapshot_count(snapshot_count),
        .snapshot_round(snapshot_round),
        .read_addr(read_addr),
        .read_en(read_en),
        .read_data(read_data),
        .read_valid(read_valid),
        .read_ack(read_ack)
    );

    always #5 clk = ~clk;

    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, tb_event_counter);
    end

    integer vector_fd;
    integer trace_fd;
    integer accepted_fd;
    integer cycle;
    integer scanned;
    integer f_rst;
    integer f_event;
    integer f_clear;
    integer f_snapshot_req;
    integer f_read_en;
    integer f_addr;

    initial begin
        vector_fd = $fopen("vectors.txt", "r");
        trace_fd = $fopen("trace.txt", "w");
        accepted_fd = $fopen("accepted.txt", "w");
        if (vector_fd == 0 || trace_fd == 0 || accepted_fd == 0) begin
            $display("failed to open verification files");
            $finish(2);
        end

        for (cycle = 0; cycle < ROWS; cycle = cycle + 1) begin
            scanned = $fscanf(vector_fd, "%d %d %d %d %d %d\n",
                f_rst, f_event, f_clear, f_snapshot_req, f_read_en, f_addr);
            if (scanned != 6) begin
                $display("bad vector at cycle %0d, scanned=%0d", cycle, scanned);
                $finish(3);
            end

            rst = f_rst[0];
            event_in = f_event[0];
            clear = f_clear[0];
            snapshot_req = f_snapshot_req[0];
            read_en = f_read_en[0];
            read_addr = f_addr[__ADDR_WIDTH__-1:0];

            @(posedge clk);
            #1;
            $fdisplay(trace_fd,
                "%0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d",
                cycle, rst, event_in, clear, snapshot_req, read_en, read_addr,
                count, round, snapshot_count, snapshot_round, snapshot_valid,
                snapshot_ack, read_data, read_valid, read_ack, clear_event);
            if (read_ack) begin
                $fdisplay(accepted_fd, "%0d %0d %0d", cycle, read_addr, read_data);
            end

            if (cycle != ROWS - 1) begin
                @(negedge clk);
            end
        end

        #10;
        $fclose(vector_fd);
        $fclose(trace_fd);
        $fclose(accepted_fd);
        $finish(0);
    end
endmodule
'''


def write_verilog_replay(config: Config, scenario: Scenario, workdir: Path,
                         dut_text: str) -> None:
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / "dut.v").write_text(dut_text, encoding="utf-8")
    (workdir / "vectors.txt").write_text(
        "\n".join(
            " ".join(str(row[key]) for key in KEYS)
            for row in scenario.rows
        ) + "\n",
        encoding="utf-8",
    )
    template = VERILOG_TB_TEMPLATE
    template = template.replace("__WIDTH__", str(config.width))
    template = template.replace("__READ_WIDTH__", str(config.read_width))
    template = template.replace("__ROUND_WIDTH__", str(config.round_width))
    template = template.replace("__ADDR_WIDTH__", str(config.addr_width))
    template = template.replace("__ROWS__", str(len(scenario.rows)))
    (workdir / "tb.v").write_text(template, encoding="utf-8")


def run_command(command: list[str], cwd: Path, log_path: Path,
                timeout: int = 120) -> subprocess.CompletedProcess:
    result = subprocess.run(
        command,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    log_path.write_text(
        "COMMAND: {}\nEXIT: {}\nSTDOUT:\n{}\nSTDERR:\n{}\n".format(
            subprocess.list2cmdline(command), result.returncode,
            result.stdout, result.stderr
        ),
        encoding="utf-8",
    )
    if result.returncode != 0:
        raise RuntimeError(
            "command failed ({}) in {}: {}\nSee {}".format(
                result.returncode, cwd, command, log_path
            )
        )
    return result


def parse_trace(path: Path) -> list[dict[str, int]]:
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if not parts:
            continue
        if len(parts) != len(TRACE_FIELDS):
            raise RuntimeError("malformed trace line {!r}".format(line))
        values = []
        for field, value in zip(TRACE_FIELDS, parts):
            if field == "read_data" and value.lower() in ("x", "z"):
                values.append(None)
            else:
                values.append(int(value))
        records.append(dict(zip(TRACE_FIELDS, values)))
    return records


def run_verilog_scenario(config: Config, scenario: Scenario, output_root: Path,
                         dut_text: str) -> dict:
    iverilog = shutil.which("iverilog")
    vvp = shutil.which("vvp")
    if iverilog is None or vvp is None:
        raise RuntimeError("iverilog and vvp are required for Verilog verification")

    workdir = output_root / config.name / "verilog" / scenario.name
    write_verilog_replay(config, scenario, workdir, dut_text)
    run_command(
        [iverilog, "-g2012", "-Wall", "-o", "tb.vvp", "tb.v", "dut.v"],
        workdir, workdir / "iverilog.log",
    )
    run_command([vvp, "tb.vvp"], workdir, workdir / "vvp.log")

    verilog_records = parse_trace(workdir / "trace.txt")
    accepted = []
    accepted_path = workdir / "accepted.txt"
    for line in accepted_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            cycle, addr, data = (int(value) for value in line.split())
            accepted.append({"cycle": cycle, "addr": addr, "data": data})

    return {
        "workdir": str(workdir),
        "trace_records": len(verilog_records),
        "accepted_reads": accepted,
        "vcd": str(workdir / "wave.vcd"),
        "verilog_records": verilog_records,
    }


def generate_verilog(config: Config) -> str:
    dut = SnapshotEventCounter(
        config.width,
        read_width=config.read_width,
        round_width=config.round_width,
    )
    return verilog.convert(dut, name="event_counter", ports=dut.port_list())


def cell_width(cell: dict) -> int:
    width = cell.get("parameters", {}).get("WIDTH", 1)
    if isinstance(width, str):
        return int(width, 2)
    return int(width)


def analyze_json_metrics(path: Path, top: str = "event_counter") -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    module = data["modules"][top]
    latch_cells: list[str] = []
    dff_cells = 0
    dff_bits = 0
    memory_cells: list[str] = []
    for cell_name, cell in module.get("cells", {}).items():
        cell_type = cell.get("type", "")
        lower_type = cell_type.lower()
        if "latch" in lower_type:
            latch_cells.append(cell_type)
        if "DFF" in cell_type.upper() and "LATCH" not in cell_type.upper():
            dff_cells += 1
            width = cell.get("parameters", {}).get("WIDTH", 1)
            if width in (None, ""):
                dff_bits += 1
            else:
                dff_bits += cell_width(cell)
        if "mem" in lower_type:
            memory_cells.append(cell_type)
    return {
        "cells": len(module.get("cells", {})),
        "dff_cells": dff_cells,
        "dff_bits": dff_bits,
        "latch_cells": latch_cells,
        "memory_cells": memory_cells,
    }


def run_synthesis(config: Config, dut_text: str, output_root: Path) -> dict:
    yosys = shutil.which("yosys")
    if yosys is None:
        raise RuntimeError("yosys is required for synthesis checks")

    workdir = output_root / config.name / "synthesis"
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / "dut.v").write_text(dut_text, encoding="utf-8")

    rtl_script = workdir / "rtl.ys"
    rtl_script.write_text(
        "read_verilog dut.v\nproc\nopt_clean\nstat\nwrite_json rtl.json\n",
        encoding="utf-8",
    )
    run_command([yosys, "-s", rtl_script.name], workdir, workdir / "rtl.log")

    synth_script = workdir / "synth.ys"
    synth_script.write_text(
        "\n".join([
            "read_verilog dut.v",
            "synth -top event_counter",
            "check",
            "select -assert-none t:$_DLATCH_*",
            "select -assert-none t:$dlatch",
            "stat",
            "write_json synth.json",
            "",
        ]),
        encoding="utf-8",
    )
    run_command([yosys, "-s", synth_script.name], workdir, workdir / "synth.log")

    rtl_metrics = analyze_json_metrics(workdir / "rtl.json")
    gate_metrics = analyze_json_metrics(workdir / "synth.json")
    expected_bits = 2 * config.width + 2 * config.round_width + 3
    if rtl_metrics["latch_cells"] or gate_metrics["latch_cells"]:
        raise AssertionError("synthesis inferred latches: {}".format(
            rtl_metrics["latch_cells"] + gate_metrics["latch_cells"]
        ))
    if rtl_metrics["dff_bits"] > expected_bits + 4:
        raise AssertionError(
            "unexpected register storage: measured {} bits, expected about {}".format(
                rtl_metrics["dff_bits"], expected_bits
            )
        )
    return {
        "workdir": str(workdir),
        "rtl": rtl_metrics,
        "gate": gate_metrics,
        "expected_register_bits": expected_bits,
        "snapshot_added_bits_approx": config.width + config.round_width + 3,
    }


def write_python_trace(path: Path, records: list[dict[str, int]]) -> None:
    path.write_text(
        "\n".join(" ".join(str(record[field]) for field in TRACE_FIELDS)
                  for record in records) + "\n",
        encoding="utf-8",
    )


def verify_config(config: Config, output_root: Path) -> dict:
    config_dir = output_root / config.name
    config_dir.mkdir(parents=True, exist_ok=True)
    dut_text = generate_verilog(config)
    (config_dir / "event_counter.generated.v").write_text(dut_text, encoding="utf-8")
    synthesis = run_synthesis(config, dut_text, output_root)

    scenario_reports = []
    for scenario in build_scenarios(config):
        golden_records, golden_accepts = golden_run(scenario.rows, config)
        vcd_path = config_dir / "{}.amaranth.vcd".format(scenario.name)
        records, accepts = run_amaranth(scenario.rows, config, vcd_path)
        assert_records_match(records, golden_records)

        python_accepts = [
            {"cycle": a["cycle"], "addr": a["addr"], "data": a["data"]}
            for a in accepts
        ]
        golden_reads = [
            {"cycle": a["cycle"], "addr": a["addr"], "data": a["data"]}
            for a in golden_accepts
        ]
        if python_accepts != golden_reads:
            raise AssertionError("Amaranth accepted reads differ from golden model")

        write_python_trace(config_dir / "{}.python_trace.txt".format(scenario.name), records)
        narrative = validate_narrative(config, scenario, records, accepts)

        verilog_result = run_verilog_scenario(config, scenario, output_root, dut_text)
        assert_records_match(verilog_result["verilog_records"], golden_records)
        verilog_accepts = verilog_result["accepted_reads"]
        if verilog_accepts != python_accepts:
            raise AssertionError(
                "Verilog accepted reads differ:\nRTL={}\nPython={}".format(
                    verilog_accepts, python_accepts
                )
            )

        scenario_reports.append({
            "name": scenario.name,
            "title": scenario.title,
            "rows": len(scenario.rows),
            "amaranth_vcd": str(vcd_path),
            "iverilog_vcd": verilog_result["vcd"],
            "trace_workdir": verilog_result["workdir"],
            "narrative": narrative,
            "accepted_reads": python_accepts,
        })
        print("PASS {} / {}: {} cycles, {} accepted reads, {} low carries".format(
            config.name, scenario.name, len(scenario.rows),
            narrative["accepted_reads"], narrative["low_half_carries"]
        ))

    return {
        "config": asdict(config),
        "synthesis": synthesis,
        "scenarios": scenario_reports,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=REPOSITORY_ROOT / "build" / "event_counter",
        help="directory for waveforms, traces and synthesis logs",
    )
    args = parser.parse_args(argv)
    configure_tool_path()
    args.output.mkdir(parents=True, exist_ok=True)

    report = {"toolchain": {"iverilog": shutil.which("iverilog"),
                            "vvp": shutil.which("vvp"),
                            "yosys": shutil.which("yosys")},
             "configs": []}
    for config in CONFIGS:
        report["configs"].append(verify_config(config, args.output))

    summary_path = args.output / "summary.json"
    summary_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                            encoding="utf-8")

    lines = ["Event counter snapshot verification", "=" * 40]
    for config_report in report["configs"]:
        config = config_report["config"]
        synth = config_report["synthesis"]
        lines.append("")
        lines.append("{}: width={}, read_width={}, segments={}".format(
            config["name"], config["width"], config["read_width"],
            (config["width"] + config["read_width"] - 1) // config["read_width"]
        ))
        lines.append("  Yosys FF bits: {} (expected ~{}); latches: {}".format(
            synth["rtl"]["dff_bits"], synth["expected_register_bits"],
            synth["rtl"]["latch_cells"] or synth["gate"]["latch_cells"] or "none"
        ))
        for scenario in config_report["scenarios"]:
            narrative = scenario["narrative"]
            lines.append("  - {}: {} cycles, {} accepted reads, {} carries".format(
                scenario["name"], scenario["rows"], narrative["accepted_reads"],
                narrative["low_half_carries"]
            ))
    report_text = "\n".join(lines) + "\n"
    (args.output / "VERIFICATION_REPORT.txt").write_text(report_text, encoding="utf-8")
    print(report_text)
    print("Evidence written to {}".format(args.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
