"""Replay the bounded Lean first-witness exercise.

The executable scans observe ``18`` in ascending order and ``512`` in
descending order.  The search engine does not promote either observation by
itself: it asks the Lean kernel for the violating point and for complete
coverage of every earlier in-scope value.

Run from the repository root with a Lean 4 executable on ``PATH``:

    python examples/counterexample_witness.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from leanclient.counterexample import (  # noqa: E402
    IntInterval,
    IntervalSet,
    LeanCertificateRunner,
    PredicateQuery,
    SearchBudget,
    search_earliest,
)


EXERCISE_DECLARATIONS = """
def counterFault (n : Nat) : Bool := n % 19 == 18 && (n <= 21 || n >= 253)
def okToCheckpoint (n : Nat) : Bool := !counterFault n
theorem not_small (n : Nat) (h : n < 18) : okToCheckpoint n = true := by
  have b : n < 19 := by omega
  simp [okToCheckpoint, counterFault, Nat.mod_eq_of_lt b]
  omega
""".lstrip()


def main() -> int:
    query = PredicateQuery(
        target_name="okToCheckpoint",
        predicate="okToCheckpoint",
        scope=IntervalSet((IntInterval(0, 519),)),
        context_declarations=EXERCISE_DECLARATIONS,
        premise_text="original short exercise",
        chunk_width=16,
    )
    budget = SearchBudget(max_interactions=32, timeout_seconds=60.0)

    with LeanCertificateRunner(timeout_seconds=60.0) as runner:
        ascending = runner.scan_candidates(query, direction="ascending")
        descending = runner.scan_candidates(query, direction="descending")
        result = search_earliest(
            query,
            runner,
            budget=budget,
            candidates=[*ascending, *descending],
            ledger_path="counterexample-certificates.json",
        )

    print(result.to_json())
    return 0 if result.is_earliest_confirmed and result.earliest_counterexample == 18 else 2


if __name__ == "__main__":
    raise SystemExit(main())
