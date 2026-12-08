# /// script
# requires-python = ">=3.10"
# dependencies = ["pydantic>=2.11.1"]
# ///
"""Run the list-exercise contract comparison end to end.

Usage::

    python run_checks.py --repl E:/path/to/lean-interact-repl

The script builds a tiny Lake project per patch, uses a long-lived Lean REPL
for declaration extraction and old-caller replay, and records a JSON report
alongside a human-readable summary.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from contract_check.project_scaffold import ExerciseLayout, materialize_project
from contract_check.runner import ContractChecker, PatchReport
from contract_check.signature_diff import ContractChange
from contract_check.timing import benchmark


def _default_repl() -> Path:
    return Path(r"E:\GSB\lowlevel-formal-20261209\tools\lean-interact-repl")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repl", type=Path, default=_default_repl(), help="Path to a prebuilt Lean REPL checkout.")
    parser.add_argument("--workdir", type=Path, default=ROOT / ".work", help="Working directory for Lake projects.")
    parser.add_argument("--report", type=Path, default=ROOT / "report.json", help="JSON evidence report path.")
    return parser.parse_args()


def _change_to_dict(changes: dict[str, list[ContractChange]]) -> dict[str, list[dict[str, str]]]:
    return {
        name: [asdict(change) for change in change_list]
        for name, change_list in changes.items()
    }


def print_report(reports: list[PatchReport]) -> None:
    headers = ("patch", "module", "positional", "named", "verdict")
    rows = [
        (
            report.patch_name,
            "ok" if report.module_compiles else "FAIL",
            "ok" if report.caller_check.ok else "FAIL",
            "ok" if report.named_caller_check.ok else "FAIL",
            report.verdict,
        )
        for report in reports
    ]
    widths = [max(len(row[i]) for row in [headers, *rows]) for i in range(len(headers))]
    print("  ".join(headers[i].ljust(widths[i]) for i in range(len(headers))))
    print("  ".join("-" * widths[i] for i in range(len(headers))))
    for row in rows:
        print("  ".join(row[i].ljust(widths[i]) for i in range(len(headers))))
    print()
    for report in reports:
        print(f"[{report.verdict}] {report.patch_name}")
        print(f"  rationale : {report.rationale}")
        for name, changes in report.contract_changes.items():
            if changes:
                print(f"  {name}:")
                for change in changes:
                    print(f"    - {change.category}: {change.detail}")
        if report.caller_check.errors:
            print("  first positional-caller error:")
            print("    " + report.caller_check.errors[0].replace("\n", "\n    ")[:400])
        if report.named_caller_check.errors:
            print("  first named-caller error:")
            print("    " + report.named_caller_check.errors[0].replace("\n", "\n    ")[:300])
        print(
            f"  import load: {report.module_load_s:.2f}s | "
            f"positional: {report.caller_check.elapsed_s:.2f}s | named: {report.named_caller_check.elapsed_s:.2f}s"
        )
        print()


def main() -> int:
    args = parse_args()
    layout = ExerciseLayout(root=ROOT)

    checker = ContractChecker(
        repl_path=args.repl,
        workdir=args.workdir,
        baseline_source=layout.baseline,
        caller_source=layout.callers.read_text(encoding="utf-8"),
        named_caller_source=layout.named_callers.read_text(encoding="utf-8"),
    )

    reports: list[PatchReport] = []
    for patch_file in layout.patch_files():
        print(f"== checking {patch_file.name} ==", flush=True)
        reports.append(checker.evaluate_patch(patch_file))

    print_report(reports)

    baseline_project = materialize_project(args.workdir / "_baseline_timing", layout.baseline)
    timing = benchmark(args.repl, baseline_project)
    print("Batch timing (6 declarations):")
    print(f"  reused imported environment : {timing.reused_environment_s:.3f}s")
    print(f"  fresh REPL per declaration   : {timing.fresh_sessions_s:.3f}s")
    print(f"  speedup                      : {timing.fresh_sessions_s / max(timing.reused_environment_s, 1e-9):.1f}x")

    payload = {
        "toolchain": "Lean v4.33.1 via LeanInteract + local REPL",
        "reports": [
            {
                "patch_name": report.patch_name,
                "module_compiles": report.module_compiles,
                "verdict": report.verdict,
                "rationale": report.rationale,
                "contract_changes": _change_to_dict(report.contract_changes),
                "missing_declarations": report.missing_declarations,
                "extra_declarations": report.extra_declarations,
                "positional_callers_ok": report.caller_check.ok,
                "positional_caller_errors": report.caller_check.errors,
                "named_callers_ok": report.named_caller_check.ok,
                "named_caller_errors": report.named_caller_check.errors,
                "import_load_s": report.module_load_s,
                "positional_caller_check_s": report.caller_check.elapsed_s,
                "named_caller_check_s": report.named_caller_check.elapsed_s,
            }
            for report in reports
        ],
        "timing": asdict(timing),
    }
    args.report.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nJSON evidence written to {args.report}")

    expected = {
        "01_rename_Basic.lean": "EQUIVALENT",
        "02_strengthen_hypothesis_Basic.lean": "WEAKENED",
        "03_swap_implicits_Basic.lean": "WEAKENED",
        "04_valid_proof_Basic.lean": "EQUIVALENT",
        "05_default_value_change_Basic.lean": "WEAKENED",
    }
    failed = [report.patch_name for report in reports if report.verdict != expected[report.patch_name]]
    if failed:
        print(f"UNEXPECTED VERDICTS: {failed}")
        return 1
    print("All patch verdicts match the expected contract outcomes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

