"""
Course entry point for the "remove the first occurrence" exercise.

It uses Pantograph (Lean 4) to re-check the public results for every target
value:

* the general statements compiled as real theorems (no `sorry`);
* the membership query ("was the target found?");
* the exact surviving order of the remaining records.

It also runs a bounded batch (at most 200 short targets) against an
independent Python reference model. Valid evaluations and rejection reports
are produced locally and deterministically, so the conclusions survive in a
clean session.
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from pantograph.message import Severity
from pantograph.server import Server


HERE = Path(__file__).resolve().parent
LEAN_FILE = HERE / "RemoveFirst.lean"
REPORT_FILE = HERE / "verification-report.json"

# Concrete evaluations that must hold by computation. The exercise requires
# the zero target, repeated targets, a missing target and the empty list.
EVALUATIONS = [
    ([1, 0, 0, 2], 0, [1, 0, 2]),
    ([5, 5, 5], 5, [5, 5]),
    ([1, 2, 3], 7, [1, 2, 3]),
    ([], 0, []),
    ([0, 1, 0], 0, [1, 0]),
    ([2, 2, 1, 2], 2, [2, 1, 2]),
    ([3, 1, 4, 1, 5], 1, [3, 4, 1, 5]),
]

# Theorems whose statements encode the general contract. Each is compiled in
# RemoveFirst.lean and must contain no sorry / unsafe / unresolved goals.
CONTRACT_THEOREMS = [
    "removeFirst_of_not_mem",
    "length_removeFirst_of_mem",
    "removeFirst_comm",
    "mem_iff_length_removeFirst_lt",
    "removeFirst_eq_erase",
]


def reference_remove_first(xs: list[int], target: int) -> list[int]:
    """Independent specification: drop only the first equal element."""
    out = list(xs)
    for index, value in enumerate(out):
        if value == target:
            del out[index]
            break
    return out


@dataclass(frozen=True)
class CaseResult:
    source: list[int]
    target: int
    found: bool
    before: list[int]
    after: list[int]


def build_batch() -> list[CaseResult]:
    """At most 200 short targets, built deterministically without randomness."""
    cases: list[CaseResult] = []
    for xs, target, _ in EVALUATIONS:
        after = reference_remove_first(xs, target)
        cases.append(CaseResult(xs, target, after != xs, xs, after))

    # Deterministic sweep over short lists and small targets, capped at 200.
    for length in range(0, 7):
        for bits in range(2 ** length):
            xs = [(bits >> k) & 1 for k in range(length)]
            for target in (0, 1, 2):
                after = reference_remove_first(xs, target)
                cases.append(CaseResult(xs, target, after != xs, xs, after))
                if len(cases) >= 200:
                    return cases
    return cases


def lean_list(xs: list[int]) -> str:
    return "[" + ", ".join(map(str, xs)) + "]"


def check_theorems(server: Server) -> tuple[bool, list[str]]:
    source = LEAN_FILE.read_text(encoding="utf-8")
    errors: list[str] = []
    try:
        units = server.check_compile(source)
    except Exception as exc:  # Pantograph reports fatal errors as exceptions.
        return False, [f"pantograph rejected the file: {exc}"]

    for unit in units:
        for message in unit.messages:
            if message.severity == Severity.ERROR:
                errors.append(str(message))

    if errors:
        return False, errors

    # Reject any hole that Lean would otherwise accept silently.
    lowered = source.lower()
    if "sorry" in lowered or "admit" in lowered:
        return False, ["file contains a sorry/admit placeholder"]

    # Persist the definitions/theorems so they live in the environment.
    try:
        server.load_definitions(source)
    except Exception as exc:
        return False, [f"could not load definitions into environment: {exc}"]

    # Each contract theorem must now exist in the environment with a type.
    for name in CONTRACT_THEOREMS:
        try:
            info = server.env_inspect(name=name)
        except Exception as exc:
            errors.append(f"missing theorem in environment: {name} ({exc})")
            continue
        if "type" not in info or "pp" not in info["type"]:
            errors.append(f"missing theorem in environment: {name}")
    return (not errors), errors


def check_evaluations(server: Server) -> tuple[bool, list[dict]]:
    records: list[dict] = []
    ok = True
    for xs, target, expected in EVALUATIONS:
        proposition = (
            f"removeFirst {lean_list(xs)} {target} = {lean_list(expected)}"
        )
        try:
            units = server.check_compile(f"example : {proposition} := by decide")
            passed = all(
                message.severity != Severity.ERROR
                for unit in units
                for message in unit.messages
            )
        except Exception as exc:
            passed = False
            records.append({"error": str(exc)})
        ok = ok and passed
        records.append(
            {
                "proposition": proposition,
                "passed": passed,
                "found": expected != xs,
                "before": xs,
                "after": expected,
            }
        )
    return ok, records


def check_batch_contract(server: Server, batch: list[CaseResult]) -> dict:
    """
    Re-check every batch case in Lean. Length alone is insufficient: each
    proposition pins the full resulting list, and a second one pins the
    membership query.
    """
    accepted = 0
    rejected: list[dict] = []
    for case in batch:
        after_expr = f"removeFirst {lean_list(case.before)} {case.target}"
        order_prop = f"{after_expr} = {lean_list(case.after)}"
        found_prop = (
            f"({case.target} ∈ {lean_list(case.before)}) = {str(case.found).lower()}"
        )
        try:
            units = server.check_compile(
                f"example : {order_prop} ∧ {found_prop} := by decide"
            )
            passed = all(
                message.severity != Severity.ERROR
                for unit in units
                for message in unit.messages
            )
        except Exception as exc:
            passed = False
            rejected.append({"case": case.__dict__, "error": str(exc)})
            continue
        if passed:
            accepted += 1
        else:
            rejected.append({"case": case.__dict__, "error": "Lean rejected"})

    return {
        "total": len(batch),
        "accepted": accepted,
        "rejected": rejected,
        "all_accepted": accepted == len(batch),
    }


def main() -> int:
    started = time.perf_counter()
    server = Server(imports=["Init"])
    theorems_ok, theorem_errors = check_theorems(server)
    evaluations_ok, evaluation_records = check_evaluations(server)
    batch = build_batch()
    assert len(batch) <= 200
    batch_summary = check_batch_contract(server, batch)
    elapsed = time.perf_counter() - started

    report = {
        "lean_file": str(LEAN_FILE),
        "elapsed_seconds": round(elapsed, 3),
        "within_15_seconds": elapsed < 15.0,
        "theorems": {
            "names": CONTRACT_THEOREMS,
            "accepted": theorems_ok,
            "errors": theorem_errors,
        },
        "evaluations": {
            "accepted": evaluations_ok,
            "records": evaluation_records,
        },
        "batch": batch_summary,
        "reference_model": {
            "name": "reference_remove_first",
            "removes_only_first_occurrence": True,
            "missing_target_is_noop": True,
        },
    }
    report["accepted"] = (
        theorems_ok
        and evaluations_ok
        and batch_summary["all_accepted"]
        and report["within_15_seconds"]
    )

    REPORT_FILE.write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["accepted"] else 1


if __name__ == "__main__":
    sys.exit(main())
