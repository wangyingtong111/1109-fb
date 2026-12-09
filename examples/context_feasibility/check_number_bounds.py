"""Replay the canonical conflicting and widened number-bound contexts.

Run from the repository root with the project environment::

    python examples/context_feasibility/check_number_bounds.py

The script uses the installed ``leanclient`` package when available and falls
back to the repository source tree.  Every reported conclusion is produced by
the native Lean kernel through ``leanclient.context_feasibility``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from leanclient.context_feasibility import canonical_number_bound_report  # noqa: E402


def main() -> int:
    summary = []
    exit_code = 0
    for variant in ("conflicting", "compatible"):
        report = canonical_number_bound_report(variant=variant, check_individuals=True)
        payload = report.to_dict(include_source=False)
        summary.append(
            {
                "variant": variant,
                "status": report.status,
                "verified": report.verified,
                "kernel_calls": report.kernel_calls,
                "conflict": None
                if report.conflict is None
                else {
                    "keys": report.conflict.keys,
                    "minimal": report.conflict.minimal,
                },
                "witness": report.witness.values if report.witness else None,
                "individuals": [
                    {"key": item.key, "satisfiable": item.satisfiable}
                    for item in report.individuals
                ],
                "removals": [
                    {
                        "removed_key": item.removed_key,
                        "feasible": item.feasible,
                        "witness": item.witness.values if item.witness else None,
                    }
                    for item in report.removals
                ],
            }
        )
        expected = "infeasible" if variant == "conflicting" else "reachable"
        if report.status != expected or not report.verified:
            exit_code = 1
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
