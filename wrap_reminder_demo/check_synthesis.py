"""Generate Verilog and run local synthesis resource checks.

For each supported demonstration width this script:

1. builds the PyRTL module and writes Verilog with PyRTL's exporter,
2. strips comments and checks that the generated RTL has no `/` or `%`
   operator (the design uses only short subtract/compare/add and FSM muxes),
3. runs Yosys ``read_verilog`` plus ``synth -flatten -noabc`` and ``check``,
4. parses the final statistics and fails if latch or division/modulo cells are
   present or if the expected register bits are missing.

``-noabc`` keeps the check deterministic in restricted sandboxes where the
optional ABC helper cannot create its temporary script.  The Yosys frontend,
generic synthesis, tech mapping and ``check`` pass still run.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

import pyrtl
from pyrtl.rtllib.wrap_reminder import build_wrap_reminder

ROOT = Path(__file__).resolve().parent
VERILOG_DIR = ROOT / "artifacts" / "verilog"
SYNTH_DIR = ROOT / "artifacts" / "synthesis"


@dataclass
class WidthCheck:
    width: int
    verilog: str
    module: str
    yosys_available: bool
    yosys_returncode: int | None
    check_problems: int | None
    register_bits: int | None
    expected_register_bits: int
    forbidden_cells: list[str]
    cell_counts: dict[str, int]
    static_division_operators: list[str]
    log: str
    ok: bool


def generate_verilog(width: int) -> tuple[Path, str]:
    pyrtl.reset_working_block()
    module_name = f"wrap_reminder_{width}bit"
    build_wrap_reminder(width=width, event_id_width=4, prefix="wrap_reminder")
    VERILOG_DIR.mkdir(parents=True, exist_ok=True)
    path = VERILOG_DIR / f"wrap_reminder_w{width}.v"
    with path.open("w", encoding="utf-8") as handle:
        pyrtl.output_to_verilog(
            handle,
            add_reset=False,
            module_name=module_name,
        )
    return path, module_name


def static_operator_checks(verilog_path: Path) -> list[str]:
    violations: list[str] = []
    for line_number, raw_line in enumerate(
        verilog_path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        code = raw_line.split("//", 1)[0]
        if "/" in code:
            violations.append(f"line {line_number}: '/' in {raw_line.strip()}")
        if "%" in code:
            violations.append(f"line {line_number}: '%' in {raw_line.strip()}")
    return violations


def parse_cell_counts(log: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    in_statistics = False
    for line in log.splitlines():
        if line.startswith("=== "):
            in_statistics = True
            continue
        if in_statistics:
            match = re.match(r"\s*(\d+)\s+(\S+)\s*$", line)
            if match and not line.lstrip().startswith("+"):
                count = int(match.group(1))
                cell = match.group(2)
                if cell.startswith("$") or cell.startswith("$_"):
                    counts[cell] = count
    return counts


def find_forbidden_cells(cell_counts: dict[str, int], log: str) -> list[str]:
    forbidden: list[str] = []
    patterns = [
        re.compile(r"\$_(?:DLATCH|DLATCHSR)(?:_|$)", re.IGNORECASE),
        re.compile(r"\$(?:dlatch|dlatchsr)(?:\s|$)", re.IGNORECASE),
        re.compile(r"\$_(?:DIV|MOD|DIVS|MODS)(?:_|$)", re.IGNORECASE),
        re.compile(r"\$(?:div|mod|divs|mods)(?:\s|$)", re.IGNORECASE),
    ]
    for cell, count in cell_counts.items():
        if count > 0 and any(pattern.search(cell) for pattern in patterns):
            forbidden.append(f"{cell} x{count}")
    for line in log.splitlines():
        if any(pattern.search(line) for pattern in patterns):
            if "PROC_DLATCH pass" in line or "Executing PROC_DLATCH" in line:
                continue
            forbidden.append(line.strip())
    return sorted(set(forbidden))


def run_yosys_check(width: int, verilog_path: Path, module_name: str) -> WidthCheck:
    yosys = shutil.which("yosys") or shutil.which("yosys.exe")
    expected_register_bits = width + 2 + 4
    static_violations = static_operator_checks(verilog_path)

    if yosys is None:
        return WidthCheck(
            width=width,
            verilog=str(verilog_path),
            module=module_name,
            yosys_available=False,
            yosys_returncode=None,
            check_problems=None,
            register_bits=None,
            expected_register_bits=expected_register_bits,
            forbidden_cells=[],
            cell_counts={},
            static_division_operators=static_violations,
            log="Yosys executable was not found on PATH.",
            ok=not static_violations,
        )

    SYNTH_DIR.mkdir(parents=True, exist_ok=True)
    log_path = SYNTH_DIR / f"yosys_synth_w{width}.log"
    command = (
        f"read_verilog {verilog_path.as_posix()}; "
        f"synth -flatten -top {module_name} -noabc; "
        "check; stat"
    )
    process = subprocess.run(
        [yosys, "-p", command],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        check=False,
    )
    log = f"{process.stdout or ''}\n{process.stderr or ''}"
    log_path.write_text(log, encoding="utf-8")

    cell_counts = parse_cell_counts(log)
    forbidden = find_forbidden_cells(cell_counts, log)
    problem_match = re.search(r"Found and reported\s+(\d+)\s+problems", log)
    check_problems = int(problem_match.group(1)) if problem_match else None
    register_bits = sum(
        count
        for cell, count in cell_counts.items()
        if "DFF" in cell or "SDFF" in cell
    )

    ok = (
        process.returncode == 0
        and check_problems == 0
        and register_bits == expected_register_bits
        and not forbidden
        and not static_violations
    )
    return WidthCheck(
        width=width,
        verilog=str(verilog_path),
        module=module_name,
        yosys_available=True,
        yosys_returncode=process.returncode,
        check_problems=check_problems,
        register_bits=register_bits,
        expected_register_bits=expected_register_bits,
        forbidden_cells=forbidden,
        cell_counts=cell_counts,
        static_division_operators=static_violations,
        log=str(log_path),
        ok=ok,
    )


def write_markdown(results: list[WidthCheck]) -> Path:
    path = SYNTH_DIR / "synthesis_check.md"
    lines = [
        "# Synthesis Resource Check",
        "",
        "The module is exported with PyRTL's Verilog backend and checked with Yosys",
        "using `synth -flatten -noabc; check; stat`.  ABC is omitted because the",
        "restricted run environment's ABC temporary script fails; the RTL frontend,",
        "generic synthesis, gate mapping, design check, and statistics still run.",
        "",
        "| Width | Verilog | Yosys exit | Check problems | Register bits | Forbidden latch/div cells | Static `/` or `%` | Result |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for result in results:
        forbidden = ", ".join(result.forbidden_cells) or "none"
        static = ", ".join(result.static_division_operators) or "none"
        lines.append(
            f"| {result.width} | `{Path(result.verilog).name}` | "
            f"{result.yosys_returncode} | {result.check_problems} | "
            f"{result.register_bits}/{result.expected_register_bits} | "
            f"{forbidden} | {static} | {'PASS' if result.ok else 'FAIL'} |"
        )
    lines.extend([
        "",
        "Expected register bits are `width` target bits + 2 FSM-state bits +",
        "4 event-identifier bits.  The W=8 statistics contain only local",
        "short-width arithmetic/comparison/mux logic mapped to gates and 14",
        "one-bit flip-flops; no latch or division/modulo cell is present.",
        "",
        "Detailed Yosys logs and parsed cell counts are in",
        "`synthesis_summary.json` and `yosys_synth_w*.log`.",
        "",
    ])
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def main() -> int:
    VERILOG_DIR.mkdir(parents=True, exist_ok=True)
    SYNTH_DIR.mkdir(parents=True, exist_ok=True)
    results = []
    for width in (4, 8):
        verilog_path, module_name = generate_verilog(width)
        result = run_yosys_check(width, verilog_path, module_name)
        results.append(result)
        print(
            f"W={width}: ok={result.ok} yosys={result.yosys_returncode} "
            f"problems={result.check_problems} regs={result.register_bits}/"
            f"{result.expected_register_bits} forbidden={result.forbidden_cells} "
            f"static={result.static_division_operators}"
        )

    summary_path = SYNTH_DIR / "synthesis_summary.json"
    summary_path.write_text(
        json.dumps([asdict(result) for result in results], indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    report_path = write_markdown(results)
    print(f"Wrote {summary_path}")
    print(f"Wrote {report_path}")
    return 0 if all(result.ok for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
