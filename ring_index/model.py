"""Pure-Python reference model mirroring the Lean definitions exactly.

The model is intentionally tiny and dependency-free. It is evaluated per case
as a pure function so that no branch can inherit a success status computed
for another ring size.
"""

from __future__ import annotations

from dataclasses import dataclass

from .cases import Case


def advance(n: int, p: int, d: int) -> int:
    """Mirror of ``ringAdvance``: ``(p + d) % n`` for ``n >= 1``."""
    if n <= 0:
        raise ValueError("ring size n must be positive")
    if not (0 <= p < n):
        raise ValueError(f"start index {p} outside Fin {n}")
    if d < 0:
        raise ValueError("distance must be non-negative")
    return (p + d) % n


def retreat(n: int, p: int, d: int) -> int:
    """Mirror of ``ringRetreat``: reverse via shift ``n - d % n``."""
    return advance(n, p, n - d % n)


def naive_nat_back(wrapped_index: int, distance: int) -> int:
    """Mirror of ``naiveNatBack``: Lean ``Nat`` truncated subtraction.

    Unlike unbounded Python ``int`` subtraction, ``Nat.sub`` saturates at
    zero: ``0 - 1 = 0``. This saturation is precisely why the decomposed
    reverse segment can appear to stop at the seam index zero.
    """
    if wrapped_index >= distance:
        return wrapped_index - distance
    return 0


@dataclass(frozen=True, slots=True)
class CaseResult:
    """Independent outcome of one Python-model branch."""

    cid: str
    n: int
    i: int
    d: int
    fwd: int
    back: int
    roundtrip_ok: bool
    naive: int
    naive_returns_start: bool
    status: str
    engine: str = "python-model"


def evaluate_case(case: Case) -> CaseResult:
    """Evaluate a single case from its own inputs only."""
    fwd = advance(case.n, case.i, case.d)
    back = retreat(case.n, fwd, case.d)
    roundtrip_ok = back == case.i
    naive = naive_nat_back(fwd, case.d)
    return CaseResult(
        cid=case.cid,
        n=case.n,
        i=case.i,
        d=case.d,
        fwd=fwd,
        back=back,
        roundtrip_ok=roundtrip_ok,
        naive=naive,
        naive_returns_start=(naive == case.i),
        status="PASS" if roundtrip_ok else "FAIL",
    )


def exhaustive_sweep(max_n: int = 8) -> int:
    """Exhaustively check every ``(n, i, d)`` for small rings.

    This complements the fixed 160-record matrix with a complete enumeration
    of the small-size regime (all start indices and distances ``0..2n``).
    It returns the number of checked triples and raises on any mismatch.
    """
    checked = 0
    for n in range(1, max_n + 1):
        for start in range(n):
            for distance in range(0, 2 * n + 1):
                moved = advance(n, start, distance)
                returned = retreat(n, moved, distance)
                if returned != start:
                    raise AssertionError(
                        f"round-trip mismatch n={n} i={start} d={distance} "
                        f"fwd={moved} back={returned}"
                    )
                checked += 1
    return checked
