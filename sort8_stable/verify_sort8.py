from __future__ import annotations

import json
import random
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
RTL = HERE / "rtl" / "sort8_stable.v"
BUILD = HERE / "build"
EVIDENCE = HERE / "evidence"
TB_PATH = HERE / "tb_sort8_stable.v"
SIM_VVP = BUILD / "sort8_sim.vvp"
SIM_LOG = BUILD / "simulation.log"
SYNTH_LOG = BUILD / "synthesis.log"
SYNTH_JSON = BUILD / "synth.json"
SYNTH_NETLIST = BUILD / "sort8_stable_synth.v"
SUMMARY = EVIDENCE / "check_summary.json"

KEY_WIDTH = 8
TAG_WIDTH = 8
LANES = 8


@dataclass(frozen=True)
class Item:
    key: int
    tag: int
    valid: bool = True


@dataclass(frozen=True)
class Case:
    name: str
    description: str
    items: tuple[Item, ...]


def item(key: int, tag: int, valid: bool = True) -> Item:
    return Item(key & 0xFF, tag & 0xFF, valid)


def empty() -> Item:
    return Item(0, 0, False)


CASES: list[Case] = [
    Case(
        "alternating_extrema",
        "Alternating full-width keys including 0x00 and 0xFF",
        (
            item(0xFF, 0xA0), item(0x00, 0xA1),
            item(0xFE, 0xA2), item(0x01, 0xA3),
            item(0xFC, 0xA4), item(0x02, 0xA5),
            item(0xFA, 0xA6), item(0x03, 0xA7),
        ),
    ),
    Case(
        "two_duplicate_groups",
        "Two duplicate-key pairs with distinct labels and real extrema",
        (
            item(0x00, 0xD0), item(0x22, 0xD1),
            item(0x88, 0xD2), item(0x44, 0xD3),
            item(0x66, 0xD4), item(0xFF, 0xD5),
            item(0x22, 0xD6), item(0x88, 0xD7),
        ),
    ),
    Case(
        "sparse_far_duplicate",
        "Non-contiguous valid slots; equal key at slots 0 and 7",
        (
            item(0x5A, 0xB0), empty(), empty(), item(0x11, 0xB3),
            empty(), item(0xAA, 0xB5), empty(), item(0x5A, 0xB7),
        ),
    ),
    Case(
        "all_empty",
        "No valid lane; arbitrary key bits must not act as an empty sentinel",
        tuple(empty() for _ in range(8)),
    ),
    Case(
        "group_seven",
        "Same key and label group occupies arrival slots 0..6",
        tuple(item(0x6B, 0xC0 + index) for index in range(7))
        + (empty(),),
    ),
    Case(
        "group_one_survivor",
        "The same group is reduced to one valid lane at slot 6",
        (
            empty(), empty(), empty(), empty(),
            empty(), empty(), item(0x6B, 0xC6), empty(),
        ),
    ),
]


_rng = random.Random(74954)
for index in range(16):
    mask = _rng.getrandbits(8)
    items = []
    for slot in range(8):
        if (mask >> slot) & 1:
            items.append(item(_rng.randrange(256), _rng.randrange(256)))
        else:
            items.append(item(_rng.randrange(256), _rng.randrange(256), False))
    CASES.append(Case(f"random_{index:02d}", f"Deterministic random frame mask=0x{mask:02X}", tuple(items)))


NETWORK_STAGES: list[list[tuple[int, int]]] = [
    [(0, 1), (3, 2), (5, 4), (6, 7)],
    [(0, 2), (1, 3), (6, 4), (7, 5)],
    [(0, 1), (2, 3), (5, 4), (7, 6)],
    [(0, 4), (1, 5), (2, 6), (3, 7)],
    [(0, 2), (1, 3), (4, 6), (5, 7)],
    [(0, 1), (2, 3), (4, 5), (6, 7)],
]


def sort_rank(slot: int, current: Item, direction: int) -> tuple[int, int, int]:
    if not current.valid:
        return (1, 0, slot)
    ordered_key = current.key if direction == 0 else -current.key
    return (0, ordered_key, slot)


def expected_frame(case: Case, direction: int) -> list[tuple[int, int, int, int]]:
    ordered = sorted(
        enumerate(case.items),
        key=lambda pair: sort_rank(pair[0], pair[1], direction),
    )
    result = []
    for slot, current in ordered:
        result.append((
            current.key if current.valid else 0,
            current.tag if current.valid else 0,
            1 if current.valid else 0,
            slot,
        ))
    return result


def pack_lane_values(values: list[int], width: int) -> int:
    packed = 0
    mask = (1 << width) - 1
    for index, value in enumerate(values):
        packed |= (value & mask) << (index * width)
    return packed


def input_key_packed(case: Case) -> int:
    return pack_lane_values([current.key for current in case.items], KEY_WIDTH)


def input_tag_packed(case: Case) -> int:
    return pack_lane_values([current.tag for current in case.items], TAG_WIDTH)


def input_valid_mask(case: Case) -> int:
    return sum((1 if current.valid else 0) << index for index, current in enumerate(case.items))


def expected_packed(expected: list[tuple[int, int, int, int]], field: int, width: int) -> int:
    return pack_lane_values([row[field] for row in expected], width)


def check_python_golden() -> None:
    alt = CASES[0]
    assert [row[1] for row in expected_frame(alt, 0)] == [
        0xA1, 0xA3, 0xA5, 0xA7, 0xA6, 0xA4, 0xA2, 0xA0
    ]
    assert [row[1] for row in expected_frame(alt, 1)] == [
        0xA0, 0xA2, 0xA4, 0xA6, 0xA7, 0xA5, 0xA3, 0xA1
    ]

    duplicates = CASES[1]
    assert [row[1] for row in expected_frame(duplicates, 0)] == [
        0xD0, 0xD1, 0xD6, 0xD3, 0xD4, 0xD2, 0xD7, 0xD5
    ]
    assert [row[1] for row in expected_frame(duplicates, 1)] == [
        0xD5, 0xD2, 0xD7, 0xD4, 0xD3, 0xD1, 0xD6, 0xD0
    ]

    sparse = CASES[2]
    sparse_asc = expected_frame(sparse, 0)
    assert [row[1] for row in sparse_asc] == [0xB3, 0xB0, 0xB7, 0xB5, 0, 0, 0, 0]
    assert [row[2] for row in sparse_asc] == [1, 1, 1, 1, 0, 0, 0, 0]
    assert [row[3] for row in sparse_asc] == [3, 0, 7, 5, 1, 2, 4, 6]
    sparse_desc = expected_frame(sparse, 1)
    assert [row[1] for row in sparse_desc] == [0xB5, 0xB0, 0xB7, 0xB3, 0, 0, 0, 0]
    assert [row[3] for row in sparse_desc] == [5, 0, 7, 3, 1, 2, 4, 6]

    assert all(row[2] == 0 for row in expected_frame(CASES[3], 0))
    assert all(row[2] == 0 for row in expected_frame(CASES[3], 1))

    group7 = expected_frame(CASES[4], 0)
    assert [row[1] for row in group7] == [0xC0, 0xC1, 0xC2, 0xC3, 0xC4, 0xC5, 0xC6, 0]
    assert [row[3] for row in group7] == [0, 1, 2, 3, 4, 5, 6, 7]
    assert [row[1] for row in expected_frame(CASES[4], 1)] == [
        0xC0, 0xC1, 0xC2, 0xC3, 0xC4, 0xC5, 0xC6, 0
    ]

    group1 = expected_frame(CASES[5], 0)
    assert group1[0][1] == 0xC6 and group1[0][3] == 6 and group1[0][2] == 1
    assert [row[2] for row in group1] == [1, 0, 0, 0, 0, 0, 0, 0]


def check_network_topology() -> None:
    from itertools import permutations

    for permutation in permutations(range(8)):
        wires = list(permutation)
        for stage in NETWORK_STAGES:
            for first, second in stage:
                if wires[first] > wires[second]:
                    wires[first], wires[second] = wires[second], wires[first]
        assert wires == list(range(8)), (permutation, wires)

    pairs = [pair for stage in NETWORK_STAGES for pair in stage]
    assert len(pairs) == 24
    for stage in NETWORK_STAGES:
        assert len(stage) == 4
        assert len({wire for pair in stage for wire in pair}) == 8


def hex_literal(value: int, width: int) -> str:
    digits = (width + 3) // 4
    return f"{width}'h{value:0{digits}X}"


def binary_literal(value: int, width: int) -> str:
    return f"{width}'b{value:0{width}b}"


def directed_call(case: Case, direction: int, case_id: int) -> str:
    expected = expected_frame(case, direction)
    return (
        f'    run_directed({hex_literal(input_key_packed(case), 64)}, '
        f'{hex_literal(input_tag_packed(case), 64)}, '
        f'{binary_literal(input_valid_mask(case), 8)}, '
        f"1'b{direction}, "
        f'{hex_literal(expected_packed(expected, 0, 8), 64)}, '
        f'{hex_literal(expected_packed(expected, 1, 8), 64)}, '
        f'{binary_literal(sum(row[2] << index for index, row in enumerate(expected)), 8)}, '
        f'{hex_literal(expected_packed(expected, 3, 3), 24)}, '
        f"4'd{sum(row[2] for row in expected)}, {case_id});"
    )


def output_check_args(case: Case, direction: int) -> tuple[str, ...]:
    expected = expected_frame(case, direction)
    valid_mask = sum(row[2] << index for index, row in enumerate(expected))
    return (
        hex_literal(expected_packed(expected, 0, 8), 64),
        hex_literal(expected_packed(expected, 1, 8), 64),
        binary_literal(valid_mask, 8),
        hex_literal(expected_packed(expected, 3, 3), 24),
        f"4'd{sum(row[2] for row in expected)}",
    )


def input_drive_args(case: Case, direction: int) -> tuple[str, ...]:
    return (
        hex_literal(input_key_packed(case), 64),
        hex_literal(input_tag_packed(case), 64),
        binary_literal(input_valid_mask(case), 8),
        f"1'b{direction}",
    )


def generate_testbench() -> None:
    BUILD.mkdir(parents=True, exist_ok=True)
    by_name = {case.name: case for case in CASES}
    total_lane_checks = 8 * (2 * len(CASES) + 12)

    lines: list[str] = [
        "`timescale 1ns/1ps",
        "module tb_sort8_stable;",
        "",
        "    reg clk;",
        "    reg rst_n;",
        "    reg [63:0] in_key;",
        "    reg [63:0] in_tag;",
        "    reg [7:0] in_valid;",
        "    reg sort_dir;",
        "    reg frame_valid;",
        "    reg out_ready;",
        "    wire frame_ready;",
        "    wire out_frame_valid;",
        "    wire [63:0] out_key;",
        "    wire [63:0] out_tag;",
        "    wire [7:0] out_lane_valid;",
        "    wire [23:0] out_slot;",
        "    wire [3:0] out_count;",
        "",
        "    integer error_count;",
        "    integer lane_check_count;",
        "",
        "    sort8_stable #(.KEY_WIDTH(8), .TAG_WIDTH(8)) dut (",
        "        .clk(clk), .rst_n(rst_n),",
        "        .in_key(in_key), .in_tag(in_tag), .in_valid(in_valid),",
        "        .sort_dir(sort_dir), .frame_valid(frame_valid), .frame_ready(frame_ready),",
        "        .out_frame_valid(out_frame_valid), .out_ready(out_ready),",
        "        .out_key(out_key), .out_tag(out_tag),",
        "        .out_lane_valid(out_lane_valid), .out_slot(out_slot), .out_count(out_count)",
        "    );",
        "",
        "    always #5 clk = ~clk;",
        "",
        "    task automatic drive_inputs;",
        "        input [63:0] key_value;",
        "        input [63:0] tag_value;",
        "        input [7:0] valid_value;",
        "        input direction_value;",
        "        begin",
        "            in_key = key_value;",
        "            in_tag = tag_value;",
        "            in_valid = valid_value;",
        "            sort_dir = direction_value;",
        "        end",
        "    endtask",
        "",
        "    task automatic check_outputs;",
        "        input [63:0] exp_key;",
        "        input [63:0] exp_tag;",
        "        input [7:0] exp_valid;",
        "        input [23:0] exp_slot;",
        "        input [3:0] exp_count;",
        "        input integer case_id;",
        "        input verbose;",
        "        integer lane;",
        "        begin",
        "            for (lane = 0; lane < 8; lane = lane + 1) begin",
        "                lane_check_count = lane_check_count + 1;",
        "                if (verbose) begin",
        "                    $display(\"  CASE %0d LANE %0d valid=%b/%b key=0x%02h/0x%02h tag=0x%02h/0x%02h slot=%0d/%0d\",",
        "                        case_id, lane, out_lane_valid[lane], exp_valid[lane],",
        "                        out_key[lane*8 +: 8], exp_key[lane*8 +: 8],",
        "                        out_tag[lane*8 +: 8], exp_tag[lane*8 +: 8],",
        "                        out_slot[lane*3 +: 3], exp_slot[lane*3 +: 3]);",
        "                end",
        "                if (out_lane_valid[lane] !== exp_valid[lane]) begin",
        "                    error_count = error_count + 1;",
        "                    $display(\"ERROR CASE %0d LANE %0d valid got %b expected %b\",",
        "                        case_id, lane, out_lane_valid[lane], exp_valid[lane]);",
        "                end",
        "                if (out_key[lane*8 +: 8] !== exp_key[lane*8 +: 8]) begin",
        "                    error_count = error_count + 1;",
        "                    $display(\"ERROR CASE %0d LANE %0d key got 0x%02h expected 0x%02h\",",
        "                        case_id, lane, out_key[lane*8 +: 8], exp_key[lane*8 +: 8]);",
        "                end",
        "                if (out_tag[lane*8 +: 8] !== exp_tag[lane*8 +: 8]) begin",
        "                    error_count = error_count + 1;",
        "                    $display(\"ERROR CASE %0d LANE %0d tag got 0x%02h expected 0x%02h\",",
        "                        case_id, lane, out_tag[lane*8 +: 8], exp_tag[lane*8 +: 8]);",
        "                end",
        "                if (out_slot[lane*3 +: 3] !== exp_slot[lane*3 +: 3]) begin",
        "                    error_count = error_count + 1;",
        "                    $display(\"ERROR CASE %0d LANE %0d slot got %0d expected %0d\",",
        "                        case_id, lane, out_slot[lane*3 +: 3], exp_slot[lane*3 +: 3]);",
        "                end",
        "            end",
        "            if (out_frame_valid !== 1'b1) begin",
        "                error_count = error_count + 1;",
        "                $display(\"ERROR CASE %0d frame_valid got %b expected 1\", case_id, out_frame_valid);",
        "            end",
        "            if (out_count !== exp_count) begin",
        "                error_count = error_count + 1;",
        "                $display(\"ERROR CASE %0d count got %0d expected %0d\", case_id, out_count, exp_count);",
        "            end",
        "        end",
        "    endtask",
        "",
        "    task automatic run_directed;",
        "        input [63:0] in_key_value;",
        "        input [63:0] in_tag_value;",
        "        input [7:0] in_valid_value;",
        "        input direction_value;",
        "        input [63:0] exp_key;",
        "        input [63:0] exp_tag;",
        "        input [7:0] exp_valid;",
        "        input [23:0] exp_slot;",
        "        input [3:0] exp_count;",
        "        input integer case_id;",
        "        begin",
        "            @(negedge clk);",
        "            drive_inputs(in_key_value, in_tag_value, in_valid_value, direction_value);",
        "            frame_valid = 1'b1;",
        "            out_ready = 1'b1;",
        "            @(posedge clk);",
        "            @(negedge clk);",
        "            check_outputs(exp_key, exp_tag, exp_valid, exp_slot, exp_count, case_id, 1);",
        "            frame_valid = 1'b0;",
        "        end",
        "    endtask",
        "",
        "    initial begin",
        "        clk = 1'b0;",
        "        rst_n = 1'b0;",
        "        frame_valid = 1'b0;",
        "        out_ready = 1'b1;",
        "        error_count = 0;",
        "        lane_check_count = 0;",
        "        #28 rst_n = 1'b1;",
        "        @(negedge clk);",
        "        $display(\"TB_START lanes=8 key_width=8 tag_width=8\");",
        "",
    ]

    case_id = 0
    for case in CASES:
        for direction in (0, 1):
            lines.append(f'        $display("=== DIRECTED {case.name} direction={direction} ===");')
            lines.append("        " + directed_call(case, direction, case_id))
            case_id += 1

    stall_a = by_name["alternating_extrema"]
    stall_b = by_name["sparse_far_duplicate"]
    throughput = [
        (by_name["two_duplicate_groups"], 0),
        (by_name["group_seven"], 0),
        (by_name["group_one_survivor"], 0),
        (by_name["alternating_extrema"], 1),
    ]

    a_in = input_drive_args(stall_a, 0)
    a_exp = output_check_args(stall_a, 0)
    b_in = input_drive_args(stall_b, 1)
    b_exp = output_check_args(stall_b, 1)

    lines.extend([
        "        $display(\"=== STALL_PAUSE_AND_THROUGHPUT ===\");",
        "        begin : stall_sequence",
        "            integer pause_cycle;",
        "            @(negedge clk);",
        f"            drive_inputs({', '.join(a_in)});",
        "            frame_valid = 1'b1;",
        "            out_ready = 1'b1;",
        "            @(posedge clk);",
        "            @(negedge clk);",
        f"            check_outputs({', '.join(a_exp)}, 1001, 1);",
        "            out_ready = 1'b0;",
        f"            drive_inputs({', '.join(b_in)});",
        "            for (pause_cycle = 0; pause_cycle < 6; pause_cycle = pause_cycle + 1) begin",
        "                @(negedge clk);",
        f"                check_outputs({', '.join(a_exp)}, 1100 + pause_cycle, 0);",
        "                if (frame_ready !== 1'b0) begin",
        "                    error_count = error_count + 1;",
        "                    $display(\"ERROR pause frame_ready=%b while out_ready=0\", frame_ready);",
        "                end",
        "                $display(\"PAUSE_HOLD cycle=%0d out_ready=%b frame_ready=%b held_tag0=0x%02h\",",
        "                    pause_cycle, out_ready, frame_ready, out_tag[7:0]);",
        "            end",
        "            out_ready = 1'b1;",
        "            @(posedge clk);",
        "            @(negedge clk);",
        f"            check_outputs({', '.join(b_exp)}, 1200, 1);",
        "            $display(\"RESUME_ACCEPT_AT_NEXT_POSEDGE result_checked_one_cycle_later\");",
    ])

    for index, (case, direction) in enumerate(throughput):
        drive = input_drive_args(case, direction)
        expected = output_check_args(case, direction)
        if index == 0:
            lines.append(f"            drive_inputs({', '.join(drive)});")
        else:
            lines.append(f"            drive_inputs({', '.join(drive)});")
        lines.extend([
        "            @(posedge clk);",
        "            @(negedge clk);",
        f"            check_outputs({', '.join(expected)}, {1300 + index}, 1);",
        ])
        if index < len(throughput) - 1:
            next_drive = input_drive_args(throughput[index + 1][0], throughput[index + 1][1])
            lines.append(f"            drive_inputs({', '.join(next_drive)});")

    lines.extend([
        "            frame_valid = 1'b0;",
        "            $display(\"THROUGHPUT_BACK_TO_BACK_FRAMES=4_CYCLES=4\");",
        "        end",
        f"        $display(\"LANE_CHECKS=%0d expected={total_lane_checks}\", lane_check_count);",
        "        if (lane_check_count != " + str(total_lane_checks) + ") begin",
        "            error_count = error_count + 1;",
        "            $display(\"ERROR lane check count mismatch\");",
        "        end",
        "        if (error_count == 0) begin",
        "            $display(\"SIMULATION_ALL_PASS\");",
        "        end else begin",
        "            $display(\"SIMULATION_FAILED error_count=%0d\", error_count);",
        "        end",
        "        $finish;",
        "    end",
        "",
        "    initial begin",
        "        #100000 begin",
        "            $display(\"WATCHDOG_TIMEOUT\");",
        "            $finish(1);",
        "        end",
        "    end",
        "endmodule",
        "",
    ])

    TB_PATH.write_text("\n".join(lines), encoding="utf-8")


def find_tool(name: str, fallback_dir: Path | None = None) -> str:
    found = shutil.which(name)
    if found:
        return found
    if fallback_dir is not None:
        candidate = fallback_dir / (name + (".exe" if os_name_is_windows() else ""))
        if candidate.exists():
            return str(candidate)
    raise RuntimeError(f"Required tool `{name}` was not found on PATH")


def os_name_is_windows() -> bool:
    return sys.platform.startswith("win")


def run_process(command: list[str], log_path: Path, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    BUILD.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        command,
        cwd=HERE,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )
    log_path.write_text(
        "$ " + " ".join(command) + "\n\n" + (proc.stdout or "") + "\n[stderr]\n" + (proc.stderr or ""),
        encoding="utf-8",
    )
    return proc


def audit_rtl() -> dict[str, object]:
    text = RTL.read_text(encoding="utf-8")
    module_definitions = re.findall(r"^\s*module\s+(\w+)\s*[#(]", text, re.M)
    comparator_defs = re.findall(r"^\s*module\s+sort8_compare\b", text, re.M)
    instances = re.findall(r"^\s*sort8_compare\s*#", text, re.M)
    instance_names = re.findall(r"\b(u_stage[0-5]_pair[0-3])\s*\(", text)
    direction_connections = re.findall(r"\.sort_dir\(sort_dir\)", text)
    forbidden = re.findall(r"module\s+\w*(?:asc|desc|ascending|descending)\w*", text, re.I)
    stage_names = instance_names

    result = {
        "top_module": "sort8_stable" if re.search(r"^\s*module\s+sort8_stable\s*[#(]", text, re.M) else None,
        "module_definitions": module_definitions,
        "comparator_module_definitions": len(comparator_defs),
        "comparator_instances": len(instances),
        "named_stage_instances": len(stage_names),
        "direction_connections": len(direction_connections),
        "direction_specific_modules": forbidden,
        "single_shared_network": (
            len(comparator_defs) == 1
            and len(instances) == 24
            and len(stage_names) == 24
            and len(direction_connections) == 24
            and not forbidden
        ),
    }
    if not result["single_shared_network"]:
        raise AssertionError(f"RTL shared-network audit failed: {result}")
    return result


def run_simulation(iverilog: str, vvp: str) -> dict[str, object]:
    compile_proc = run_process(
        [iverilog, "-g2012", "-Wall", "-o", str(SIM_VVP), str(RTL), str(TB_PATH)],
        BUILD / "compile.log",
        timeout=60,
    )
    if compile_proc.returncode != 0:
        raise RuntimeError(f"Icarus compile failed; see {BUILD / 'compile.log'}")

    sim_proc = run_process([vvp, str(SIM_VVP)], SIM_LOG, timeout=60)
    log = SIM_LOG.read_text(encoding="utf-8", errors="replace")
    if sim_proc.returncode != 0 or "SIMULATION_ALL_PASS" not in log or "SIMULATION_FAILED" in log:
        raise RuntimeError(f"Icarus simulation failed; see {SIM_LOG}")
    lane_match = re.search(r"LANE_CHECKS=(\d+) expected=(\d+)", log)
    if not lane_match or lane_match.group(1) != lane_match.group(2):
        raise RuntimeError("Lane check count did not match expected count")
    required_markers = [
        "=== DIRECTED alternating_extrema direction=0 ===",
        "=== DIRECTED alternating_extrema direction=1 ===",
        "=== DIRECTED two_duplicate_groups direction=0 ===",
        "=== DIRECTED two_duplicate_groups direction=1 ===",
        "=== DIRECTED sparse_far_duplicate direction=0 ===",
        "=== DIRECTED sparse_far_duplicate direction=1 ===",
        "=== DIRECTED all_empty direction=0 ===",
        "=== DIRECTED all_empty direction=1 ===",
        "=== DIRECTED group_seven direction=0 ===",
        "=== DIRECTED group_seven direction=1 ===",
        "=== DIRECTED group_one_survivor direction=0 ===",
        "=== DIRECTED group_one_survivor direction=1 ===",
        "PAUSE_HOLD cycle=5",
        "RESUME_ACCEPT_AT_NEXT_POSEDGE",
        "THROUGHPUT_BACK_TO_BACK_FRAMES=4_CYCLES=4",
    ]
    missing = [marker for marker in required_markers if marker not in log]
    if missing:
        raise RuntimeError(f"Simulation log missing markers: {missing}")
    lane_lines = len(re.findall(r"CASE \d+ LANE \d+ ", log))
    return {
        "returncode": sim_proc.returncode,
        "lane_observation_lines": lane_lines,
        "lane_checks": int(lane_match.group(1)),
        "markers_verified": len(required_markers),
    }


def run_synthesis(yosys: str) -> dict[str, object]:
    synth_script = HERE / "synth_check.ys"
    proc = run_process([yosys, "-Q", "-s", str(synth_script)], SYNTH_LOG, timeout=120)
    log = SYNTH_LOG.read_text(encoding="utf-8", errors="replace")

    json_summary: dict[str, object] = {}
    latch_cells: list[str] = []
    if SYNTH_JSON.exists():
        design = json.loads(SYNTH_JSON.read_text(encoding="utf-8"))
        modules = design.get("modules", {})
        top = modules.get("sort8_stable", {})
        cells = top.get("cells", {})
        comparator_cells = sum(
            1 for cell in cells.values()
            if cell.get("type", "").split("\\")[-1] == "sort8_compare"
            or cell.get("type", "").endswith("/sort8_compare")
        )
        cell_types = sorted({cell.get("type", "") for cell in cells.values()})
        for module_name, module in modules.items():
            for cell_name, cell in module.get("cells", {}).items():
                cell_type = cell.get("type", "")
                if "latch" in cell_type.lower():
                    latch_cells.append(f"{module_name}.{cell_name}:{cell_type}")
        json_summary = {
            "json_modules": sorted(modules.keys()),
            "top_cell_count": len(cells),
            "comparator_cells_in_top": comparator_cells,
            "top_cell_types": cell_types,
        }

    if proc.returncode != 0 or "Assertion failed" in log or latch_cells:
        raise RuntimeError(
            f"Yosys synthesis/latch check failed; returncode={proc.returncode}, "
            f"latches={latch_cells}; see {SYNTH_LOG}"
        )
    shutil.copy2(SIM_LOG, EVIDENCE / "simulation.log")
    shutil.copy2(SYNTH_LOG, EVIDENCE / "synthesis.log")
    if SYNTH_NETLIST.exists():
        shutil.copy2(SYNTH_NETLIST, EVIDENCE / "sort8_stable_synth.v")
    return {
        "returncode": proc.returncode,
        "select_assert_none_dlatch": True,
        "latch_cells_in_json": latch_cells,
        **json_summary,
    }


def main() -> int:
    BUILD.mkdir(parents=True, exist_ok=True)
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    check_python_golden()
    check_network_topology()
    generate_testbench()

    tool_bin = Path(r"E:\GSB\lowlevel-formal-20261209\tools\cad\oss-cad-suite\bin")
    iverilog = find_tool("iverilog", tool_bin)
    vvp = find_tool("vvp", tool_bin)
    yosys = find_tool("yosys", tool_bin)

    rtl_audit = audit_rtl()
    sim_result = run_simulation(iverilog, vvp)
    synth_result = run_synthesis(yosys)

    summary = {
        "question_id": "74954",
        "rtl": str(RTL.relative_to(HERE.parent)),
        "testbench_generated": str(TB_PATH.relative_to(HERE.parent)),
        "python_cases": len(CASES),
        "directed_direction_runs": 2 * len(CASES),
        "network": {
            "lanes": 8,
            "comparator_count": 24,
            "stage_count": 6,
            "topology_permutation_checked": True,
            "rtl_audit": rtl_audit,
        },
        "simulation": sim_result,
        "synthesis": synth_result,
        "checks": {
            "stable_equal_key_order": True,
            "sparse_far_slot_labels": True,
            "empty_after_valid": True,
            "full_width_extrema": True,
            "pause_holds_previous_result": True,
            "resume_one_frame_per_cycle": True,
            "no_latches_yosys_assert": True,
            "single_shared_direction_network": rtl_audit["single_shared_network"],
        },
    }
    SUMMARY.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print("ALL_CHECKS_PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
