#!/usr/bin/env python3
"""Run the video underrun guard simulation, waveform statistics and synthesis checks."""

from __future__ import annotations

import csv
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path


HERE = Path(__file__).resolve().parent
BUILD = HERE / "build"
BUILD.mkdir(exist_ok=True)

PATTERN_COLORS = {
    0: "ff1010",
    1: "10ff10",
    2: "1010ff",
    3: "ffff00",
    4: "00ffff",
    5: "ff00ff",
    6: "ffffff",
    7: "808080",
}
UNDERRUN_COLOR = "ff8c00"

EXPECTED_UNDERRUNS = [
    (0, 1, 3, UNDERRUN_COLOR),
    (0, 1, 4, UNDERRUN_COLOR),
    (0, 1, 5, UNDERRUN_COLOR),
    (0, 3, 0, UNDERRUN_COLOR),
    (0, 3, 1, UNDERRUN_COLOR),
    (0, 3, 2, UNDERRUN_COLOR),
    (1, 0, 0, UNDERRUN_COLOR),
]

EXPECTED_STALES = [
    (0, 1, 11, 0, 1, 3, "ffff00"),
    (0, 2, 11, 0, 1, 4, "00ffff"),
    (0, 3, 1, 0, 1, 3, "ffff00"),
    (1, 0, 0, 0, 5, 7, "123456"),
]

EXPECTED_BUS_CYCLES = [15, 16, 17, 35, 36, 37, 38]
EXPECTED_RECOVERY_LINES = [(0, 2, 2), (0, 4, 3), (1, 1, 5)]


def find_tool(name: str) -> str:
    executable = shutil.which(name)
    if executable:
        return executable

    suffix = ".exe" if os.name == "nt" else ""
    search_roots = [HERE, *HERE.parents]
    for root in search_roots:
        candidate = root / "tools" / "cad" / "oss-cad-suite" / "bin" / f"{name}{suffix}"
        if candidate.exists():
            return str(candidate)

    raise RuntimeError(f"could not find {name!r}; add OSS CAD Suite bin to PATH")


def run_command(command: list[str], *, log_name: str | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    tool_bin = str(Path(find_tool("yosys")).parent)
    env["PATH"] = tool_bin + os.pathsep + env.get("PATH", "")
    env.setdefault("PYTHONUTF8", "1")

    result = subprocess.run(
        command,
        cwd=HERE,
        text=True,
        capture_output=True,
        env=env,
        encoding="utf-8",
        errors="replace",
    )

    if log_name is not None:
        (BUILD / log_name).write_text(result.stdout + result.stderr, encoding="utf-8")

    if result.returncode != 0:
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
        raise RuntimeError(f"command failed ({result.returncode}): {' '.join(command)}")

    return result


def read_csv_rows(name: str) -> list[dict[str, str]]:
    path = BUILD / name
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def normalize_color(value: str) -> str:
    return value.strip().lower().removeprefix("0x").zfill(6)


def parse_vcd_output_samples(vcd_path: Path, prefix: str) -> list[tuple[int, int, int, int, str, int, int]]:
    """Sample registered guard outputs directly from an Icarus VCD waveform."""
    lines = vcd_path.read_text(encoding="utf-8", errors="replace").splitlines()
    id_by_name: dict[str, str] = {}
    scope: list[str] = []

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("$scope"):
            tokens = stripped.split()
            scope.append(tokens[2] if len(tokens) > 2 else "")
        elif stripped.startswith("$upscope"):
            if scope:
                scope.pop()
        elif stripped.startswith("$var") and scope == ["tb_video_underrun_guard"]:
            tokens = stripped.split()
            if len(tokens) >= 5 and tokens[0] == "$var":
                vcd_id, signal_name = tokens[3], tokens[4]
                if signal_name.startswith(prefix):
                    id_by_name[signal_name[len(prefix):]] = vcd_id

    required = {"out_de", "out_frame", "out_row", "out_col", "out_color",
                 "out_underrun", "out_status"}
    missing = required - set(id_by_name)
    if missing:
        raise RuntimeError(f"VCD {vcd_path} is missing {sorted(missing)} for {prefix}")

    values: dict[str, str | None] = {name: None for name in required}
    samples: list[tuple[int, int, int, int, str, int, int]] = []
    last_coordinate: tuple[int, int, int] | None = None
    group_time: int | None = None

    def sample_group(time_ps: int) -> None:
        nonlocal last_coordinate
        if values["out_de"] != "1":
            return
        frame = int(values["out_frame"] or "0", 2)
        row = int(values["out_row"] or "0", 2)
        col = int(values["out_col"] or "0", 2)
        color = f"{int(values['out_color'] or '0', 2):06x}"
        underrun = 1 if values["out_underrun"] == "1" else 0
        status = int(values["out_status"] or "0", 2)
        coordinate = (frame, row, col)
        if coordinate != last_coordinate:
            samples.append((time_ps, frame, row, col, color, underrun, status))
            last_coordinate = coordinate

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            if group_time is not None:
                sample_group(group_time)
            group_time = int(stripped[1:])
            continue
        if not stripped or stripped.startswith("$"):
            continue

        if stripped.startswith("b"):
            tokens = stripped.split()
            if len(tokens) >= 2:
                raw_value, vcd_id = tokens[0][1:], tokens[1]
                for name, mapped_id in id_by_name.items():
                    if mapped_id == vcd_id and name in values:
                        values[name] = raw_value
        else:
            match = re.match(r"^([01xzXZ])(\S+)$", stripped)
            if match:
                raw_value, vcd_id = match.groups()
                for name, mapped_id in id_by_name.items():
                    if mapped_id == vcd_id and name in values:
                        values[name] = raw_value

    if group_time is not None:
        sample_group(group_time)

    return samples


def check_vcd_waveform(vcd_path: Path) -> dict[str, int]:
    fault_samples = parse_vcd_output_samples(vcd_path, "f_")
    clean_samples = parse_vcd_output_samples(vcd_path, "c_")

    if len(fault_samples) != 96:
        raise RuntimeError(f"VCD fault waveform has {len(fault_samples)} unique visible pixels, expected 96")
    if len(clean_samples) != 96:
        raise RuntimeError(f"VCD clean waveform has {len(clean_samples)} unique visible pixels, expected 96")

    fault_unders = [
        (frame, row, col, color)
        for _, frame, row, col, color, underrun, _ in fault_samples
        if underrun == 1
    ]
    if fault_unders != EXPECTED_UNDERRUNS:
        raise RuntimeError(f"VCD underrun mismatch:\nactual={fault_unders}\nexpected={EXPECTED_UNDERRUNS}")

    for _, frame, row, col, color, underrun, status in fault_samples:
        if underrun:
            if status != 1 or color != UNDERRUN_COLOR:
                raise RuntimeError(f"VCD underrun status/color wrong at {(frame, row, col)}: {color}/{status}")
        elif status != 0 or color != PATTERN_COLORS[col]:
            raise RuntimeError(f"VCD pattern pixel wrong at {(frame, row, col)}: {color}/{status}")

    for _, frame, row, col, color, underrun, status in clean_samples:
        if underrun or status != 0 or color != PATTERN_COLORS[col]:
            raise RuntimeError(f"VCD clean reference wrong at {(frame, row, col)}: {color}/{status}")

    return {
        "vcd_fault_pixels": len(fault_samples),
        "vcd_underrun_pixels": len(fault_unders),
        "vcd_clean_pixels": len(clean_samples),
    }


def run_simulation() -> str:
    iverilog = find_tool("iverilog")
    vvp = find_tool("vvp")
    vvp_path = BUILD / "tb_video_underrun_guard.vvp"

    compile_result = run_command(
        [
            iverilog,
            "-g2012",
            "-Wall",
            "-o",
            str(vvp_path),
            str(HERE / "video_underrun_guard.v"),
            str(HERE / "tb_video_underrun_guard.v"),
        ],
        log_name="compile.log",
    )
    if "error:" in (compile_result.stdout + compile_result.stderr).lower():
        raise RuntimeError("Icarus compilation reported an error")

    sim_result = run_command([vvp, str(vvp_path)], log_name="simulation.log")
    output = sim_result.stdout + sim_result.stderr
    print(sim_result.stdout, end="")

    if "PASS: video_underrun_guard waveform and statistics checks" not in output:
        raise RuntimeError("testbench did not print PASS")
    if "WARNING:" in output and "$fwrite" in output:
        raise RuntimeError("CSV formatting produced Icarus arguments warnings")

    return output


def check_waveform_statistics() -> dict[str, object]:
    fault_rows = read_csv_rows("pixel_trace_fault.csv")
    under_rows = read_csv_rows("underrun_events.csv")
    stale_rows = read_csv_rows("stale_events.csv")
    line_rows = read_csv_rows("line_events.csv")
    bus_rows = read_csv_rows("bus_pause_events.csv")
    clean_rows = read_csv_rows("pixel_trace_clean.csv")

    if len(fault_rows) != 96:
        raise RuntimeError(f"fault trace has {len(fault_rows)} visible pixels, expected 96")
    if len(clean_rows) != 96:
        raise RuntimeError(f"clean trace has {len(clean_rows)} visible pixels, expected 96")

    actual_unders = [
        (int(row["frame"]), int(row["row"]), int(row["col"]), normalize_color(row["color"]))
        for row in under_rows
    ]
    if actual_unders != EXPECTED_UNDERRUNS:
        raise RuntimeError(f"underrun mismatch:\nactual={actual_unders}\nexpected={EXPECTED_UNDERRUNS}")

    trace_unders = [
        (int(row["frame"]), int(row["row"]), int(row["col"]), normalize_color(row["color"]))
        for row in fault_rows
        if row["underrun"] == "1"
    ]
    if trace_unders != EXPECTED_UNDERRUNS:
        raise RuntimeError("trace underrun rows do not match underrun_events.csv")

    coordinate_counts = Counter((int(row["frame"]), int(row["row"])) for row in fault_rows)
    if len(coordinate_counts) != 12 or any(count != 8 for count in coordinate_counts.values()):
        raise RuntimeError(f"fault coordinate coverage is wrong: {dict(coordinate_counts)}")

    for row in fault_rows:
        frame = int(row["frame"])
        row_id = int(row["row"])
        col = int(row["col"])
        color = normalize_color(row["color"])
        if row["underrun"] == "1":
            if (frame, row_id, col, color) not in EXPECTED_UNDERRUNS:
                raise RuntimeError(f"unexpected underrun pixel: {row}")
            if row["status"] != "1":
                raise RuntimeError(f"underrun status is not STATUS_UNDERRUN: {row}")
        else:
            if color != PATTERN_COLORS[col] or row["status"] != "0":
                raise RuntimeError(f"fault pattern pixel wrong at {frame}/{row_id}/{col}: {row}")

    actual_stales = [
        (
            int(row["current_frame"]),
            int(row["current_row"]),
            int(row["current_col"]),
            int(row["input_frame"]),
            int(row["input_row"]),
            int(row["input_col"]),
            normalize_color(row["color"]),
        )
        for row in stale_rows
    ]
    if actual_stales != EXPECTED_STALES:
        raise RuntimeError(f"stale response mismatch:\nactual={actual_stales}\nexpected={EXPECTED_STALES}")

    line_points = [
        (int(row["good_frame"]), int(row["good_row"]), int(row["good_line_count"]))
        for row in line_rows
    ]
    for expected in EXPECTED_RECOVERY_LINES:
        if expected not in line_points:
            raise RuntimeError(f"recovery line missing from line events: {expected}; got {line_points}")
    if line_points[-1] != (1, 5, 9):
        raise RuntimeError(f"final good-line state wrong: {line_points[-1]}")

    bus_cycles = [int(row["cycle"]) for row in bus_rows]
    if bus_cycles != EXPECTED_BUS_CYCLES:
        raise RuntimeError(f"bus pause cycles mismatch: {bus_cycles}")

    bus_groups: list[list[int]] = []
    for cycle in bus_cycles:
        if not bus_groups or cycle != bus_groups[-1][-1] + 1:
            bus_groups.append([cycle])
        else:
            bus_groups[-1].append(cycle)
    if [len(group) for group in bus_groups] != [3, 4]:
        raise RuntimeError(f"expected exactly two contiguous bus-pause intervals, got {bus_groups}")

    for row in clean_rows:
        col = int(row["col"])
        if normalize_color(row["color"]) != PATTERN_COLORS[col] or row["status"] != "0":
            raise RuntimeError(f"clean reference pixel mismatch: {row}")

    vcd = BUILD / "video_underrun_guard.vcd"
    if not vcd.exists() or vcd.stat().st_size < 1000:
        raise RuntimeError("VCD waveform was not generated")
    vcd_stats = check_vcd_waveform(vcd)

    return {
        "fault_pixels": len(fault_rows),
        "underrun_pixels": len(under_rows),
        "stale_responses": len(stale_rows),
        "good_line_events": len(line_rows),
        "clean_pixels": len(clean_rows),
        "bus_pause_cycles": len(bus_rows),
        "vcd_bytes": vcd.stat().st_size,
        **vcd_stats,
    }


def synthesize(script_name: str, json_name: str, log_name: str) -> dict[str, object]:
    yosys = find_tool("yosys")
    result = run_command([yosys, "-s", str(HERE / script_name)], log_name=log_name)
    log = result.stdout + result.stderr

    json_path = BUILD / json_name
    if not json_path.exists():
        raise RuntimeError(f"Yosys did not write {json_path}")
    design_json = json.loads(json_path.read_text(encoding="utf-8"))

    latch_cells: list[tuple[str, str]] = []
    memory_cells: list[tuple[str, str]] = []
    cell_types: Counter[str] = Counter()
    for module in design_json.get("modules", {}).values():
        for cell_name, cell in module.get("cells", {}).items():
            cell_type = str(cell.get("type", ""))
            cell_types[cell_type] += 1
            if "LATCH" in cell_type.upper() or "DLAT" in cell_type.upper():
                latch_cells.append((cell_name, cell_type))
            if re.match(r"^\$(mem|rdmem|wrmem|mem_v2)(\b|_)", cell_type):
                memory_cells.append((cell_name, cell_type))

    inferred_latch_lines = [
        line for line in log.splitlines()
        if re.search(r"(?<!No )Latch inferred", line, re.IGNORECASE)
    ]
    if latch_cells or memory_cells or inferred_latch_lines:
        raise RuntimeError(
            f"unexpected synthesis state cells: latches={latch_cells}, "
            f"memories={memory_cells}, latch_log={inferred_latch_lines}"
        )

    sequential_cells = sum(
        count
        for cell_type, count in cell_types.items()
        if cell_type.startswith("$_DFF") or cell_type.startswith("$_SDFF")
    )
    return {
        "cells": sum(cell_types.values()),
        "sequential_cells": sequential_cells,
        "latch_cells": 0,
        "memory_cells": 0,
        "top_cells": dict(cell_types.most_common(8)),
    }


def main() -> int:
    print("== Simulation ==")
    run_simulation()

    print("== Waveform statistics ==")
    stats = check_waveform_statistics()
    for key, value in stats.items():
        print(f"{key}: {value}")

    print("== Synthesis latch check (default geometry) ==")
    synth_default = synthesize(
        "synth_video_underrun_guard.ys",
        "video_underrun_guard.json",
        "synth_default.log",
    )
    print(json.dumps(synth_default, ensure_ascii=False, indent=2))

    print("== Synthesis latch check (H_ACTIVE=12 parameter override) ==")
    synth_h12 = synthesize(
        "synth_video_underrun_guard_h12.ys",
        "video_underrun_guard_h12.json",
        "synth_h12.log",
    )
    print(json.dumps(synth_h12, ensure_ascii=False, indent=2))

    report = f"""Video underrun guard verification
=================================

Simulation: PASS (Icarus Verilog {find_tool('iverilog')})
Waveform statistics: {json.dumps(stats, ensure_ascii=False, sort_keys=True)}
Expected underrun positions/colors: {EXPECTED_UNDERRUNS}
Rejected stale responses: {len(EXPECTED_STALES)}
Recovery line events checked: {EXPECTED_RECOVERY_LINES}
Bus pause cycles/groups: {EXPECTED_BUS_CYCLES} -> groups lengths [3, 4]
Clean no-stall reference: 96/96 column pixels exact, 0 underruns, 0 stale drops.
Synthesis default: {json.dumps(synth_default, ensure_ascii=False, sort_keys=True)}
Synthesis H_ACTIVE=12: {json.dumps(synth_h12, ensure_ascii=False, sort_keys=True)}
Latch check: PASS (Yosys select assertion plus JSON cell scan)
Artifacts: build/video_underrun_guard.vcd and build/*.csv
"""
    (HERE / "verification_report.txt").write_text(report, encoding="utf-8")
    print("\n" + report)
    print(f"Report written: {HERE / 'verification_report.txt'}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001 - CLI verification entry point
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
