"""Positional and content verification for window traces."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any, Sequence

from .model import WindowReport


@dataclass(frozen=True)
class TraceVerification:
    """Result of checking one ordered sequence of actual windows."""

    ok: bool
    positional_continuity: bool
    slices_match_source: bool
    concatenation_matches_continuous_range: bool
    order_preserved: bool
    duplicate_counts_preserved: bool
    no_confirmed_position_reread: bool
    checks: dict[str, bool]
    mismatch: str | None = None

    def to_evidence(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "checks": dict(self.checks),
            "mismatch": self.mismatch,
        }


def _multiset_equal(left: Sequence[Any], right: Sequence[Any]) -> bool:
    try:
        return Counter(left) == Counter(right)
    except TypeError:
        return list(left) == list(right)


def verify_trace(
    source: Sequence[Any],
    reports: Sequence[WindowReport[Any]],
) -> TraceVerification:
    """Check coordinates, slices, order, and duplicate multiplicity.

    Adjacent continuation windows must satisfy
    ``current.actual_start == previous.actual_stop``.  A boundary reset can be
    audited as a separate trace rather than silently treated as continuation.
    """
    if not reports:
        checks = {
            "positional_continuity": True,
            "slices_match_source": True,
            "concatenation_matches_continuous_range": True,
            "order_preserved": True,
            "duplicate_counts_preserved": True,
            "no_confirmed_position_reread": True,
        }
        return TraceVerification(True, **checks, checks=checks)

    positional_continuity = True
    no_reread = True
    for previous, current in zip(reports, reports[1:]):
        if current.actual_start != previous.actual_stop:
            positional_continuity = False
        if current.actual_start < previous.actual_stop:
            no_reread = False

    slices_match = True
    for report in reports:
        expected_slice = list(source[report.actual_start:report.actual_stop])
        if list(report.items) != expected_slice:
            slices_match = False
            break

    merged = [item for report in reports for item in report.items]
    first_start = reports[0].actual_start
    last_stop = reports[-1].actual_stop
    continuous_range = list(source[first_start:last_stop])
    concatenation_matches = merged == continuous_range
    order_preserved = concatenation_matches
    duplicate_counts_preserved = _multiset_equal(merged, continuous_range)

    checks = {
        "positional_continuity": positional_continuity,
        "slices_match_source": slices_match,
        "concatenation_matches_continuous_range": concatenation_matches,
        "order_preserved": order_preserved,
        "duplicate_counts_preserved": duplicate_counts_preserved,
        "no_confirmed_position_reread": no_reread,
    }
    ok = all(checks.values())
    mismatch = None
    if not ok:
        failed = next(name for name, passed in checks.items() if not passed)
        mismatch = f"window trace failed check: {failed}"

    return TraceVerification(
        ok=ok,
        **checks,
        checks=checks,
        mismatch=mismatch,
    )
