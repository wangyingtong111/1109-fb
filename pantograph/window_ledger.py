"""Indexed window facts with reusable Lean 4 zero proofs.

The module keeps three kinds of evidence separate:

* a nonnegative window whose integer total is zero yields memberwise zero facts
  bound to the original indices and duplicate positions;
* a signed window such as ``[6, -6]`` keeps its real total and the earliest
  member conflicting with an all-zero conclusion;
* an empty or incompletely observed range has an explicit boundary and never
  becomes evidence for an observed member.

The formal counterpart is packaged in
``pantograph/lean/WindowLedger.lean``.  Python records are deterministic and
can be rendered as Lean declarations that apply the general theorems in that
file.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional, Sequence

from .data import CompilationUnit
from .message import Severity

SPEC_PATH = Path(__file__).resolve().parent / "lean" / "WindowLedger.lean"
KNOWN_LEAN_EXECUTABLE = Path(
    r"F:\GSB\rt-1212\tools\lean\lean-4.33.1-windows\bin\lean.exe"
)
DEFAULT_LEAN_TIMEOUT_SECONDS = 30.0
ACCEPTANCE_LIMIT_SECONDS = 15.0
RECORD_LIMIT_BYTES = 12 * 1024 * 1024

CLOSED_ZERO = "closed_zero"
EMPTY_CLOSED = "empty_closed_zero"
CONFLICT = "conflict"
NONZERO_TOTAL = "nonzero_total"
CLOSED_ZERO_WITH_MISSING = "closed_zero_with_missing_ranges"
MIXED = "mixed"

EQUIVALENT_FACT = "equivalent_dependable_fact"
SAME_OUTPUT_DIFFERENT_BINDING = "same_output_different_binding"
DISTINCT_FACTS = "distinct_facts"
OVERLAPPING_CONFLICT = "overlapping_conflicting_observations"


class WindowLedgerError(ValueError):
    """Raised when a window record or verification request is invalid."""


class LeanVerificationError(RuntimeError):
    """Raised when the Lean kernel rejects generated window evidence."""


def _integer(value: int, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{field_name} must be an integer, got {type(value).__name__}")
    return value


@dataclass(frozen=True, slots=True)
class Member:
    """One observed value at its original zero-based index."""

    index: int
    value: int

    def __post_init__(self) -> None:
        _integer(self.index, "index")
        _integer(self.value, "value")
        if self.index < 0:
            raise WindowLedgerError("member index must be non-negative")

    def to_dict(self) -> dict[str, int]:
        return {"index": self.index, "value": self.value}


@dataclass(frozen=True, slots=True)
class MissingRange:
    """A half-open original-index range with no observation."""

    start: int
    stop: int
    reason: str = "missing_observation"

    def __post_init__(self) -> None:
        _integer(self.start, "start")
        _integer(self.stop, "stop")
        if self.start < 0 or self.stop < self.start:
            raise WindowLedgerError("missing range must satisfy 0 <= start <= stop")

    @property
    def length(self) -> int:
        return self.stop - self.start

    def to_dict(self) -> dict[str, Any]:
        return {"start": self.start, "stop": self.stop, "reason": self.reason}


@dataclass(frozen=True, slots=True)
class IntervalInput:
    """A complete contiguous subinterval ``[start, start + len(values))``."""

    interval_id: str
    start: int
    values: tuple[int, ...]
    label: str = ""

    def __post_init__(self) -> None:
        if not self.interval_id:
            raise WindowLedgerError("interval_id must be non-empty")
        _integer(self.start, "start")
        if self.start < 0:
            raise WindowLedgerError("interval start must be non-negative")
        values = tuple(self.values)
        for value in values:
            _integer(value, "value")
        object.__setattr__(self, "values", values)

    @classmethod
    def create(
        cls,
        interval_id: str,
        start: int,
        values: Sequence[int],
        label: str = "",
    ) -> "IntervalInput":
        return cls(
            interval_id=interval_id,
            start=_integer(start, "start"),
            values=tuple(_integer(value, "value") for value in values),
            label=label,
        )

    @property
    def stop(self) -> int:
        return self.start + len(self.values)

    def to_dict(self) -> dict[str, Any]:
        return {
            "interval_id": self.interval_id,
            "start": self.start,
            "stop": self.stop,
            "values": list(self.values),
            "label": self.label,
        }


@dataclass(frozen=True, slots=True)
class ScopeVerdict:
    """The evidence for one independent interval or contiguous run."""

    scope_id: str
    window_id: str
    label: str
    start: Optional[int]
    stop: Optional[int]
    members: tuple[Member, ...]
    total: int
    nonnegative: bool
    complete: bool
    status: str
    zero_members: tuple[Member, ...]
    first_conflict: Optional[Member]
    first_negative: Optional[Member]
    missing: tuple[MissingRange, ...] = ()

    @property
    def claim_id(self) -> str:
        return scope_claim_id(self)

    @property
    def is_empty(self) -> bool:
        return not self.members

    def to_dict(self) -> dict[str, Any]:
        return {
            "scope_id": self.scope_id,
            "window_id": self.window_id,
            "label": self.label,
            "start": self.start,
            "stop": self.stop,
            "members": [member.to_dict() for member in self.members],
            "total": self.total,
            "nonnegative": self.nonnegative,
            "complete": self.complete,
            "status": self.status,
            "zero_members": [member.to_dict() for member in self.zero_members],
            "first_conflict": self.first_conflict.to_dict()
            if self.first_conflict is not None
            else None,
            "first_negative": self.first_negative.to_dict()
            if self.first_negative is not None
            else None,
            "missing": [item.to_dict() for item in self.missing],
            "claim_id": self.claim_id,
        }


@dataclass(frozen=True, slots=True)
class ZeroMemberFact:
    """A reusable zero conclusion for one exact original member."""

    window_id: str
    scope_id: str
    index: int
    value: int
    claim_id: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_id": self.window_id,
            "scope_id": self.scope_id,
            "index": self.index,
            "value": self.value,
            "claim_id": self.claim_id,
        }


@dataclass(frozen=True, slots=True)
class ConflictFact:
    """The real local total and earliest conflict with all-zero."""

    window_id: str
    scope_id: str
    total: int
    first_conflict: Member
    first_negative: Optional[Member]
    claim_id: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_id": self.window_id,
            "scope_id": self.scope_id,
            "total": self.total,
            "first_conflict": self.first_conflict.to_dict(),
            "first_negative": self.first_negative.to_dict()
            if self.first_negative is not None
            else None,
            "claim_id": self.claim_id,
        }


@dataclass(frozen=True, slots=True)
class WindowInput:
    """An observation window in read order, with original indices attached."""

    window_id: str
    members: tuple[Member, ...]
    partition_id: str = "default"
    origin: int = 0
    missing: tuple[MissingRange, ...] = ()
    intervals: tuple[IntervalInput, ...] = ()

    def __post_init__(self) -> None:
        if not self.window_id:
            raise WindowLedgerError("window_id must be non-empty")
        _integer(self.origin, "origin")
        if self.origin < 0:
            raise WindowLedgerError("origin must be non-negative")

        members = tuple(self.members)
        indices = [member.index for member in members]
        if len(set(indices)) != len(indices):
            raise WindowLedgerError("original member indices must be unique")

        intervals = tuple(self.intervals)
        if intervals:
            interval_ids = [interval.interval_id for interval in intervals]
            if len(set(interval_ids)) != len(interval_ids):
                raise WindowLedgerError("interval ids must be unique within a window")
            derived: list[Member] = []
            seen: set[int] = set()
            for interval in intervals:
                for offset, value in enumerate(interval.values):
                    index = interval.start + offset
                    if index in seen:
                        raise WindowLedgerError(
                            "interval member indices must not overlap"
                        )
                    seen.add(index)
                    derived.append(Member(index=index, value=value))
            if members:
                if sorted(members, key=lambda item: item.index) != sorted(
                    derived, key=lambda item: item.index
                ):
                    raise WindowLedgerError(
                        "members must agree with the supplied interval partition"
                    )
            else:
                members = tuple(derived)

        missing = tuple(self.missing)
        ordered_missing = sorted(missing, key=lambda item: (item.start, item.stop))
        for previous, current in zip(ordered_missing, ordered_missing[1:]):
            if previous.stop > current.start:
                raise WindowLedgerError("missing ranges must not overlap")
        for member in members:
            for gap in missing:
                if gap.start <= member.index < gap.stop:
                    raise WindowLedgerError(
                        "an observed member cannot also be inside a missing range"
                    )

        object.__setattr__(self, "members", members)
        object.__setattr__(self, "intervals", intervals)
        object.__setattr__(self, "missing", missing)

    @classmethod
    def from_values(
        cls,
        window_id: str,
        values: Sequence[int],
        *,
        start: int = 0,
        partition_id: str = "default",
    ) -> "WindowInput":
        return cls(
            window_id=window_id,
            members=tuple(
                Member(index=start + offset, value=value)
                for offset, value in enumerate(values)
            ),
            partition_id=partition_id,
            origin=start,
        )

    @classmethod
    def from_slots(
        cls,
        window_id: str,
        slots: Sequence[Optional[int]],
        *,
        start: int = 0,
        partition_id: str = "default",
    ) -> "WindowInput":
        members: list[Member] = []
        missing: list[MissingRange] = []
        gap_start: Optional[int] = None
        for offset, slot in enumerate(slots):
            index = start + offset
            if slot is None:
                if gap_start is None:
                    gap_start = index
            else:
                if gap_start is not None:
                    missing.append(MissingRange(gap_start, index))
                    gap_start = None
                members.append(Member(index=index, value=slot))
        if gap_start is not None:
            missing.append(MissingRange(gap_start, start + len(slots)))
        return cls(
            window_id=window_id,
            members=tuple(members),
            partition_id=partition_id,
            origin=start,
            missing=tuple(missing),
        )

    @property
    def report_id(self) -> str:
        return f"{self.window_id}#{self.partition_id}"

    @property
    def canonical_members(self) -> tuple[Member, ...]:
        return tuple(sorted(self.members, key=lambda member: member.index))

    @property
    def read_order_indices(self) -> tuple[int, ...]:
        return tuple(member.index for member in self.members)

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_id": self.window_id,
            "partition_id": self.partition_id,
            "report_id": self.report_id,
            "origin": self.origin,
            "read_order": self.read_order_indices,
            "members": [member.to_dict() for member in self.members],
            "missing": [item.to_dict() for item in self.missing],
            "intervals": [item.to_dict() for item in self.intervals],
        }


@dataclass(frozen=True, slots=True)
class WindowReport:
    """All independently bound verdicts for one window/partition."""

    input: WindowInput
    scopes: tuple[ScopeVerdict, ...]
    total: int
    status: str
    all_members: tuple[Member, ...]
    zero_facts: tuple[ZeroMemberFact, ...]
    conflicts: tuple[ConflictFact, ...]

    @property
    def report_id(self) -> str:
        return self.input.report_id

    @property
    def window_id(self) -> str:
        return self.input.window_id

    @property
    def closed_scopes(self) -> tuple[ScopeVerdict, ...]:
        return tuple(
            scope
            for scope in self.scopes
            if scope.status in (CLOSED_ZERO, EMPTY_CLOSED)
        )

    @property
    def coverage_complete(self) -> bool:
        return not self.input.missing

    def to_dict(self) -> dict[str, Any]:
        return {
            "input": self.input.to_dict(),
            "report_id": self.report_id,
            "total": self.total,
            "status": self.status,
            "coverage_complete": self.coverage_complete,
            "all_members": [member.to_dict() for member in self.all_members],
            "scopes": [scope.to_dict() for scope in self.scopes],
            "zero_facts": [fact.to_dict() for fact in self.zero_facts],
            "conflicts": [fact.to_dict() for fact in self.conflicts],
        }


@dataclass(frozen=True, slots=True)
class FactComparison:
    """Comparison of two windows without erasing their separate bindings."""

    left_report_id: str
    right_report_id: str
    relation: str
    same_members_in_index_order: bool
    same_total: bool
    shared_zero_indices: tuple[int, ...]
    overlapping_indices: tuple[int, ...]
    conflicting_indices: tuple[int, ...]
    reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "left_report_id": self.left_report_id,
            "right_report_id": self.right_report_id,
            "relation": self.relation,
            "same_members_in_index_order": self.same_members_in_index_order,
            "same_total": self.same_total,
            "shared_zero_indices": list(self.shared_zero_indices),
            "overlapping_indices": list(self.overlapping_indices),
            "conflicting_indices": list(self.conflicting_indices),
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True, slots=True)
class LeanResult:
    ok: bool
    returncode: int
    stdout: str
    stderr: str
    elapsed_seconds: float
    executable: str
    source_path: Optional[str] = None

    @property
    def error_lines(self) -> tuple[str, ...]:
        combined = f"{self.stdout}\n{self.stderr}"
        return tuple(line for line in combined.splitlines() if "error:" in line)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "returncode": self.returncode,
            "elapsed_seconds": round(self.elapsed_seconds, 6),
            "executable": self.executable,
            "error_lines": list(self.error_lines),
            "stdout_tail": self.stdout[-4000:],
            "stderr_tail": self.stderr[-4000:],
        }


def scope_claim_id(scope: ScopeVerdict) -> str:
    payload = json.dumps(
        {
            "window_id": scope.window_id,
            "scope_id": scope.scope_id,
            "label": scope.label,
            "start": scope.start,
            "stop": scope.stop,
            "members": [member.to_dict() for member in scope.members],
            "total": scope.total,
            "nonnegative": scope.nonnegative,
            "complete": scope.complete,
            "status": scope.status,
            "missing": [item.to_dict() for item in scope.missing],
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return "c" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]


def analyze_scope(
    *,
    scope_id: str,
    window_id: str,
    label: str = "",
    start: Optional[int] = None,
    stop: Optional[int] = None,
    members: Sequence[Member] = (),
    complete: bool = True,
    missing: Sequence[MissingRange] = (),
) -> ScopeVerdict:
    ordered = tuple(sorted(members, key=lambda member: member.index))
    total = sum(member.value for member in ordered)
    nonnegative = all(member.value >= 0 for member in ordered)
    zero_members = tuple(member for member in ordered if member.value == 0)
    first_conflict = next(
        (member for member in ordered if member.value != 0), None
    )
    first_negative = next(
        (member for member in ordered if member.value < 0), None
    )

    if not ordered:
        status = EMPTY_CLOSED
    elif nonnegative and total == 0:
        status = CLOSED_ZERO
    elif total == 0:
        status = CONFLICT
    else:
        status = NONZERO_TOTAL

    return ScopeVerdict(
        scope_id=scope_id,
        window_id=window_id,
        label=label,
        start=start,
        stop=stop,
        members=ordered,
        total=total,
        nonnegative=nonnegative,
        complete=complete,
        status=status,
        zero_members=zero_members,
        first_conflict=first_conflict,
        first_negative=first_negative,
        missing=tuple(missing),
    )


def analyze_interval(
    interval: IntervalInput, *, window_id: str = ""
) -> ScopeVerdict:
    members = tuple(
        Member(index=interval.start + offset, value=value)
        for offset, value in enumerate(interval.values)
    )
    return analyze_scope(
        scope_id=interval.interval_id,
        window_id=window_id,
        label=interval.label,
        start=interval.start,
        stop=interval.stop,
        members=members,
        complete=True,
    )


def _contiguous_runs(
    members: Sequence[Member],
) -> tuple[tuple[Member, ...], ...]:
    if not members:
        return ()
    ordered = tuple(sorted(members, key=lambda member: member.index))
    runs: list[tuple[Member, ...]] = []
    current: list[Member] = [ordered[0]]
    for member in ordered[1:]:
        if member.index == current[-1].index + 1:
            current.append(member)
        else:
            runs.append(tuple(current))
            current = [member]
    runs.append(tuple(current))
    return tuple(runs)


def build_window_report(window: WindowInput) -> WindowReport:
    if window.intervals:
        scopes = tuple(
            analyze_interval(interval, window_id=window.window_id)
            for interval in window.intervals
        )
    else:
        runs = _contiguous_runs(window.canonical_members)
        if runs:
            scopes = tuple(
                analyze_interval(
                    IntervalInput.create(
                        interval_id=(
                            f"{window.window_id}:{window.partition_id}:run{index}"
                        ),
                        start=run[0].index,
                        values=tuple(member.value for member in run),
                        label="contiguous-run",
                    ),
                    window_id=window.window_id,
                )
                for index, run in enumerate(runs)
            )
        else:
            boundary = (
                window.missing[0]
                if window.missing
                else MissingRange(window.origin, window.origin)
            )
            scopes = (
                analyze_scope(
                    scope_id=f"{window.window_id}:{window.partition_id}:empty",
                    window_id=window.window_id,
                    label="empty-range",
                    start=boundary.start,
                    stop=boundary.stop,
                    members=(),
                    complete=not window.missing,
                    missing=window.missing,
                ),
            )

    all_members = tuple(
        sorted(
            (member for scope in scopes for member in scope.members),
            key=lambda member: member.index,
        )
    )
    total = sum(scope.total for scope in scopes)
    zero_facts = tuple(
        ZeroMemberFact(
            window_id=scope.window_id,
            scope_id=scope.scope_id,
            index=member.index,
            value=member.value,
            claim_id=scope.claim_id,
        )
        for scope in scopes
        if scope.status == CLOSED_ZERO
        for member in scope.zero_members
    )
    conflicts = tuple(
        ConflictFact(
            window_id=scope.window_id,
            scope_id=scope.scope_id,
            total=scope.total,
            first_conflict=scope.first_conflict,
            first_negative=scope.first_negative,
            claim_id=scope.claim_id,
        )
        for scope in scopes
        if scope.first_conflict is not None
        and scope.status in (CONFLICT, NONZERO_TOTAL)
    )

    statuses = {scope.status for scope in scopes}
    if not all_members:
        status = EMPTY_CLOSED
    elif CLOSED_ZERO in statuses and (
        CONFLICT in statuses or NONZERO_TOTAL in statuses
    ):
        status = MIXED
    elif CONFLICT in statuses:
        status = CONFLICT
    elif NONZERO_TOTAL in statuses:
        status = NONZERO_TOTAL
    elif CLOSED_ZERO in statuses:
        status = (
            CLOSED_ZERO_WITH_MISSING
            if window.missing
            else CLOSED_ZERO
        )
    else:
        status = MIXED

    return WindowReport(
        input=window,
        scopes=scopes,
        total=total,
        status=status,
        all_members=all_members,
        zero_facts=zero_facts,
        conflicts=conflicts,
    )


def _zero_fact_keys(
    report: WindowReport,
    known_zero_facts: Sequence[ZeroMemberFact] = (),
) -> set[tuple[str, int, int]]:
    keys = {
        (fact.window_id, fact.index, fact.value)
        for fact in report.zero_facts
    }
    members = {
        (member.index, member.value)
        for member in report.all_members
    }
    for fact in known_zero_facts:
        if fact.window_id != report.window_id:
            continue
        if (fact.index, fact.value) in members:
            keys.add((fact.window_id, fact.index, fact.value))
    return keys


def compare_reports(
    left: WindowReport,
    right: WindowReport,
    known_zero_facts: Optional[Sequence[ZeroMemberFact]] = None,
) -> FactComparison:
    left_map = {member.index: member for member in left.all_members}
    right_map = {member.index: member for member in right.all_members}
    left_pairs = tuple(
        (index, left_map[index].value) for index in sorted(left_map)
    )
    right_pairs = tuple(
        (index, right_map[index].value) for index in sorted(right_map)
    )
    common_indices = tuple(sorted(set(left_map) & set(right_map)))
    conflicting_indices = tuple(
        index
        for index in common_indices
        if left_map[index].value != right_map[index].value
    )
    left_zero = _zero_fact_keys(left, known_zero_facts or ())
    right_zero = _zero_fact_keys(right, known_zero_facts or ())
    shared_zero_keys = left_zero & right_zero
    shared_zero_indices = tuple(
        sorted(index for _window_id, index, _value in shared_zero_keys)
    )
    same_members = left_pairs == right_pairs
    same_total = left.total == right.total
    same_coordinate_source = left.window_id == right.window_id
    reasons: list[str] = []

    if conflicting_indices and same_coordinate_source:
        relation = OVERLAPPING_CONFLICT
        reasons.append(
            "same original indices carry different values; prior facts remain "
            "bound to their original windows"
        )
    elif same_members and same_coordinate_source:
        relation = EQUIVALENT_FACT
        reasons.append(
            "canonical indexed members, totals, and reusable zero bindings agree "
            "despite partition or read-order metadata"
        )
    elif same_total:
        relation = SAME_OUTPUT_DIFFERENT_BINDING
        reasons.append(
            "the aggregate output is equal, but member ranges or proof premises "
            "differ"
        )
    else:
        relation = DISTINCT_FACTS
        reasons.append("the windows cover different indexed observations")

    if same_total:
        reasons.append(f"both reports retain total {left.total}")
    if shared_zero_indices:
        reasons.append(
            "shared proven zero indices: " + ", ".join(map(str, shared_zero_indices))
        )
    if not same_coordinate_source and same_total:
        reasons.append(
            "index spaces belong to separate window identities; equal local "
            "indices do not merge their premises"
        )

    return FactComparison(
        left_report_id=left.report_id,
        right_report_id=right.report_id,
        relation=relation,
        same_members_in_index_order=same_members,
        same_total=same_total,
        shared_zero_indices=shared_zero_indices,
        overlapping_indices=common_indices,
        conflicting_indices=conflicting_indices,
        reasons=tuple(reasons),
    )


class WindowLedger:
    """Append-only collection of window reports and reusable member facts."""

    def __init__(self) -> None:
        self._reports: dict[str, WindowReport] = {}
        self._zero_members: dict[tuple[str, int, int], ZeroMemberFact] = {}

    def add(self, window: WindowInput | WindowReport) -> WindowReport:
        report = (
            window
            if isinstance(window, WindowReport)
            else build_window_report(window)
        )
        existing = self._reports.get(report.report_id)
        if existing is not None:
            if existing != report:
                raise WindowLedgerError(
                    f"report id {report.report_id!r} already has different evidence"
                )
            return existing
        self._reports[report.report_id] = report
        for fact in report.zero_facts:
            self._zero_members.setdefault(
                (fact.window_id, fact.index, fact.value), fact
            )
        return report

    def get(self, report_id: str) -> WindowReport:
        return self._reports[report_id]

    @property
    def reports(self) -> tuple[WindowReport, ...]:
        return tuple(self._reports.values())

    def zero_member(
        self,
        window_id: str,
        index: int,
        value: int = 0,
        *,
        report_id: Optional[str] = None,
    ) -> Optional[ZeroMemberFact]:
        if report_id is not None:
            report = self._reports[report_id]
            return next(
                (
                    fact
                    for fact in report.zero_facts
                    if fact.index == index and fact.value == value
                ),
                None,
            )
        return self._zero_members.get((window_id, index, value))

    def compare(self, left_id: str, right_id: str) -> FactComparison:
        return compare_reports(
            self.get(left_id),
            self.get(right_id),
            known_zero_facts=tuple(self._zero_members.values()),
        )

    def records(self) -> list[dict[str, Any]]:
        return [report.to_dict() for report in self.reports]

    def to_jsonl(self) -> str:
        return "\n".join(
            json.dumps(
                record,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            for record in self.records()
        )

    def record_bytes(self) -> int:
        return len(self.to_jsonl().encode("utf-8"))

    def __len__(self) -> int:
        return len(self._reports)


def window_ledger_spec_source() -> str:
    return SPEC_PATH.read_text(encoding="utf-8")


def _integer_literal(value: int) -> str:
    return f"({value})" if value < 0 else str(value)


def _values_literal(values: Sequence[int]) -> str:
    return "[" + ", ".join(_integer_literal(value) for value in values) + "]"


def render_generated_lean(reports: Sequence[WindowReport]) -> str:
    lines = [
        "namespace Pantograph.WindowLedger.Generated",
        "",
    ]
    for report in reports:
        for scope in report.scopes:
            claim = scope.claim_id
            values = tuple(member.value for member in scope.members)
            start = scope.start if scope.start is not None else 0
            pairs_expr = (
                "Pantograph.WindowLedger.intervalMembers "
                f"{start} {claim}_values"
            )
            lines.append(
                f"def {claim}_values : List Int := {_values_literal(values)}"
            )

            if scope.status in (CLOSED_ZERO, EMPTY_CLOSED):
                lines.append(
                    f"theorem {claim}_zero : "
                    f"Pantograph.WindowLedger.AllPairsZero ({pairs_expr}) :="
                )
                lines.append(
                    "  Pantograph.WindowLedger.interval_all_zero_of_nonneg_sum_zero "
                    f"{start} {claim}_values (by decide) (by decide)"
                )

            if scope.first_conflict is not None and scope.status in (
                CONFLICT,
                NONZERO_TOTAL,
            ):
                conflict = scope.first_conflict
                lines.append(
                    f"theorem {claim}_first_conflict : "
                    "Pantograph.WindowLedger.firstNonzero? "
                    f"({pairs_expr}) = some "
                    f"({conflict.index}, {_integer_literal(conflict.value)}) := by decide"
                )
                lines.append(
                    f"theorem {claim}_conflict_refutes : "
                    f"¬ Pantograph.WindowLedger.AllPairsZero ({pairs_expr}) := "
                    "Pantograph.WindowLedger.firstNonzero_refutes_all_zero "
                    f"_ _ {claim}_first_conflict"
                )

            if scope.status == CLOSED_ZERO:
                for member in scope.zero_members:
                    membership_name = f"{claim}_index_{member.index}_membership"
                    zero_name = f"{claim}_index_{member.index}_zero"
                    pair_literal = (
                        f"({member.index}, ({_integer_literal(member.value)} : Int))"
                    )
                    lines.append(
                        f"theorem {membership_name} : "
                        f"{pair_literal} ∈ {pairs_expr} := by decide"
                    )
                    lines.append(
                        f"theorem {zero_name} : {pair_literal}.2 = (0 : Int) := "
                        f"{claim}_zero {pair_literal} {membership_name}"
                    )
            else:
                for member in scope.members:
                    if member.value == 0:
                        lines.append(
                            f"example : ({member.index}, 0) ∈ {pairs_expr} := by decide"
                        )
            lines.append("")

    lines.append("end Pantograph.WindowLedger.Generated")
    return "\n".join(lines)


def render_verification_source(
    reports: Sequence[WindowReport], *, include_spec: bool = True
) -> str:
    parts: list[str] = []
    if include_spec:
        parts.append(window_ledger_spec_source())
    parts.append(render_generated_lean(reports))
    return "\n".join(parts)


def find_lean_executable(
    executable: Optional[str | Path] = None,
) -> str:
    if executable is not None:
        candidate = Path(executable)
        if candidate.exists():
            return str(candidate)
        raise FileNotFoundError(f"Lean executable not found: {executable}")
    environment_executable = os.environ.get("WINDOW_LEDGER_LEAN")
    if environment_executable and Path(environment_executable).exists():
        return environment_executable
    discovered = shutil.which("lean")
    if discovered:
        return discovered
    if KNOWN_LEAN_EXECUTABLE.exists():
        return str(KNOWN_LEAN_EXECUTABLE)
    raise FileNotFoundError(
        "Could not find lean.exe; set WINDOW_LEDGER_LEAN or pass executable"
    )


def run_lean_source(
    source: str,
    *,
    executable: Optional[str | Path] = None,
    timeout: float = DEFAULT_LEAN_TIMEOUT_SECONDS,
) -> LeanResult:
    lean_executable = find_lean_executable(executable)
    started = time.perf_counter()
    temporary_root = Path(
        os.environ.get("WINDOW_LEDGER_TMP")
        or (Path.cwd() / ".window-ledger-tmp")
    )
    temporary_root.mkdir(parents=True, exist_ok=True)
    temporary = temporary_root / (
        f"check-{os.getpid()}-{uuid.uuid4().hex[:12]}"
    )
    temporary.mkdir(parents=True)
    source_path = temporary / "WindowLedgerCheck.lean"
    completed: Optional[subprocess.CompletedProcess[str]] = None
    try:
        source_path.write_text(source, encoding="utf-8")
        environment = os.environ.copy()
        lean_root = Path(lean_executable).resolve().parent.parent
        lean_library = lean_root / "lib" / "lean"
        if lean_library.is_dir():
            environment["LEAN_PATH"] = str(lean_library)
        try:
            completed = subprocess.run(
                [lean_executable, str(source_path)],
                cwd=temporary,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                env=environment,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise LeanVerificationError(
                f"Lean verification timed out after {timeout:.1f}s"
            ) from exc
    finally:
        shutil.rmtree(temporary, ignore_errors=True)
    elapsed = time.perf_counter() - started
    assert completed is not None
    result = LeanResult(
        ok=completed.returncode == 0,
        returncode=completed.returncode,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
        elapsed_seconds=elapsed,
        executable=lean_executable,
        source_path=str(source_path),
    )
    if not result.ok or result.error_lines:
        raise LeanVerificationError(
            "Lean verification failed:\n"
            + "\n".join(result.error_lines)
            + f"\n{result.stderr[-4000:]}"
        )
    return result


def assert_units_have_no_errors(units: Sequence[CompilationUnit]) -> None:
    errors = [
        str(message)
        for unit in units
        for message in unit.messages
        if message.severity == Severity.ERROR
    ]
    if errors:
        raise LeanVerificationError(
            "Pantograph reported Lean errors:\n" + "\n".join(errors)
        )


def install_spec_on_server(server: Any) -> list[CompilationUnit]:
    result = server.run(
        "frontend.process",
        {
            "file": window_ledger_spec_source(),
            "newConstants": False,
            "readHeader": False,
            "inheritEnv": True,
        },
    )
    if isinstance(result, dict) and "error" in result:
        raise WindowLedgerError(f"Could not load WindowLedger spec: {result}")
    units = [
        CompilationUnit.parse(
            payload,
            goal_state_sentinel=getattr(server, "to_remove_goal_states", None),
        )
        for payload in result.get("units", [])
    ]
    assert_units_have_no_errors(units)
    return units


def check_reports_on_server(
    server: Any, reports: Sequence[WindowReport]
) -> list[CompilationUnit]:
    units = server.check_compile(render_generated_lean(reports))
    assert_units_have_no_errors(units)
    return units


def load_reports_on_server(
    server: Any, reports: Sequence[WindowReport]
) -> list[CompilationUnit]:
    """Load concrete generated claims into the server's persistent environment."""
    result = server.run(
        "frontend.process",
        {
            "file": render_generated_lean(reports),
            "newConstants": False,
            "readHeader": False,
            "inheritEnv": True,
        },
    )
    if isinstance(result, dict) and "error" in result:
        raise WindowLedgerError(f"Could not load WindowLedger claims: {result}")
    units = [
        CompilationUnit.parse(
            payload,
            goal_state_sentinel=getattr(server, "to_remove_goal_states", None),
        )
        for payload in result.get("units", [])
    ]
    assert_units_have_no_errors(units)
    return units


def verify_reports_on_server(
    server: Any,
    reports: Sequence[WindowReport],
    *,
    install_spec: bool = True,
) -> list[CompilationUnit]:
    if install_spec:
        install_spec_on_server(server)
    return check_reports_on_server(server, reports)


def build_benchmark_ledger(count: int = 200) -> WindowLedger:
    ledger = WindowLedger()
    for index in range(count):
        shape = index % 4
        if shape == 0:
            window = WindowInput.from_values(
                f"bench-{index:03d}-nonnegative-zeros",
                [0] * (1 + index % 5),
                partition_id="nonnegative-window",
            )
        elif shape == 1:
            window = WindowInput(
                window_id=f"bench-{index:03d}-paired-cancellation",
                members=(),
                partition_id="partitioned-window",
                intervals=(
                    IntervalInput.create(
                        f"bench-{index:03d}-zero-part", 0, [0, 0]
                    ),
                    IntervalInput.create(
                        f"bench-{index:03d}-cancel-part",
                        2,
                        [index + 1, -(index + 1)],
                    ),
                ),
            )
        elif shape == 2:
            window = WindowInput(
                window_id=f"bench-{index:03d}-empty-and-zero",
                members=(),
                partition_id="boundary-window",
                intervals=(
                    IntervalInput.create(
                        f"bench-{index:03d}-empty-part", index, ()
                    ),
                    IntervalInput.create(
                        f"bench-{index:03d}-zero-part", index + 10, [0]
                    ),
                ),
            )
        else:
            window = WindowInput.from_slots(
                f"bench-{index:03d}-missing-segment",
                [0, 0, None, index + 1, -(index + 1)],
                partition_id="sparse-window",
            )
        ledger.add(window)
    return ledger


def benchmark_window_ledger(
    count: int = 200,
    *,
    verify_lean: bool = True,
    lean_executable: Optional[str | Path] = None,
) -> dict[str, Any]:
    started = time.perf_counter()
    ledger = build_benchmark_ledger(count)
    build_elapsed = time.perf_counter() - started
    records = ledger.to_jsonl().encode("utf-8")
    source = render_verification_source(ledger.reports)
    closed_conclusions = sum(
        1
        for report in ledger.reports
        for scope in report.scopes
        if scope.status in (CLOSED_ZERO, EMPTY_CLOSED)
    )
    conflict_facts = sum(len(report.conflicts) for report in ledger.reports)

    lean_result: Optional[LeanResult] = None
    lean_elapsed: Optional[float] = None
    lean_error: Optional[str] = None
    if verify_lean:
        lean_started = time.perf_counter()
        try:
            lean_result = run_lean_source(source, executable=lean_executable)
        except LeanVerificationError as exc:
            lean_error = str(exc)
        lean_elapsed = time.perf_counter() - lean_started

    total_elapsed = time.perf_counter() - started
    record_bytes = len(records)
    source_bytes = len(source.encode("utf-8"))
    budget_ok = record_bytes < RECORD_LIMIT_BYTES
    time_ok = (lean_elapsed if lean_elapsed is not None else build_elapsed) < (
        ACCEPTANCE_LIMIT_SECONDS
    )
    lean_ok = lean_result is not None and lean_result.ok and lean_error is None
    ok = budget_ok and time_ok and (not verify_lean or lean_ok)
    return {
        "ok": ok,
        "input_count": count,
        "report_count": len(ledger),
        "scope_count": sum(len(report.scopes) for report in ledger.reports),
        "closed_interval_conclusions": closed_conclusions,
        "conflict_facts": conflict_facts,
        "record_bytes": record_bytes,
        "record_mib": round(record_bytes / 1024**2, 6),
        "record_limit_mib": RECORD_LIMIT_BYTES / 1024**2,
        "generated_lean_bytes": source_bytes,
        "build_elapsed_seconds": round(build_elapsed, 6),
        "lean_elapsed_seconds": round(lean_elapsed, 6)
        if lean_elapsed is not None
        else None,
        "total_elapsed_seconds": round(total_elapsed, 6),
        "acceptance_limit_seconds": ACCEPTANCE_LIMIT_SECONDS,
        "budget_checks": {
            "records_under_12_mib": budget_ok,
            "verification_under_15_seconds": time_ok,
            "lean_kernel_accepted": lean_ok if verify_lean else None,
        },
        "lean": lean_result.to_dict() if lean_result is not None else None,
        "lean_error": lean_error,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=200)
    parser.add_argument("--no-lean", action="store_true")
    parser.add_argument("--lean-exe", default=None)
    args = parser.parse_args(argv)
    result = benchmark_window_ledger(
        args.count,
        verify_lean=not args.no_lean,
        lean_executable=args.lean_exe,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
