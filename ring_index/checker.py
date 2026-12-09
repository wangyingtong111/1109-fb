"""Orchestrate the 160-case local ring-index check.

Acceptance properties implemented here:

* exactly 160 independent ``(size, adjacent-boundary)`` branches are run;
* the Lean kernel certifies the universal theorem and edge corollaries, and
  the real Lean evaluator computes all 160 records;
* a dependency-free Python model independently computes the same records and
  the two engines must agree;
* the missing-premise candidate stays explicitly ``UNPROVEN``;
* wall time stays under 12 seconds and peak Python memory attributed to the
  new result-record phase stays under 16 MiB;
* every branch is evaluated from its own inputs and the order-shuffle audit
  proves no size branch inherits another size's success status.
"""

from __future__ import annotations

import json
import random
import time
import tracemalloc
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from . import lean_backend
from .cases import (
    CASE_COUNT,
    REQUIRED_TAGS,
    coverage_summary,
    generate_cases,
)
from .model import evaluate_case, exhaustive_sweep

TIME_LIMIT_S = 12.0
RECORD_MEMORY_LIMIT_BYTES = 16 * 1024 * 1024
REPORT_PATH = Path(__file__).resolve().parents[1] / "ring_index_report.json"


@dataclass(frozen=True, slots=True)
class CaseRecord:
    cid: str
    family: str
    n: int
    i: int
    d: int
    tags: tuple[str, ...]
    python_fwd: int
    python_back: int
    python_naive: int
    lean_fwd: int
    lean_back: int
    lean_naive: int
    lean_roundtrip_ok: bool
    engines_agree: bool
    naive_sticks_at_zero: bool
    branch_status: str


class ResultLedger:
    """Append-only per-branch record store; one record per case id."""

    def __init__(self) -> None:
        self.records: list[CaseRecord] = []
        self._by_cid: dict[str, CaseRecord] = {}

    def add(self, record: CaseRecord) -> None:
        if record.cid in self._by_cid:
            raise AssertionError(f"duplicate branch record for {record.cid}")
        self.records.append(record)
        self._by_cid[record.cid] = record

    def status_for(self, cid: str) -> str:
        return self._by_cid[cid].branch_status

    def payload_bytes(self) -> int:
        return sum(
            len(json.dumps(asdict(record), sort_keys=True, ensure_ascii=False))
            for record in self.records
        )


@dataclass
class CheckReport:
    ok: bool
    case_count: int
    passed: int = 0
    failed_cids: list[str] = field(default_factory=list)
    coverage: dict[str, int] = field(default_factory=dict)
    proof_gate: dict[str, Any] = field(default_factory=dict)
    candidate: dict[str, Any] = field(default_factory=dict)
    timings_s: dict[str, float] = field(default_factory=dict)
    budgets: dict[str, Any] = field(default_factory=dict)
    memory: dict[str, Any] = field(default_factory=dict)
    independence_audit: dict[str, Any] = field(default_factory=dict)
    exhaustive_sweep_cases: int = 0
    records: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def write_json(self, path: Path = REPORT_PATH) -> Path:
        path.write_text(
            json.dumps(self.to_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return path

    def summary_lines(self) -> list[str]:
        lines = [
            f"ring-index check: {'PASS' if self.ok else 'FAIL'}",
            f"  cases={self.case_count} passed={self.passed} failed={len(self.failed_cids)}",
            f"  elapsed={self.timings_s.get('total_s', 0):.3f}s "
            f"(limit {TIME_LIMIT_S:.0f}s)",
            f"  peak_record_phase={self.memory.get('peak_traced_bytes', 0) / 1024:.1f} KiB "
            f"(limit {RECORD_MEMORY_LIMIT_BYTES // 1024 // 1024} MiB)",
            f"  lean calls={self.timings_s.get('lean_calls_s', 0):.3f}s "
            f"build={self.timings_s.get('lean_build_s', 0):.3f}s "
            f"axioms={self.timings_s.get('lean_axiom_s', 0):.3f}s "
            f"driver={self.timings_s.get('lean_driver_s', 0):.3f}s",
            f"  candidate={self.candidate.get('status', 'UNKNOWN')} "
            f"({self.candidate.get('id', '-')})",
            f"  exhaustive small-ring triples={self.exhaustive_sweep_cases}",
            f"  independence audit={self.independence_audit.get('verdict', 'UNKNOWN')}",
        ]
        missing_tags = [tag for tag in REQUIRED_TAGS if self.coverage.get(tag, 0) == 0]
        lines.append(f"  required edge coverage missing={missing_tags or 'none'}")
        if self.failed_cids:
            lines.append(f"  failed cids: {', '.join(self.failed_cids[:10])}")
        for error in self.errors:
            lines.append(f"  ERROR: {error}")
        return lines


def _independence_audit(cases, lean_records, ledger: ResultLedger) -> dict[str, Any]:
    """Re-evaluate branches in shuffled and reversed orders.

    Each status is recomputed from the case's own inputs and compared with
    the ledger record. A shared cache keyed only by size could leak one
    size's success into another branch; pure per-case evaluation makes the
    audit order-independent.
    """
    rng = random.Random(13020261210)
    shuffled = list(cases)
    rng.shuffle(shuffled)

    def status_for(case) -> str:
        py = evaluate_case(case)
        lr = lean_records[case.cid]
        agree = (
            py.fwd == lr.fwd
            and py.back == lr.back
            and py.naive == lr.naive
            and py.roundtrip_ok == lr.roundtrip_ok
        )
        return "PASS" if (py.roundtrip_ok and lr.roundtrip_ok and agree) else "FAIL"

    audits = {}
    for label, sequence in (("shuffled", shuffled), ("reversed", list(reversed(cases)))):
        mismatches = []
        for case in sequence:
            recomputed = status_for(case)
            if recomputed != ledger.status_for(case.cid):
                mismatches.append(case.cid)
        audits[label] = {"branches": len(sequence), "status_mismatches": mismatches}

    size_families: dict[int, set[str]] = {}
    for record in ledger.records:
        size_families.setdefault(record.n, set()).add(record.branch_status)
    mixed_sizes = sorted(n for n, statuses in size_families.items() if len(statuses) > 1)

    clean = all(not audit["status_mismatches"] for audit in audits.values())
    return {
        "verdict": "INDEPENDENT" if clean else "ORDER_DEPENDENT",
        "orders": audits,
        "sizes_with_mixed_family_status": mixed_sizes,
        "per_size_branch_count": {str(n): len([r for r in ledger.records if r.n == n])
                                  for n in sorted(size_families)},
    }


def run_checks(*, write_report: bool = True) -> CheckReport:
    started = time.perf_counter()
    report = CheckReport(ok=False, case_count=CASE_COUNT)

    try:
        build_timings = lean_backend.build_certified_modules()
        axiom_report = lean_backend.check_axioms()
        cases = generate_cases()
        lean_records, driver_elapsed, _driver_output = lean_backend.run_lean_cases(cases)
    except Exception as exc:  # surface as a structured failed report
        report.errors.append(f"{type(exc).__name__}: {exc}")
        report.timings_s["total_s"] = time.perf_counter() - started
        report.ok = False
        if write_report:
            report.write_json()
        return report

    report.proof_gate = {
        "certified_theorems": axiom_report["certified"],
        "axioms": axiom_report["axioms"],
    }
    report.candidate = axiom_report["candidate"]
    report.coverage = coverage_summary(cases)
    report.timings_s.update(build_timings)
    report.timings_s["lean_axiom_s"] = axiom_report["elapsed_s"]
    report.timings_s["lean_driver_s"] = driver_elapsed
    report.timings_s["lean_build_s"] = (
        build_timings["build_ring_index_s"] + build_timings["build_ring_candidate_s"]
    )
    report.timings_s["lean_calls_s"] = (
        report.timings_s["lean_build_s"]
        + axiom_report["elapsed_s"]
        + driver_elapsed
    )

    tracemalloc.start(25)
    ledger = ResultLedger()
    for case in cases:
        py = evaluate_case(case)
        lr = lean_records[case.cid]
        engines_agree = (
            py.fwd == lr.fwd
            and py.back == lr.back
            and py.naive == lr.naive
            and py.roundtrip_ok == lr.roundtrip_ok
        )
        branch_ok = py.roundtrip_ok and lr.roundtrip_ok and engines_agree
        record = CaseRecord(
            cid=case.cid,
            family=case.family,
            n=case.n,
            i=case.i,
            d=case.d,
            tags=case.tags,
            python_fwd=py.fwd,
            python_back=py.back,
            python_naive=py.naive,
            lean_fwd=lr.fwd,
            lean_back=lr.back,
            lean_naive=lr.naive,
            lean_roundtrip_ok=lr.roundtrip_ok,
            engines_agree=engines_agree,
            naive_sticks_at_zero=(py.naive == 0 and py.naive != case.i and case.i != 0),
            branch_status="PASS" if branch_ok else "FAIL",
        )
        ledger.add(record)
    _current, peak_traced = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    report.memory = {
        "peak_traced_bytes": peak_traced,
        "record_payload_bytes": ledger.payload_bytes(),
        "limit_bytes": RECORD_MEMORY_LIMIT_BYTES,
    }
    report.records = [asdict(record) for record in ledger.records]
    report.passed = sum(1 for record in ledger.records if record.branch_status == "PASS")
    report.failed_cids = [
        record.cid for record in ledger.records if record.branch_status != "PASS"
    ]

    report.exhaustive_sweep_cases = exhaustive_sweep(max_n=8)
    report.independence_audit = _independence_audit(cases, lean_records, ledger)

    total_elapsed = time.perf_counter() - started
    report.timings_s["total_s"] = total_elapsed
    report.budgets = {
        "time_limit_s": TIME_LIMIT_S,
        "time_ok": total_elapsed < TIME_LIMIT_S,
        "memory_limit_mib": RECORD_MEMORY_LIMIT_BYTES / (1024 * 1024),
        "memory_ok": peak_traced < RECORD_MEMORY_LIMIT_BYTES,
    }

    coverage_ok = all(report.coverage.get(tag, 0) > 0 for tag in REQUIRED_TAGS)
    proof_ok = all(axiom_report["certified"].values())
    candidate_ok = axiom_report["candidate"]["status"] == "UNPROVEN"
    independence_ok = report.independence_audit["verdict"] == "INDEPENDENT"
    report.ok = (
        len(cases) == CASE_COUNT
        and report.passed == CASE_COUNT
        and not report.failed_cids
        and coverage_ok
        and proof_ok
        and candidate_ok
        and independence_ok
        and report.budgets["time_ok"]
        and report.budgets["memory_ok"]
        and not report.errors
    )

    if write_report:
        report.write_json()
    return report


def main(argv: list[str] | None = None) -> int:
    report = run_checks()
    for line in report.summary_lines():
        print(line)
    print(f"report written to {REPORT_PATH}")
    return 0 if report.ok else 1
