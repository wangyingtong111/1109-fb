"""Obligation records and the cross-backend diff engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .canonical import CanonicalGoal, canonicalize


@dataclass(frozen=True)
class Obligation:
    """One proof obligation at one sentence, backend-independent.

    ``raw`` keeps the original pretty-printed strings so the single-backend
    output stays available; ``fingerprint`` is the canonical, comparable form.
    """

    index: int
    goal_name: Optional[str]
    raw_hypotheses: Tuple[Tuple[Tuple[str, ...], Optional[str], str], ...]
    raw_conclusion: str
    fingerprint: Tuple[object, ...]

    @staticmethod
    def from_goal(index: int, goal) -> "Obligation":
        canonical: CanonicalGoal = canonicalize(
            goal.hypotheses, goal.conclusion, goal.name)
        raw_hyps = tuple(
            (tuple(h.names), h.body, h.type) for h in goal.hypotheses)
        return Obligation(index, goal.name, raw_hyps, goal.conclusion,
                          canonical.fingerprint())


@dataclass(frozen=True)
class Step:
    """The obligations observed right after one Coq sentence ran."""

    sentence_index: int
    sentence: str
    obligations: Tuple[Obligation, ...]

    @property
    def fingerprint(self) -> Tuple[Tuple[object, ...], ...]:
        return tuple(o.fingerprint for o in self.obligations)


@dataclass(frozen=True)
class StepDiff:
    """The comparison of one sentence position across two backends.

    Status:
      ``same``      - identical obligation fingerprints
      ``layout``    - raw strings differ, but fingerprints are identical
      ``changed``   - fingerprints differ (a real proof-obligation change)
      ``unmatched`` - only one backend produced a step at this position
    """

    sentence_index: int
    status: str
    left_sentence: Optional[str]
    right_sentence: Optional[str]
    left: Optional[Step]
    right: Optional[Step]
    detail: Optional[str] = None


@dataclass
class BackendResult:
    """Everything one backend reported, including partial failures."""

    backend: str
    steps: List[Step] = field(default_factory=list)
    ok: bool = True
    error: Optional[str] = None

    def fingerprints_by_index(self) -> Dict[int, Tuple[Tuple[object, ...], ...]]:
        # O(number of steps); each fingerprint tuple is built once and reused.
        return {step.sentence_index: step.fingerprint for step in self.steps}


def _raw_strings_differ(left: Step, right: Step) -> bool:
    if left.sentence != right.sentence:
        return True
    if len(left.obligations) != len(right.obligations):
        return True
    for lo, ro in zip(left.obligations, right.obligations):
        if lo.raw_conclusion != ro.raw_conclusion:
            return True
        if lo.raw_hypotheses != ro.raw_hypotheses:
            return True
    return False


def diff_results(left: BackendResult,
                 right: BackendResult) -> List[StepDiff]:
    """Compare two backend runs, aligning steps by sentence position.

    Alignment is positional: sentence *i* in one run is compared with sentence
    *i* in the other.  Each comparison touches only the precomputed fingerprint
    tuples, so total work is O(n + m) in the number of sentences plus the total
    number of obligations — a long hypothesis string is never re-scanned here,
    because its fingerprint was computed exactly once during extraction.

    A backend that only completed part of its queries simply contributes fewer
    steps; the tail is reported as ``unmatched`` rather than dropping the data
    that both sides did confirm.
    """
    left_by_idx = {s.sentence_index: s for s in left.steps}
    right_by_idx = {s.sentence_index: s for s in right.steps}
    all_indices = sorted(set(left_by_idx) | set(right_by_idx))

    diffs: List[StepDiff] = []
    for idx in all_indices:
        ls = left_by_idx.get(idx)
        rs = right_by_idx.get(idx)
        if ls is None or rs is None:
            diffs.append(StepDiff(
                idx, "unmatched",
                ls.sentence if ls else None,
                rs.sentence if rs else None, ls, rs,
                detail=("missing on right" if ls else "missing on left")))
            continue
        if ls.fingerprint == rs.fingerprint:
            status = "layout" if _raw_strings_differ(ls, rs) else "same"
            diffs.append(StepDiff(idx, status, ls.sentence, rs.sentence,
                                  ls, rs))
        else:
            detail = _describe_change(ls, rs)
            diffs.append(StepDiff(idx, "changed", ls.sentence, rs.sentence,
                                  ls, rs, detail=detail))
    return diffs


def _describe_change(left: Step, right: Step) -> str:
    """Pinpoint the first obligation/hypothesis slot that differs."""
    if len(left.obligations) != len(right.obligations):
        return (f"goal count {len(left.obligations)} vs "
                f"{len(right.obligations)}")
    for goal_idx, (lo, ro) in enumerate(zip(left.obligations,
                                            right.obligations)):
        if lo.fingerprint == ro.fingerprint:
            continue
        lh = lo.fingerprint[1]
        rh = ro.fingerprint[1]
        if len(lh) != len(rh):
            return (f"goal {goal_idx}: hypothesis count "
                    f"{len(lh)} vs {len(rh)}")
        for hyp_idx, (lh_i, rh_i) in enumerate(zip(lh, rh)):
            if lh_i != rh_i:
                return f"goal {goal_idx}: hypothesis #{hyp_idx} type changed"
        if lo.fingerprint[2] != ro.fingerprint[2]:
            return f"goal {goal_idx}: conclusion changed"
        return f"goal {goal_idx}: changed"
    return "changed"
