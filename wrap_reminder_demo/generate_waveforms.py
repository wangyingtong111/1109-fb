"""Generate beat-accurate PyRTL waveforms for the wrap-safe reminder module.

The script runs the same behavior for ``width=4`` (a compact rollover/half-turn
view) and ``width=8`` (the board's actual timestamp width).  For each scenario
it writes:

* ``<scenario>_cycles.csv``: one row per simulated clock beat,
* ``<scenario>.vcd``: a VCD waveform for GTKWave or another viewer,
* ``<scenario>_ascii.txt``: PyRTL's ASCII waveform rendering,
* ``waveform_report.md``: checked key beats and cross-width comparison,
* ``key_beats.csv``: the critical cycles from every scenario.

Run with the repository virtual environment::

    .venv\\Scripts\\python.exe wrap_reminder_demo\\generate_waveforms.py
"""

from __future__ import annotations

import csv
import io
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pyrtl
from pyrtl.simulation import AsciiRendererConstants, WaveRenderer
from pyrtl.rtllib.wrap_reminder import (
    ReminderState,
    ScheduleStatus,
    WrapReminderPorts,
    build_wrap_reminder,
)

OUTPUT_DIR = Path(__file__).resolve().parent / "artifacts" / "waveforms"


def beat(time: int, schedule: int = 0, target: int = 0, ack: int = 0) -> dict[str, int]:
    return {"time": time, "schedule": schedule, "target": target, "ack": ack}


def board_wrap_cycles(width: int) -> list[dict[str, int]]:
    """Run the 250+3 case through rollover, using 250 mod 2**width."""
    modulus = 1 << width
    base = 250 % modulus
    target = (base + 3) % modulus
    cycles = []
    for index in range(14):
        cycle = beat((base + index) % modulus)
        if index == 0:
            cycle.update(schedule=1, target=target)
        cycles.append(cycle)
    return cycles


def full_lap_cycles(width: int) -> list[dict[str, int]]:
    """Run long enough to reach the same target one complete lap later."""
    modulus = 1 << width
    base = 250 % modulus
    target = (base + 3) % modulus
    cycles = []
    for index in range(modulus + 4):
        cycle = beat((base + index) % modulus)
        if index == 0:
            cycle.update(schedule=1, target=target)
        cycles.append(cycle)
    return cycles


def critical_accepted_cycles(width: int) -> list[dict[str, int]]:
    half_turn = 1 << (width - 1)
    target = half_turn - 1
    cycles = [beat(time) for time in range(half_turn)]
    cycles[0].update(schedule=1, target=target)
    return cycles


def critical_rejected_cycles(width: int) -> list[dict[str, int]]:
    half_turn = 1 << (width - 1)
    cycles = [beat(time) for time in range(half_turn + 1)]
    cycles[0].update(schedule=1, target=half_turn)
    return cycles


def race_cycles() -> list[dict[str, int]]:
    """Acknowledge item 1 while immediately scheduling/due item 2."""
    cycles = [beat(time) for time in range(9)]
    cycles[0].update(schedule=1, target=3)
    cycles[3].update(ack=1)
    cycles[5].update(schedule=1, target=5, ack=1)
    cycles[7].update(ack=1)
    return cycles


def consecutive_ack_cycles(width: int) -> list[dict[str, int]]:
    """Three reminders, with ack/schedule handoffs on consecutive beats."""
    base = 2 if width == 4 else 10
    cycles = [beat(base + index) for index in range(10)]
    cycles[0].update(schedule=1, target=base + 2)
    cycles[3].update(ack=1, schedule=1, target=base + 5)
    cycles[6].update(ack=1, schedule=1, target=base + 7)
    cycles[8].update(ack=1)
    return cycles


@dataclass(frozen=True)
class Check:
    label: str
    ok: bool
    detail: str = ""


@dataclass
class ScenarioResult:
    name: str
    width: int
    description: str
    cycles: list[dict[str, int]]
    rows: list[dict[str, int]]
    ports: WrapReminderPorts
    sim: pyrtl.Simulation
    checks: list[Check]


ROW_COLUMNS: list[tuple[str, str | None]] = [
    ("cycle", None),
    ("time", "timestamp"),
    ("state", "state_out"),
    ("target", "target_out"),
    ("schedule", "schedule"),
    ("target_in", "schedule_target"),
    ("ack", "acknowledge"),
    ("status", "schedule_status"),
    ("distance_sched", "schedule_distance"),
    ("distance_target", "target_distance"),
    ("pending", "pending"),
    ("armed", "armed"),
    ("notify", "notify"),
    ("due", "due"),
    ("ack_ok", "acknowledge_accepted"),
    ("sch_ok", "schedule_accepted"),
    ("sch_rej", "schedule_rejected"),
    ("event_id", "event_id"),
    ("new_id", "new_event_id"),
    ("ack_id", "acknowledged_event_id"),
]


def check_equal(label: str, actual: int, expected: int) -> Check:
    return Check(label, actual == expected, f"actual={actual}, expected={expected}")


def due_indices(rows: list[dict[str, int]]) -> list[int]:
    return [row["cycle"] for row in rows if row["due"] == 1]


def check_board(rows: list[dict[str, int]], width: int) -> list[Check]:
    modulus = 1 << width
    checks = [
        check_equal("request status is accepted-future", rows[0]["status"],
                    ScheduleStatus.ACCEPTED_FUTURE),
        check_equal("request modular distance is 3", rows[0]["distance_sched"], 3),
        check_equal("due pulse is exactly at offset 3", due_indices(rows), [3]),
        check_equal("notify remains asserted after due",
                    all(row["notify"] == 1 for row in rows[3:]), True),
        check_equal("state is ARMED on the due beat", rows[3]["state"],
                    ReminderState.ARMED),
        check_equal("state moves to NOTIFIED after due", rows[4]["state"],
                    ReminderState.NOTIFIED),
        check_equal("last pre-wrap beat is modulus-1", rows[5]["time"], modulus - 1),
        check_equal("next beat wraps to zero", rows[6]["time"], 0),
        check_equal("no due after wrap while unacked", rows[6]["due"], 0),
        check_equal("notify survives wrap", rows[6]["notify"], 1),
    ]
    return checks


def check_full_lap(rows: list[dict[str, int]], width: int) -> list[Check]:
    modulus = 1 << width
    second_target_beat = modulus + 3
    return [
        check_equal("first due is offset 3", due_indices(rows), [3]),
        check_equal("second target match one lap later does not pulse",
                    rows[second_target_beat]["due"], 0),
        check_equal("second target beat has wrapped to same timestamp",
                    rows[second_target_beat]["time"], (250 % modulus + 3) % modulus),
        check_equal("notify stays latched for the whole lap",
                    all(row["notify"] == 1 for row in rows[3:]), True),
        check_equal("event tag remains one",
                    all(row["event_id"] == 1 for row in rows[4:]), True),
    ]


def check_critical_accepted(rows: list[dict[str, int]], width: int) -> list[Check]:
    half_turn = 1 << (width - 1)
    return [
        check_equal("maximum inside-half distance is accepted",
                    rows[0]["status"], ScheduleStatus.ACCEPTED_FUTURE),
        check_equal("request distance equals half-turn minus one",
                    rows[0]["distance_sched"], half_turn - 1),
        check_equal("due occurs on the final critical beat", rows[-1]["due"], 1),
        check_equal("only one due pulse", due_indices(rows), [half_turn - 1]),
    ]


def check_critical_rejected(rows: list[dict[str, int]], width: int) -> list[Check]:
    half_turn = 1 << (width - 1)
    return [
        check_equal("exact half-turn gets distinct reject status",
                    rows[0]["status"], ScheduleStatus.REJECT_AT_HALF_TURN),
        check_equal("schedule accepted output is low", rows[0]["sch_ok"], 0),
        check_equal("schedule rejected output is high", rows[0]["sch_rej"], 1),
        check_equal("no due after reaching the ambiguous distance",
                    sum(row["due"] for row in rows), 0),
        check_equal("controller remains EMPTY",
                    all(row["state"] == ReminderState.EMPTY for row in rows), True),
        check_equal("final timestamp is exactly the half-turn distance",
                    rows[-1]["time"], half_turn),
    ]


def check_race(rows: list[dict[str, int]], width: int) -> list[Check]:
    del width
    return [
        check_equal("first reminder due at beat 3", rows[3]["due"], 1),
        check_equal("first new item ID is 1", rows[3]["new_id"], 1),
        check_equal("ack high on the ARMED due beat is not an acknowledgement",
                    rows[3]["ack_ok"], 0),
        check_equal("no old item ID is acknowledged on the due beat",
                    rows[3]["ack_id"], 0),
        check_equal("race beat acknowledges old NOTIFIED item", rows[5]["ack_ok"], 1),
        check_equal("old acknowledged ID is 1", rows[5]["ack_id"], 1),
        check_equal("race beat accepts immediate new request",
                    rows[5]["status"], ScheduleStatus.ACCEPTED_IMMEDIATE),
        check_equal("race beat produces new due", rows[5]["due"], 1),
        check_equal("new item ID is 2 on race beat", rows[5]["new_id"], 2),
        check_equal("registered ID on race beat still identifies old item",
                    rows[5]["event_id"], 1),
        check_equal("new item remains NOTIFIED next beat", rows[6]["state"],
                    ReminderState.NOTIFIED),
        check_equal("registered ID advances to new item", rows[6]["event_id"], 2),
        check_equal("later ack acknowledges new item ID 2", rows[7]["ack_id"], 2),
        check_equal("controller is EMPTY after final ack", rows[8]["state"],
                    ReminderState.EMPTY),
        check_equal("notify deasserts after final ack", rows[8]["notify"], 0),
    ]


def check_consecutive(rows: list[dict[str, int]], width: int) -> list[Check]:
    del width
    return [
        check_equal("three due pulses at expected beats", due_indices(rows), [2, 5, 7]),
        check_equal("new IDs are 1, 2, 3",
                    [rows[index]["new_id"] for index in (2, 5, 7)], [1, 2, 3]),
        check_equal("ack accepted on handoff/clear beats",
                    [rows[index]["ack_ok"] for index in (3, 6, 8)], [1, 1, 1]),
        check_equal("ack IDs are 1, 2, 3",
                    [rows[index]["ack_id"] for index in (3, 6, 8)], [1, 2, 3]),
        check_equal("final idle state is EMPTY", rows[-1]["state"],
                    ReminderState.EMPTY),
        check_equal("final idle notify is low", rows[-1]["notify"], 0),
    ]


def run_scenario(
    name: str,
    width: int,
    description: str,
    cycles: list[dict[str, int]],
    check_fn: Callable[[list[dict[str, int]], int], list[Check]],
) -> ScenarioResult:
    pyrtl.reset_working_block()
    ports = build_wrap_reminder(width=width, event_id_width=4, prefix=f"wr_{name}")
    sim = pyrtl.Simulation()
    input_values = {
        ports.timestamp.name: [cycle["time"] for cycle in cycles],
        ports.schedule.name: [cycle["schedule"] for cycle in cycles],
        ports.schedule_target.name: [cycle["target"] for cycle in cycles],
        ports.acknowledge.name: [cycle["ack"] for cycle in cycles],
    }
    sim.step_multiple(input_values)
    trace = sim.tracer.trace

    rows: list[dict[str, int]] = []
    for index in range(len(cycles)):
        row: dict[str, int] = {"cycle": index}
        for short_name, wire_role in ROW_COLUMNS:
            if wire_role is None:
                continue
            wire = getattr(ports, wire_role)
            row[short_name] = trace[wire.name][index]
        rows.append(row)

    checks = check_fn(rows, width)
    return ScenarioResult(name, width, description, cycles, rows, ports, sim, checks)


def write_csv(result: ScenarioResult) -> Path:
    path = OUTPUT_DIR / f"{result.name}_cycles.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=[name for name, _ in ROW_COLUMNS])
        writer.writeheader()
        writer.writerows(result.rows)
    return path


def write_vcd(result: ScenarioResult) -> Path:
    path = OUTPUT_DIR / f"{result.name}.vcd"
    with path.open("w", encoding="utf-8") as handle:
        result.sim.tracer.print_vcd(handle)
    return path


def write_ascii(result: ScenarioResult) -> Path:
    os.environ.setdefault("PYRTL_RENDERER", "ascii")
    path = OUTPUT_DIR / f"{result.name}_ascii.txt"
    trace_list = [
        result.ports.timestamp.name,
        result.ports.schedule.name,
        result.ports.schedule_target.name,
        result.ports.acknowledge.name,
        result.ports.state_out.name,
        result.ports.target_out.name,
        result.ports.schedule_status.name,
        result.ports.notify.name,
        result.ports.due.name,
        result.ports.acknowledge_accepted.name,
        result.ports.event_id.name,
        result.ports.new_event_id.name,
        result.ports.acknowledged_event_id.name,
    ]
    renderer = WaveRenderer(AsciiRendererConstants())
    buffer = io.StringIO()
    result.sim.tracer.render_trace(
        trace_list=trace_list,
        file=buffer,
        renderer=renderer,
        repr_func=str,
    )
    path.write_text(buffer.getvalue(), encoding="utf-8")
    return path


def format_cell(column: str, value: int) -> str:
    if column == "state":
        return f"{value}:{ReminderState(value).name}"
    if column == "status":
        return f"{value}:{ScheduleStatus(value).name}"
    return str(value)


def selected_indices(row_count: int) -> list[int]:
    if row_count <= 24:
        return list(range(row_count))
    return sorted(set(list(range(8)) + list(range(row_count - 8, row_count))))


def markdown_table(rows: list[dict[str, int]], columns: list[str]) -> str:
    indices = selected_indices(len(rows))
    header = "| beat | " + " | ".join(columns) + " |"
    separator = "| --- | " + " | ".join("---" for _ in columns) + " |"
    lines = [header, separator]
    for index in indices:
        row = rows[index]
        values = [format_cell(column, row[column]) for column in columns]
        lines.append(f"| {index} | " + " | ".join(values) + " |")
    if len(indices) < len(rows):
        omitted = len(rows) - len(indices)
        lines.append(f"| … | {omitted} intermediate beats omitted; see CSV/VCD |")
    return "\n".join(lines)


def key_indices(result: ScenarioResult) -> list[int]:
    n = len(result.rows)
    if result.name.startswith("board_wrap"):
        return [0, 3, 4, 5, 6, n - 1]
    if result.name.startswith("full_lap"):
        return [0, 3, 4, 5, 6, n - 4, n - 1]
    if result.name.startswith("critical_accepted"):
        return [0, 1, n - 2, n - 1]
    if result.name.startswith("critical_rejected"):
        return [0, 1, n - 2, n - 1]
    if result.name.startswith("race"):
        return [0, 3, 5, 6, 7, 8]
    if result.name.startswith("consecutive"):
        return [0, 2, 3, 5, 6, 7, 8, 9]
    return list(range(min(n, 12)))


def write_key_beats(results: list[ScenarioResult]) -> Path:
    path = OUTPUT_DIR / "key_beats.csv"
    fieldnames = ["width", "scenario", "beat", "time", "state", "status",
                  "schedule", "target_in", "ack", "due", "notify", "ack_ok",
                  "new_id", "ack_id"]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for result in results:
            for index in key_indices(result):
                row = result.rows[index]
                writer.writerow({
                    "width": result.width,
                    "scenario": result.name,
                    "beat": index,
                    **{key: row[key] for key in fieldnames[3:]},
                })
    return path


def build_report(results: list[ScenarioResult], artifact_paths: dict[str, dict[str, Path]]) -> Path:
    lines: list[str] = [
        "# Wrap-Safe Reminder Waveform Report",
        "",
        "All traces are generated by PyRTL from the synthesizable module in",
        "`pyrtl/rtllib/wrap_reminder.py`.  Beat numbers are simulation cycles;",
        "each input row is sampled at the active clock edge and the displayed",
        "outputs are the values after combinational propagation for that beat.",
        "",
        "## Encoding",
        "",
        "- `state`: `0:EMPTY`, `1:ARMED`, `2:NOTIFIED`.  The trace row at a due beat",
        "  still shows the pre-edge state; `notify` already includes the combinational",
        "  same-beat match.",
        "- `status`: `0:NO_REQUEST`, `1:ACCEPTED_FUTURE`, `2:ACCEPTED_IMMEDIATE`,",
        "  `3:REJECT_AT_HALF_TURN`, `4:REJECT_BEYOND_HALF_TURN`.",
        "- `distance_sched = (schedule_target - timestamp) mod 2**width`.",
        "- `new_id` is the identifier of the item produced on a `due` beat;",
        "  `ack_id` is the identifier of the old `NOTIFIED` item accepted by `ack`.",
        "",
        "## Cross-Width Comparison",
        "",
        "| Width | Board-like base → target | Schedule distance | Due beat | Rollover beat | Race ack/new IDs |",
        "| --- | --- | --- | --- | --- | --- |",
    ]

    by_name = {(result.name, result.width): result for result in results}
    for width in (4, 8):
        board = by_name[(f"board_wrap_w{width}", width)]
        race = by_name[(f"race_w{width}", width)]
        modulus = 1 << width
        rollover_beat = next(row["cycle"] for row in board.rows if row["time"] == 0)
        lines.append(
            f"| {width} | {board.rows[0]['time']} → {board.rows[0]['target_in']} "
            f"(mod {modulus}) | {board.rows[0]['distance_sched']} | "
            f"{due_indices(board.rows)} | {rollover_beat} "
            f"(time {board.rows[rollover_beat - 1]['time']} → 0) | "
            f"ack {race.rows[5]['ack_id']} / new {race.rows[5]['new_id']} |"
        )

    lines.extend([
        "",
        "The W=4 run uses `250 mod 16 = 10` and `253 mod 16 = 13`, so its beat",
        "sequence is the same modulo-width behavior as the W=8 board case.  The",
        "critical distances are `half_turn - 1` (largest accepted) and",
        "`half_turn` (distinct ambiguous rejection).",
        "",
        "## Scenario Results",
    ])

    for result in results:
        paths = artifact_paths[result.name]
        failed = [check for check in result.checks if not check.ok]
        status = "PASS" if not failed else "FAIL"
        lines.extend([
            "",
            f"### {result.name} — W={result.width} — {status}",
            "",
            result.description,
            "",
            f"- CSV: [`{paths['csv'].name}`]({paths['csv'].name})",
            f"- VCD: [`{paths['vcd'].name}`]({paths['vcd'].name})",
            f"- ASCII waveform: [`{paths['ascii'].name}`]({paths['ascii'].name})",
            "",
            "Checks:",
        ])
        for check in result.checks:
            mark = "PASS" if check.ok else "FAIL"
            detail = f" — {check.detail}" if check.detail and not check.ok else ""
            lines.append(f"- `{mark}` {check.label}{detail}")
        lines.extend([
            "",
            "Key beat table:",
            "",
            markdown_table(
                result.rows,
                ["time", "state", "schedule", "target_in", "ack", "status",
                 "due", "notify", "ack_ok", "new_id", "ack_id"],
            ),
            "",
        ])

    report_path = OUTPUT_DIR / "waveform_report.md"
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    specifications: list[tuple[str, int, str, list[dict[str, int]], Callable]] = []

    for width in (4, 8):
        specifications.extend([
            (
                f"board_wrap_w{width}",
                width,
                "Board-like scheduling at the 250 residue, target three ticks later; "
                "the trace crosses rollover while the reminder remains unacked.",
                board_wrap_cycles(width),
                check_board,
            ),
            (
                f"full_lap_w{width}",
                width,
                "Run through one full counter period to prove the latched notification "
                "does not create a second event at the next target match.",
                full_lap_cycles(width),
                check_full_lap,
            ),
            (
                f"critical_accepted_w{width}",
                width,
                "Largest unambiguously forward distance, half-turn minus one; the "
                "same-cycle equality comparison fires on the final beat.",
                critical_accepted_cycles(width),
                check_critical_accepted,
            ),
            (
                f"critical_rejected_w{width}",
                width,
                "Exact half-turn distance is ambiguous and receives status "
                "REJECT_AT_HALF_TURN without storing a reminder.",
                critical_rejected_cycles(width),
                check_critical_rejected,
            ),
            (
                f"race_w{width}",
                width,
                "An ack is high on the first ARMED due beat and is ignored; on beat 5 "
                "the ack for item 1 coincides with immediate item 2.  The shared beat "
                "reports ack ID 1 and new due ID 2.",
                race_cycles(),
                check_race,
            ),
            (
                f"consecutive_ack_w{width}",
                width,
                "Three ordinary forward reminders with consecutive acknowledgements "
                "and ack/schedule handoff beats.",
                consecutive_ack_cycles(width),
                check_consecutive,
            ),
        ])

    results: list[ScenarioResult] = []
    artifact_paths: dict[str, dict[str, Path]] = {}
    failed_checks = 0
    for name, width, description, cycles, check_fn in specifications:
        result = run_scenario(name, width, description, cycles, check_fn)
        paths = {
            "csv": write_csv(result),
            "vcd": write_vcd(result),
            "ascii": write_ascii(result),
        }
        artifact_paths[name] = paths
        results.append(result)
        failed_checks += sum(not check.ok for check in result.checks)
        print(
            f"{name:28s} cycles={len(result.rows):3d} "
            f"checks={sum(check.ok for check in result.checks)}/{len(result.checks)} "
            f"due={due_indices(result.rows)}"
        )

    key_beats_path = write_key_beats(results)
    report_path = build_report(results, artifact_paths)
    print(f"Wrote {report_path}")
    print(f"Wrote {key_beats_path}")
    if failed_checks:
        print(f"FAILED: {failed_checks} waveform check(s)")
        return 1
    print("All waveform checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
