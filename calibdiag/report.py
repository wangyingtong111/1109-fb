"""Serialization of per-run diagnostic reports with a hard size budget.

Each run is rendered as its own isolated object (no shared mutable state
between runs). The serialized observation records are checked against
:data:`calibdiag.TOTAL_BUDGET_BYTES`; if a pathological run ever threatened
the budget, points beyond the bounded window have already been dropped, and
:func:`build_run_report` raises rather than silently overflowing.
"""

from __future__ import annotations

import json

from . import TOTAL_BUDGET_BYTES
from elftools.elf.elffile import ELFFile

from .identity import read_image_identity
from .model import ImageIdentity
from .resolve import point_state_counts, resolve_run
from .static import catalog_candidates
from .trace import parse_trace


def build_run_report(
    path: str,
    run_id: str,
    trace_text: str,
    *,
    elem_size: int = 4,
) -> dict[str, object]:
    with open(path, "rb") as stream:
        elffile = ELFFile(stream)
        identity = read_image_identity(path, elffile)
        candidates = catalog_candidates(
            elffile, identity.sha256, elem_size=elem_size
        )

    trace = parse_trace(trace_text)
    result = resolve_run(run_id, trace, candidates)
    return render_report(identity, result, trace.stats.__dict__)


def render_report(
    identity: ImageIdentity, result: RunResult, trace_stats: dict[str, int]
) -> dict[str, object]:
    used = result.primary_table_id
    used_table = (
        result.runtime_tables[used].to_dict() if used is not None else None
    )
    report = {
        "schema": "calibdiag-report/1",
        "image": identity.to_dict(),
        "run_id": result.run_id,
        "used_table_id": used,
        "conclusion": _conclusion(result),
        "trace_stats": trace_stats,
        "point_state_counts": point_state_counts(result),
        "dropped_points": result.dropped,
        "runtime": {
            "used_table": used_table,
            "points": result.points_view(),
            "all_runtime_tables": [
                rt.to_dict() for rt in result.runtime_tables.values()
            ],
        },
        "static_candidates": [cand.to_dict() for cand in result.candidates],
    }
    _enforce_budget(report)
    return report


def _conclusion(result: RunResult) -> dict[str, object]:
    if result.primary_table_id is None:
        return {
            "status": "no_table_observed",
            "reason": "no read address resolved to a candidate table",
        }
    if len(result.runtime_tables) > 1:
        return {
            "status": "multiple_tables_observed",
            "primary_table_id": result.primary_table_id,
            "note": "first-accessed table is primary; all are listed separately",
        }
    return {"status": "resolved", "primary_table_id": result.primary_table_id}


def _enforce_budget(report: dict[str, object]) -> None:
    size = len(serialize_report(report))
    if size > TOTAL_BUDGET_BYTES:
        raise BudgetExceeded(size, TOTAL_BUDGET_BYTES)


def serialize_report(report: dict[str, object]) -> bytes:
    return json.dumps(report, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )


def serialize_pretty(report: dict[str, object]) -> str:
    return json.dumps(report, indent=2, sort_keys=True)


class BudgetExceeded(RuntimeError):
    def __init__(self, size: int, budget: int) -> None:
        super().__init__(
            f"report {size} bytes exceeds budget {budget} bytes"
        )
        self.size = size
        self.budget = budget
