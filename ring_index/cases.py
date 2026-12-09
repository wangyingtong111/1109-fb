"""Deterministic 160-case matrix for ring-index boundary checks.

The matrix covers 40 distinct ring sizes ``n = 1..40`` and four
adjacent-boundary input families per size, giving exactly 160 independent
case records. The families exercise the directions and seam regimes called
out in the exercise:

* ``seam_forward_exact``  - start at ``n-1``, step ``1``: ``i + d = n``, the
  forward move lands exactly on index ``0`` (exact seam crossing).
* ``seam_reverse_cross`` - start at ``0``, distance ``n-1``: the forward
  move reaches the last index and the direction-aware reverse leg crosses
  the seam back to ``0`` (distance ``0`` for the degenerate ``n = 1``).
* ``full_turn_same``      - start at ``0``, distance ``n``: the moved index
  is exactly the start index (the two positions coincide after a full turn).
* ``zero_distance``       - start at ``n-1``, distance ``0``: the zero-step
  adjacent-boundary case.

Every case is a self-contained immutable record; evaluation never shares
mutable success state between sizes or families.
"""

from __future__ import annotations

from dataclasses import dataclass

CASE_COUNT = 160
SIZE_MIN = 1
SIZE_MAX = 40
FAMILIES_PER_SIZE = 4

FAMILY_SEAM_FORWARD = "seam_forward_exact"
FAMILY_SEAM_REVERSE = "seam_reverse_cross"
FAMILY_FULL_TURN = "full_turn_same"
FAMILY_ZERO_STEP = "zero_distance"

TAG_EXACT_SEAM = "exact_seam_crossing"
TAG_REVERSE_SEAM = "reverse_seam_crossing"
TAG_POSITIONS_COINCIDE = "positions_coincide"
TAG_ZERO_DISTANCE = "zero_distance"
TAG_SINGLE_RING = "single_element_ring"
TAG_NAIVE_TRAP = "naive_stick_trap"


@dataclass(frozen=True, slots=True)
class Case:
    """One independent ``(size, start index, distance)`` boundary input."""

    cid: str
    family: str
    n: int
    i: int
    d: int
    tags: tuple[str, ...]


def _family_specs(n: int) -> tuple[tuple[str, int, int, tuple[str, ...]], ...]:
    return (
        (
            FAMILY_SEAM_FORWARD,
            n - 1,
            1,
            (TAG_EXACT_SEAM, "wrap_to_zero", TAG_NAIVE_TRAP),
        ),
        (
            FAMILY_SEAM_REVERSE,
            0,
            n - 1,
            (TAG_REVERSE_SEAM, "direction_aware_return"),
        ),
        (
            FAMILY_FULL_TURN,
            0,
            n,
            (TAG_POSITIONS_COINCIDE, "full_turn"),
        ),
        (
            FAMILY_ZERO_STEP,
            n - 1,
            0,
            (TAG_ZERO_DISTANCE, "boundary_adjacent"),
        ),
    )


def generate_cases(
    size_min: int = SIZE_MIN, size_max: int = SIZE_MAX
) -> list[Case]:
    """Return the fixed 160-case matrix in deterministic order."""
    cases: list[Case] = []
    for n in range(size_min, size_max + 1):
        for family, start, distance, tags in _family_specs(n):
            case_tags = list(tags)
            if n == 1:
                case_tags.append(TAG_SINGLE_RING)
            cases.append(
                Case(
                    cid=f"n{n:03d}-{family}",
                    family=family,
                    n=n,
                    i=start,
                    d=distance,
                    tags=tuple(case_tags),
                )
            )
    if len(cases) != CASE_COUNT:
        raise AssertionError(
            f"case matrix must contain {CASE_COUNT} records, got {len(cases)}"
        )
    return cases


def coverage_summary(cases: list[Case]) -> dict[str, int]:
    """Count family/tag/size coverage for the acceptance report."""
    counts: dict[str, int] = {"total": len(cases), "distinct_sizes": len({c.n for c in cases})}
    for case in cases:
        family_key = f"family:{case.family}"
        counts[family_key] = counts.get(family_key, 0) + 1
        for tag in case.tags:
            counts[tag] = counts.get(tag, 0) + 1
    return counts


REQUIRED_TAGS = (
    TAG_EXACT_SEAM,
    TAG_REVERSE_SEAM,
    TAG_POSITIONS_COINCIDE,
    TAG_SINGLE_RING,
)
