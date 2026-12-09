"""Ring-index circular acquisition verification package.

The package pairs a pure-Python reference model of direction-aware ring
indices with the real Lean 4 definitions and proofs in ``ring_index/lean``.

Public API:

* :func:`generate_cases` - the deterministic 160-case matrix (40 sizes x 4
  adjacent-boundary families).
* :func:`evaluate_case` - independent pure-Python evaluation of one branch.
* :func:`run_checks` - full local check: Lean proof certification, the 160
  Lean runtime records, cross-engine agreement, time/memory budgets and
  branch-independence audit.
* :func:`main` - CLI entry point used by ``python check_ring.py``.
"""

from .cases import CASE_COUNT, Case, coverage_summary, generate_cases
from .checker import CheckReport, main, run_checks
from .model import (
    CaseResult,
    advance,
    evaluate_case,
    exhaustive_sweep,
    naive_nat_back,
    retreat,
)

__all__ = [
    "CASE_COUNT",
    "Case",
    "CaseResult",
    "CheckReport",
    "coverage_summary",
    "generate_cases",
    "run_checks",
    "main",
    "advance",
    "retreat",
    "naive_nat_back",
    "evaluate_case",
    "exhaustive_sweep",
]

__version__ = "1.0.0"
