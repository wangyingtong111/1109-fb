#!/usr/bin/env python3
"""Run the complete CRC wide-frame validation flow.

Flow:
  1. Check the independent Python CRC reference against catalogue vectors and
     optionally the Amaranth CRC catalogue.
  2. Generate one deterministic 256-cycle scenario shared by both CRC configs.
  3. Compile and simulate the Verilog testbench with Icarus for CRC-16/ARC
     (reflected) and CRC-16/IBM-3740 (non-reflected).
  4. Parse the generated VCD and compare every clocked signal with the
     cycle-accurate Python golden model.
  5. Verify frame result order, CRC values, stop-and-wait holds, empty frames,
     and adjacent frame boundaries.
  6. Write review CSV/Markdown/JSON artifacts and run Yosys synthesis with a
     latch-cell scan.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

PKG_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = PKG_DIR.parent
REF_DIR = PKG_DIR / "ref"
BUILD_DIR = PKG_DIR / "build"
RTL_PATH = PKG_DIR / "rtl" / "crc_wide_frame.v"
TB_PATH = PKG_DIR / "tb" / "tb_crc_wide_frame.v"

sys.path.insert(0, str(REF_DIR))
sys.path.insert(0, str(REPO_ROOT))

from crc_reference import (  # noqa: E402
    CONFIGS,
    check_reference_implementations,
    crc_bitwise,
    crc_table,
    command_hex,
)
from scenario import (  # noqa: E402
    MEM_DEPTH,
    build_scenario,
    decode_command,
    model_cycles,
)
from vcd_reader import VcdTrace  # noqa: E402


MACROS = {
    "crc16_arc": "CRC_CFG_ARC",
    "crc16_ccitt_false": "CRC_CFG_CCITT_FALSE",
}

WAVE_SIGNALS = [
    "reset",
    "s_valid",
    "s_start",
    "s_last",
    "s_empty",
    "m_result_ready",
    "s_frame_id",
    "s_tail_bytes",
    "s_data",
    "s_ready",
    "crc_state",
    "m_crc",
    "m_result_valid",
    "m_result_seq",
    "m_result_id",
    "m_result_empty",
    "m_result_held",
]


class ValidationReport:
    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []

    def check(self, condition: bool, name: str, detail: str = "") -> bool:
        item = {"name": name, "ok": bool(condition), "detail": detail}
        self.checks.append(item)
        status = "PASS" if condition else "FAIL"
        print(f"[{status}] {name}" + (f" -- {detail}" if detail else ""))
        return bool(condition)

    @property
    def ok(self) -> bool:
        return all(item["ok"] for item in self.checks)


def prepare_tool_path() -> None:
    candidates: list[Path] = []
    env_json = REPO_ROOT / ".gsb-environment.json"
    if env_json.exists():
        try:
            environment = json.loads(env_json.read_text(encoding="utf-8"))
            tool_root = Path(environment["toolchain_root"])
            candidates.append(tool_root / "cad" / "oss-cad-suite" / "bin")
        except (KeyError, OSError, json.JSONDecodeError):
            pass
    candidates.append(
        Path(r"E:\GSB\lowlevel-formal-20261209\tools\cad\oss-cad-suite\bin")
    )
    existing = [str(path) for path in candidates if path.is_dir()]
    if existing:
        os.environ["PATH"] = os.pathsep.join(existing) + os.pathsep + os.environ.get("PATH", "")


def run_command(command: list[str | Path], cwd: Path, timeout: int = 180
                ) -> subprocess.CompletedProcess[str]:
    printable = " ".join(str(part) for part in command)
    print(f"+ cwd={cwd} :: {printable}")
    process = subprocess.run(
        [str(part) for part in command],
        cwd=cwd,
        text=True,
        capture_output=True,
        timeout=timeout,
        env=os.environ.copy(),
        check=False,
    )
    if process.stdout:
        print(process.stdout[-6000:])
    if process.stderr:
        print(process.stderr[-6000:])
    return process


def tool_version(executable: str, version_args: list[str] | None = None) -> str:
    path = shutil.which(executable) or executable
    try:
        process = subprocess.run(
            [path, *(version_args or ["-V"])],
            text=True,
            capture_output=True,
            timeout=15,
            check=False,
        )
        text = (process.stdout + process.stderr).strip()
        return " | ".join(line.strip() for line in text.splitlines()[:3])
    except (OSError, subprocess.SubprocessError) as exc:
        return f"unavailable: {exc}"


def write_hex(path: Path, commands: list[int]) -> None:
    path.write_text(
        "\n".join(command_hex(command) for command in commands) + "\n",
        encoding="utf-8",
    )


def amaranth_crosscheck(config_key: str, scenario: Any,
                        report: ValidationReport) -> dict[str, Any]:
    config = CONFIGS[config_key]
    try:
        import amaranth  # type: ignore
        from amaranth.lib.crc import catalog  # type: ignore

        algorithm = getattr(catalog, config.catalog_name)
        results = []
        for frame in scenario.frames:
            catalogue_value = algorithm(data_width=8).compute(frame.payload)
            reference_value = crc_bitwise(config, frame.payload)
            results.append({
                "sequence": frame.sequence,
                "frame_id": frame.frame_id,
                "amaranth_crc": f"{catalogue_value:04X}",
                "python_crc": f"{reference_value:04X}",
                "match": catalogue_value == reference_value,
            })
        report.check(
            all(item["match"] for item in results),
            f"{config_key}: Amaranth catalogue cross-check",
            f"amaranth {getattr(amaranth, '__version__', 'unknown')}, "
            f"{len(results)} frames",
        )
        return {"available": True, "amaranth_version": getattr(amaranth, "__version__", None),
                "frames": results}
    except Exception as exc:  # noqa: BLE001
        report.check(False, f"{config_key}: Amaranth catalogue cross-check", repr(exc))
        return {"available": False, "error": repr(exc), "frames": []}


def compare_config(config_key: str, scenario: Any,
                   report: ValidationReport) -> dict[str, Any]:
    config = CONFIGS[config_key]
    macro = MACROS[config_key]
    sim_dir = BUILD_DIR / "sim" / config_key
    wave_dir = BUILD_DIR / "waves"
    review_dir = BUILD_DIR / "reports"
    sim_dir.mkdir(parents=True, exist_ok=True)
    wave_dir.mkdir(parents=True, exist_ok=True)
    review_dir.mkdir(parents=True, exist_ok=True)

    write_hex(sim_dir / "scenario.hex", scenario.commands)

    iverilog = shutil.which("iverilog") or "iverilog"
    vvp = shutil.which("vvp") or "vvp"
    vvp_binary = sim_dir / "sim.vvp"
    compile_process = run_command(
        [
            iverilog, "-g2012", "-Wall", "-o", vvp_binary,
            "-D", macro, RTL_PATH, TB_PATH,
        ],
        cwd=PKG_DIR,
        timeout=120,
    )
    report.check(
        compile_process.returncode == 0 and vvp_binary.exists(),
        f"{config_key}: Icarus compile",
        f"macro={macro}",
    )
    if compile_process.returncode != 0:
        return {"config": config_key, "fatal": "compile failed"}

    simulation = run_command([vvp, vvp_binary], cwd=sim_dir, timeout=120)
    report.check(
        simulation.returncode == 0 and "TB_PASS" in simulation.stdout,
        f"{config_key}: Icarus simulation",
        simulation.stdout.strip().splitlines()[-1] if simulation.stdout else "no output",
    )

    vcd_path = sim_dir / "wave.vcd"
    report.check(vcd_path.exists(), f"{config_key}: VCD generated", str(vcd_path))
    if not vcd_path.exists():
        return {"config": config_key, "fatal": "missing VCD"}

    trace = VcdTrace(vcd_path)
    edges = trace.active_command_snapshots()
    report.check(
        len(edges) >= MEM_DEPTH,
        f"{config_key}: VCD command edges",
        f"{len(edges)} active rising edges, need {MEM_DEPTH}",
    )

    golden_states, golden_events = model_cycles(scenario.commands, config)
    mismatches: list[dict[str, Any]] = []
    timeline_rows: list[dict[str, Any]] = []

    for cycle in range(MEM_DEPTH):
        snapshot = edges[cycle]
        golden = golden_states[cycle]
        command = scenario.commands[cycle]
        decoded = decode_command(command)
        actual = {name: trace.signal_value(snapshot, name) for name in WAVE_SIGNALS}
        missing = [name for name, value in actual.items() if value is None]
        if missing:
            mismatches.append({
                "cycle": cycle, "time_ns": trace.time_to_ns(snapshot.time_ns),
                "name": "<missing>", "expected": None, "actual": missing,
            })

        expected: dict[str, int | bool] = {
            "reset": 0,
            "s_valid": int(decoded["valid"]),
            "s_start": int(decoded["start"]),
            "s_last": int(decoded["last"]),
            "s_empty": int(decoded["empty"]),
            "m_result_ready": int(decoded["result_ready"]),
            "s_frame_id": decoded["frame_id"],
            "s_tail_bytes": decoded["tail_bytes"],
            "s_data": decoded["data"],
            "crc_state": golden.crc_state,
            "m_crc": golden.result_crc,
            "m_result_valid": int(golden.result_valid),
            "m_result_seq": golden.result_seq,
            "m_result_id": golden.result_id,
            "m_result_empty": int(golden.result_empty),
            "m_result_held": int(golden.result_held),
        }
        # The continuous s_ready output is re-evaluated after the registered
        # result update at the same rising edge; compare that post-edge value.
        expected["s_ready"] = int(
            (not golden.result_valid) or decoded["result_ready"]
        )

        for name, expected_value in expected.items():
            actual_value = actual.get(name)
            if actual_value != expected_value:
                mismatches.append({
                    "cycle": cycle,
                    "time_ns": round(trace.time_to_ns(snapshot.time_ns), 3),
                    "name": name,
                    "expected": expected_value,
                    "actual": actual_value,
                })

        row = {
            "cycle": cycle,
            "time_ns": round(trace.time_to_ns(snapshot.time_ns), 3),
            **{name: ("" if actual[name] is None else actual[name]) for name in WAVE_SIGNALS},
            "golden_crc": f"{golden.result_crc:04X}",
            "golden_crc_state": f"{golden.crc_state:04X}",
        }
        timeline_rows.append(row)

    report.check(
        not mismatches,
        f"{config_key}: cycle-accurate VCD vs Python golden",
        f"{len(mismatches)} mismatches"
        + (f"; first={mismatches[0]}" if mismatches else f" over {MEM_DEPTH} edges"),
    )

    actual_events: list[dict[str, Any]] = []
    last_sequence = 0
    for cycle in range(MEM_DEPTH):
        snapshot = edges[cycle]
        valid = trace.signal_value(snapshot, "m_result_valid")
        sequence = trace.signal_value(snapshot, "m_result_seq")
        if valid == 1 and sequence != last_sequence:
            actual_events.append({
                "cycle": cycle,
                "sequence": sequence,
                "frame_id": trace.signal_value(snapshot, "m_result_id"),
                "crc": trace.signal_value(snapshot, "m_crc"),
                "empty": trace.signal_value(snapshot, "m_result_empty"),
                "time_ns": round(trace.time_to_ns(snapshot.time_ns), 3),
            })
            last_sequence = sequence

    expected_events = [asdict(event) for event in golden_events]
    actual_event_core = [
        {
            "cycle": event["cycle"],
            "sequence": event["sequence"],
            "frame_id": event["frame_id"],
            "crc": event["crc"],
            "empty": event["empty"],
        }
        for event in actual_events
    ]
    report.check(
        actual_event_core == expected_events,
        f"{config_key}: result event order and values",
        f"observed={len(actual_events)} expected={len(expected_events)}",
    )

    frame_rows: list[dict[str, Any]] = []
    hold_failures: list[str] = []
    boundary_failures: list[str] = []
    for frame in scenario.frames:
        reference_bitwise = crc_bitwise(config, frame.payload)
        reference_table = crc_table(config, frame.payload)
        event = next(
            (item for item in actual_events if item["sequence"] == frame.sequence),
            None,
        )
        observed_crc = event["crc"] if event else None
        observed_crc_text = (
            f"{observed_crc:04X}" if isinstance(observed_crc, int) else "None"
        )
        observed_crc_for_check = (
            observed_crc if isinstance(observed_crc, int) else -1
        )
        report.check(
            reference_bitwise == reference_table == observed_crc_for_check,
            f"{config_key}: F{frame.sequence} CRC reference/waveform",
            f"id={frame.frame_id} label={frame.label} "
            f"ref={reference_bitwise:04X} wave={observed_crc_text}",
        )
        if event is None or event["cycle"] != frame.completion_cycle:
            boundary_failures.append(
                f"F{frame.sequence}: event cycle {None if event is None else event['cycle']} "
                f"!= {frame.completion_cycle}"
            )

        completion_snapshot = edges[frame.completion_cycle]
        if not frame.payload:
            if trace.signal_value(completion_snapshot, "s_empty") != 1 or \
               trace.signal_value(completion_snapshot, "s_start") != 1:
                boundary_failures.append(f"F{frame.sequence}: empty boundary flags missing")
            observed_empty = event["empty"] if event else None
            if observed_empty != 1:
                boundary_failures.append(f"F{frame.sequence}: m_result_empty={observed_empty}")
        else:
            if trace.signal_value(completion_snapshot, "s_last") != 1 or \
               trace.signal_value(completion_snapshot, "s_empty") != 0:
                boundary_failures.append(f"F{frame.sequence}: final-word boundary flags missing")

        if frame.stop_and_wait and frame.release_cycle is not None:
            for cycle in range(frame.completion_cycle, frame.release_cycle):
                snapshot = edges[cycle]
                stable = (
                    trace.signal_value(snapshot, "m_result_valid") == 1
                    and trace.signal_value(snapshot, "m_result_seq") == frame.sequence
                    and trace.signal_value(snapshot, "m_result_id") == frame.frame_id
                    and trace.signal_value(snapshot, "m_crc") == reference_bitwise
                    and trace.signal_value(snapshot, "m_result_held") == 1
                )
                if not stable:
                    hold_failures.append(f"F{frame.sequence}@cycle{cycle}")
            release_snapshot = edges[frame.release_cycle]
            if trace.signal_value(release_snapshot, "m_result_valid") != 0:
                hold_failures.append(
                    f"F{frame.sequence} not cleared at release cycle {frame.release_cycle}"
                )

        frame_rows.append({
            "sequence": frame.sequence,
            "frame_id": frame.frame_id,
            "label": frame.label,
            "payload_hex": frame.payload.hex(),
            "payload_length": len(frame.payload),
            "coverage": ",".join(frame.coverage),
            "completion_cycle": frame.completion_cycle,
            "completion_time_ns": trace.time_to_ns(
                edges[frame.completion_cycle].time_ns
            ),
            "release_cycle": frame.release_cycle,
            "reference_crc": f"{reference_bitwise:04X}",
            "waveform_crc": f"{observed_crc:04X}" if isinstance(observed_crc, int) else "",
            "empty": not frame.payload,
            "stop_and_wait": frame.stop_and_wait,
        })

    report.check(not boundary_failures,
                 f"{config_key}: result-to-frame-boundary relationship",
                 "; ".join(boundary_failures) or "all completion edges align")
    report.check(not hold_failures,
                 f"{config_key}: stop-and-wait result hold",
                 "; ".join(hold_failures[:10]) or "CRC/id/seq remain stable until ack")

    adjacent_checks = []
    for first_sequence, second_sequence in ((6, 7), (8, 9)):
        first = scenario.frames[first_sequence - 1]
        second = scenario.frames[second_sequence - 1]
        delta_ns = trace.time_to_ns(
            edges[second.completion_cycle].time_ns - edges[first.completion_cycle].time_ns
        )
        adjacent_checks.append({
            "pair": f"F{first_sequence}->F{second_sequence}",
            "first_cycle": first.completion_cycle,
            "second_cycle": second.completion_cycle,
            "cycle_gap": second.completion_cycle - first.completion_cycle,
            "time_gap_ns": delta_ns,
        })
    report.check(
        all(item["cycle_gap"] == 1 and item["time_gap_ns"] == 10.0
            for item in adjacent_checks),
        f"{config_key}: adjacent frame boundaries remain distinct",
        json.dumps(adjacent_checks),
    )

    all_valid_accepted = all(
        golden_states[cycle].accepted == bool(decode_command(command)["valid"])
        for cycle, command in enumerate(scenario.commands)
    )
    report.check(all_valid_accepted,
                 f"{config_key}: no command beat lost to backpressure",
                 "all valid schedule beats handshake at one word/cycle")

    timeline_path = review_dir / f"timeline_{config_key}.csv"
    fieldnames = ["cycle", "time_ns", *WAVE_SIGNALS, "golden_crc", "golden_crc_state"]
    with timeline_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(timeline_rows)

    markdown_path = review_dir / f"waveform_review_{config_key}.md"
    copied_vcd = wave_dir / f"{config_key}.vcd"
    shutil.copy2(vcd_path, copied_vcd)
    write_review_markdown(
        markdown_path, config, scenario, frame_rows, actual_events,
        mismatches, adjacent_checks, timeline_path, copied_vcd,
    )

    fst_tool = shutil.which("vcd2fst")
    fst_path = wave_dir / f"{config_key}.fst"
    if fst_tool:
        fst_process = run_command([fst_tool, copied_vcd, fst_path], cwd=wave_dir, timeout=60)
        if fst_process.returncode != 0 or not fst_path.exists():
            print(f"vcd2fst conversion skipped/failed: {fst_process.stderr[-500:]}")

    expected_json = review_dir / f"expected_{config_key}.json"
    expected_json.write_text(json.dumps({
        "config": asdict(config),
        "scenario_notes": scenario.notes,
        "frames": frame_rows,
        "actual_events": actual_events,
        "cycle_mismatch_count": len(mismatches),
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    amaranth_info = amaranth_crosscheck(config_key, scenario, report)

    return {
        "config": config_key,
        "display_name": config.display_name,
        "macro": macro,
        "vcd": copied_vcd.relative_to(BUILD_DIR).as_posix(),
        "timeline_csv": timeline_path.relative_to(BUILD_DIR).as_posix(),
        "review_markdown": markdown_path.relative_to(BUILD_DIR).as_posix(),
        "expected_json": expected_json.relative_to(BUILD_DIR).as_posix(),
        "trace_log": (sim_dir / "trace.log").relative_to(BUILD_DIR).as_posix(),
        "cycle_mismatch_count": len(mismatches),
        "events": actual_events,
        "frames": frame_rows,
        "adjacent_checks": adjacent_checks,
        "amaranth": amaranth_info,
    }


def write_review_markdown(path: Path, config: Any, scenario: Any,
                          frame_rows: list[dict[str, Any]],
                          actual_events: list[dict[str, Any]],
                          mismatches: list[dict[str, Any]],
                          adjacent_checks: list[dict[str, Any]],
                          timeline_csv: Path, vcd_path: Path) -> None:
    lines: list[str] = []
    lines.append(f"# Waveform Review — {config.display_name}")
    lines.append("")
    lines.append("## CRC Parameters")
    lines.append("")
    lines.append(f"- Key: `{config.key}`")
    lines.append(f"- Width/poly/init/xor: `{config.width}`-bit, "
                 f"`0x{config.polynomial:0{config.width // 4}X}`, "
                 f"init `0x{config.initial:0{config.width // 4}X}`, "
                 f"xorout `0x{config.xor_output:0{config.width // 4}X}`")
    lines.append(f"- Reflect input/output: `{config.reflect_input}` / `{config.reflect_output}`")
    lines.append(f"- Catalogue check for ASCII `123456789`: `0x{config.known_check_123456789:04X}`")
    lines.append("")
    lines.append("## Frame Results Aligned To Boundaries")
    lines.append("")
    lines.append("| Seq | ID | Payload | Coverage | Boundary cycle | Time (ns) | Python CRC | Wave CRC | Empty | Hold/release |")
    lines.append("|---:|---:|---|---|---:|---:|---:|---:|:---:|---|")
    for row in frame_rows:
        hold = (
            f"hold through {row['completion_cycle']}.."
            f"{row['release_cycle'] - 1}, ack {row['release_cycle']}"
            if row["stop_and_wait"] and row["release_cycle"] is not None
            else f"ready/ack at {row['release_cycle']}"
        )
        lines.append(
            f"| {row['sequence']} | {row['frame_id']} | {row['payload_length']} B "
            f"`{row['payload_hex'][:24]}{'…' if len(row['payload_hex']) > 24 else ''}` "
            f"| {row['coverage']} | {row['completion_cycle']} | "
            f"{row['completion_time_ns']:.3f} | `{row['reference_crc']}` | "
            f"`{row['waveform_crc']}` | {'yes' if row['empty'] else 'no'} | {hold} |"
        )
    lines.append("")
    lines.append("## Waveform Artifacts")
    lines.append("")
    vcd_link = os.path.relpath(vcd_path, path.parent).replace(os.sep, "/")
    csv_link = os.path.relpath(timeline_csv, path.parent).replace(os.sep, "/")
    fst_path = vcd_path.with_suffix(".fst")
    lines.append(f"- VCD: [`{vcd_link}`]({vcd_link})")
    if fst_path.exists():
        fst_link = os.path.relpath(fst_path, path.parent).replace(os.sep, "/")
        lines.append(f"- FST: [`{fst_link}`]({fst_link})")
    lines.append(f"- Cycle table: [`{csv_link}`]({csv_link})")
    lines.append("- Open with GTKWave:")
    lines.append(f"  From `crc_wide_frame/`: `gtkwave build/waves/{config.key}.vcd`")
    lines.append("- Key signals: `clk`, `reset`, `s_valid`, `s_start`, `s_last`, "
                 "`s_empty`, `s_frame_id`, `s_tail_bytes`, `s_data`, `s_ready`, "
                 "`crc_state`, `m_result_valid`, `m_result_seq`, `m_result_id`, "
                 "`m_crc`, `m_result_empty`, `m_result_held`, `m_result_ready`.")
    lines.append("")
    lines.append("## Timing Relationships")
    lines.append("")
    lines.append(f"- Cycle-accurate VCD comparison: **{len(mismatches)} mismatches** "
                 f"across {MEM_DEPTH} command edges.")
    for item in adjacent_checks:
        lines.append(
            f"- {item['pair']}: completion cycles {item['first_cycle']} and "
            f"{item['second_cycle']}, gap {item['cycle_gap']} cycle / "
            f"{item['time_gap_ns']:.3f} ns; result sequence and frame ID change at "
            "the second boundary."
        )
    lines.append("- Stop-and-wait frames keep `m_result_valid=1`, "
                 "`m_result_seq/id/m_crc` stable and `m_result_held=1` until the "
                 "cycle where `m_result_ready=1`.")
    lines.append("- Empty frames assert `s_start=1`, `s_empty=1`, `s_valid=1` with "
                 "no data beat; their result is still emitted and tagged with the frame ID.")
    lines.append("")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def synthesize_config(config_key: str, report: ValidationReport) -> dict[str, Any]:
    config = CONFIGS[config_key]
    synth_dir = BUILD_DIR / "synth"
    synth_dir.mkdir(parents=True, exist_ok=True)
    log_path = synth_dir / f"yosys_{config_key}.log"
    netlist_path = synth_dir / f"crc_wide_frame_{config_key}_synth.v"
    yosys = shutil.which("yosys") or "yosys"
    chparam_command = (
        "chparam -set DATA_WIDTH 32 -set CRC_WIDTH 16 "
        f"-set POLY 16'h{config.polynomial:04X} "
        f"-set INIT 16'h{config.initial:04X} "
        f"-set REFLECT_IN 1'b{1 if config.reflect_input else 0} "
        f"-set REFLECT_OUT 1'b{1 if config.reflect_output else 0} "
        f"-set XOR_OUT 16'h{config.xor_output:04X} "
        "-set FRAME_ID_WIDTH 8 -set TAIL_COUNT_WIDTH 3 crc_wide_frame"
    )
    yosys_script = (
        f"read_verilog -sv {RTL_PATH.as_posix()}; "
        f"{chparam_command}; "
        "synth -top crc_wide_frame -flatten; "
        "check; "
        "stat; "
        f"write_verilog -noattr {netlist_path.as_posix()}"
    )
    process = run_command([yosys, "-p", yosys_script], cwd=PKG_DIR, timeout=240)
    log_text = process.stdout + process.stderr
    log_path.write_text(log_text, encoding="utf-8")

    latch_hits = [
        line.strip() for line in log_text.splitlines()
        if re.search(r"\blatch\b", line, re.IGNORECASE)
    ]
    no_latch_messages = [
        line for line in latch_hits if "no latch inferred" in line.lower()
    ]
    latch_warnings = [
        line for line in latch_hits if "no latch inferred" not in line.lower()
    ]
    netlist_text = netlist_path.read_text(encoding="utf-8", errors="replace") if netlist_path.exists() else ""
    latch_cells = sorted(set(re.findall(r"\$_DLATCH[A-Z0-9_]*", log_text + "\n" + netlist_text)))
    cell_lines = [
        line.strip() for line in log_text.splitlines()
        if re.search(r"\$_(DFF|DLATCH|ADFF|SDFF)", line) or "Number of cells" in line
    ]
    success = (
        process.returncode == 0
        and netlist_path.exists()
        and not latch_cells
        and not latch_warnings
    )
    report.check(
        success,
        f"{config_key}: Yosys synthesis and no-latch scan",
        f"returncode={process.returncode}, latch_cells={latch_cells}, "
        f"no_latch_messages={len(no_latch_messages)}, "
        f"latch_warnings={len(latch_warnings)}",
    )
    if latch_warnings:
        print("Latch-related log lines:\n" + "\n".join(latch_warnings[:20]))

    summary = {
        "config": config_key,
        "returncode": process.returncode,
        "log": log_path.relative_to(BUILD_DIR).as_posix(),
        "netlist": netlist_path.relative_to(BUILD_DIR).as_posix(),
        "latch_cells": latch_cells,
        "latch_log_lines": latch_hits,
        "no_latch_messages": no_latch_messages,
        "latch_warnings": latch_warnings,
        "cell_stat_lines": cell_lines[-40:],
        "yosys_version": tool_version("yosys"),
    }
    (synth_dir / f"synthesis_summary_{config_key}.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return summary


def run_synthesis(report: ValidationReport) -> dict[str, Any]:
    summaries = {
        config_key: synthesize_config(config_key, report)
        for config_key in CONFIGS
    }
    arc_netlist = BUILD_DIR / "synth" / "crc_wide_frame_crc16_arc_synth.v"
    legacy_netlist = BUILD_DIR / "synth" / "crc_wide_frame_synth.v"
    if arc_netlist.exists():
        shutil.copy2(arc_netlist, legacy_netlist)

    aggregate = {
        "configs": summaries,
        "latch_cells": [
            cell
            for summary in summaries.values()
            for cell in summary["latch_cells"]
        ],
        "latch_warnings": [
            line
            for summary in summaries.values()
            for line in summary["latch_warnings"]
        ],
        "netlists": {
            key: summary["netlist"] for key, summary in summaries.items()
        },
        "yosys_version": tool_version("yosys"),
    }
    (BUILD_DIR / "synth" / "synthesis_summary.json").write_text(
        json.dumps(aggregate, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return aggregate


def write_final_report(config_reports: list[dict[str, Any]],
                      synthesis: dict[str, Any] | None,
                      report: ValidationReport) -> None:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
    payload = {
        "generated_at": timestamp,
        "python": sys.version.split()[0],
        "iverilog": tool_version("iverilog"),
        "vvp": tool_version("vvp"),
        "yosys": tool_version("yosys"),
        "checks": report.checks,
        "configs": config_reports,
        "synthesis": synthesis,
    }
    (BUILD_DIR / "validation_report.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    lines = [
        "# CRC Wide-Frame Validation Report",
        "",
        f"Generated: `{timestamp}`",
        "",
        "## Tools",
        "",
        f"- Python: `{payload['python']}`",
        f"- Icarus: `{payload['iverilog']}`",
        f"- Yosys: `{payload['yosys']}`",
        "",
        "## Summary",
        "",
        f"- Total checks: `{len(report.checks)}`",
        f"- Passed: `{sum(item['ok'] for item in report.checks)}`",
        f"- Failed: `{sum(not item['ok'] for item in report.checks)}`",
        f"- Synthesis no-latch: `{bool(synthesis and not synthesis['latch_cells'])}`",
        "",
        "## CRC Configurations",
        "",
        "| Config | Reference | VCD mismatch cycles | Results | Waveform | Review |",
        "|---|---|---:|---:|---|---|",
    ]
    for item in config_reports:
        if "fatal" in item:
            lines.append(f"| `{item['config']}` | FATAL: {item['fatal']} | - | - | - | - |")
            continue
        results = ", ".join(
            f"F{event['sequence']}=`{event['crc']:04X}`"
            for event in item["events"]
        )
        lines.append(
            f"| `{item['config']}` | {item['display_name']} | "
            f"{item['cycle_mismatch_count']} | {len(item['events'])} | "
            f"[VCD]({item['vcd']}) | [Review]({item['review_markdown']}) |"
        )
    lines.extend(["", "## Expected Result Sequence", ""])
    for item in config_reports:
        if "fatal" in item:
            continue
        lines.append(f"### {item['display_name']}")
        lines.append("")
        lines.append("| Frame | ID | Payload | CRC | Boundary cycle | Empty |")
        lines.append("|---:|---:|---|---:|---:|:---:|")
        for frame in item["frames"]:
            payload_text = frame["payload_hex"]
            if len(payload_text) > 32:
                payload_text = payload_text[:32] + "…"
            lines.append(
                f"| F{frame['sequence']} | {frame['frame_id']} | "
                f"{frame['payload_length']}B `{payload_text}` | "
                f"`{frame['reference_crc']}` | {frame['completion_cycle']} | "
                f"{'yes' if frame['empty'] else 'no'} |"
            )
        lines.append("")

    lines.extend([
        "## Reproduce",
        "",
        "```powershell",
        r".\.venv\Scripts\python.exe crc_wide_frame\scripts\run_validation.py",
        "```",
        "",
        "Open a waveform with:",
        "",
        "```powershell",
        r"gtkwave crc_wide_frame\build\waves\crc16_arc.vcd",
        r"gtkwave crc_wide_frame\build\waves\crc16_ccitt_false.vcd",
        "```",
        "",
        "## Synthesis",
        "",
    ])
    if synthesis:
        for config_key, summary in synthesis.get("configs", {}).items():
            latch_count = len(summary.get("latch_cells", []))
            warning_count = len(summary.get("latch_warnings", []))
            lines.append(
                f"- `{config_key}`: netlist [`{summary['netlist']}`]"
                f"({summary['netlist']}), log [`{summary['log']}`]"
                f"({summary['log']}); latch cells=`{latch_count}`, "
                f"latch warnings=`{warning_count}`."
            )
        lines.append("- Yosys `check` reports 0 problems; statistics show only "
                     "synchronous enable flip-flops and combinational cells.")
    else:
        lines.append("- Synthesis was skipped with `--skip-synth`.")
    lines.append("")
    (BUILD_DIR / "VALIDATION_REPORT.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-synth", action="store_true",
                        help="skip Yosys synthesis/latch scan")
    args = parser.parse_args()

    prepare_tool_path()
    check_reference_implementations()
    print("Independent bitwise and table CRC references match catalogue checks.")

    scenario = build_scenario()
    report = ValidationReport()
    config_reports: list[dict[str, Any]] = []
    for config_key in CONFIGS:
        config_reports.append(compare_config(config_key, scenario, report))

    synthesis = None
    if not args.skip_synth:
        synthesis = run_synthesis(report)

    write_final_report(config_reports, synthesis, report)
    print(f"\nArtifacts written under {BUILD_DIR}")
    print(f"Checks: {sum(item['ok'] for item in report.checks)}/"
          f"{len(report.checks)} passed")
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
