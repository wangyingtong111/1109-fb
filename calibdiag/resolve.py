"""Resolve a bounded run trace against the static candidate catalog.

Attribution is decided *only* by the concrete load address falling inside a
candidate table's address range. A shared leading check value, a matching
symbol name, or presence in the image never causes a table to be reported as
used. Tables that the trace never touches remain static candidates.

The observation window is hard-bounded:

* at most :data:`calibdiag.MAX_OBSERVATION_POINTS` distinct sample indices are
  retained per run; further reads are counted as dropped and discarded, so a
  flood of late points cannot grow the window or the report;
* indices inside the retained window that were never read are emitted as
  explicit ``unknown`` points, so missing observations keep their unknown
  state instead of being guessed or silently omitted.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import MAX_OBSERVATION_POINTS, POINT_OBSERVED, POINT_UNKNOWN
from .model import CandidateTable, ObservedPoint, RuntimeTable
from .trace import TraceEvent, TraceFile


@dataclass
class RunResult:
    run_id: str
    primary_table_id: str | None
    runtime_tables: dict[str, RuntimeTable]
    candidates: list[CandidateTable]
    unresolved_reads: int = 0
    writes: int = 0
    total_reads: int = 0
    dropped: int = 0

    def points_view(self) -> list[dict[str, object]]:
        """Window points in index order with explicit unknown entries."""

        if self.primary_table_id is None:
            return []
        table = self.runtime_tables[self.primary_table_id]
        if not table.points:
            return []
        hi = max(table.points)
        view: list[dict[str, object]] = []
        for index in range(hi + 1):
            point = table.points.get(index)
            if point is None:
                view.append({"index": index, "state": POINT_UNKNOWN, "value": None})
            else:
                view.append(point.to_dict())
        return view


@dataclass
class _Accumulator:
    table: RuntimeTable
    candidate: CandidateTable
    points: dict[int, ObservedPoint] = field(default_factory=dict)
    dropped: int = 0


def resolve_run(
    run_id: str,
    trace: TraceFile,
    candidates: list[CandidateTable],
    *,
    max_points: int = MAX_OBSERVATION_POINTS,
) -> RunResult:
    accs: dict[str, _Accumulator] = {}
    order: list[str] = []
    unresolved = writes = total_reads = 0

    for event in trace.events:
        if event.run_id != run_id:
            continue
        if event.op == "W":
            writes += 1
            continue
        total_reads += 1
        candidate = _locate(event.address, candidates)
        if candidate is None:
            unresolved += 1
            continue
        acc = accs.get(candidate.table_id)
        if acc is None:
            acc = _new_accumulator(candidate)
            accs[candidate.table_id] = acc
            order.append(candidate.table_id)
        _record(acc, event, max_points)

    runtime_tables: dict[str, RuntimeTable] = {}
    primary: str | None = None
    for table_id in order:
        acc = accs[table_id]
        runtime_tables[table_id] = acc.table
        acc.table.points = acc.points
        if primary is None:
            primary = table_id

    result = RunResult(
        run_id=run_id,
        primary_table_id=primary,
        runtime_tables=runtime_tables,
        candidates=candidates,
        unresolved_reads=unresolved,
        writes=writes,
        total_reads=total_reads,
    )
    result.dropped = sum(acc.dropped for acc in accs.values())
    return result


def _locate(address: int, candidates: list[CandidateTable]) -> CandidateTable | None:
    for candidate in candidates:
        if candidate.contains(address):
            return candidate
    return None


def _new_accumulator(candidate: CandidateTable) -> _Accumulator:
    return _Accumulator(
        table=RuntimeTable(
            table_id=candidate.table_id,
            symbol=candidate.symbol,
            runtime_address=candidate.vaddr,
            access_count=0,
            first_access=None,
            last_access=None,
        ),
        candidate=candidate,
    )


def _record(acc: _Accumulator, event: TraceEvent, max_points: int) -> bool:
    table = acc.table
    table.access_count += 1
    if table.first_access is None:
        table.first_access = event.address
    table.last_access = event.address

    index = (event.address - acc.candidate.vaddr) // acc.candidate.elem_size
    if index in acc.points:
        # Re-reading an already recorded point stays O(1) and adds no storage.
        return True
    if len(acc.points) >= max_points:
        acc.dropped += 1
        return False
    acc.points[index] = ObservedPoint(
        index=index, address=event.address, value=event.value
    )
    return True


def point_state_counts(result: RunResult) -> dict[str, int]:
    observed = sum(len(rt.points) for rt in result.runtime_tables.values())
    window = 0
    for rt in result.runtime_tables.values():
        if rt.points:
            window += max(rt.points) + 1
    return {
        POINT_OBSERVED: observed,
        POINT_UNKNOWN: max(window - observed, 0),
    }
