"""Verify the diagnostics overhead and the per-run record size budget.

Requirements being checked:
  * a diagnostics-enabled local run takes no more than 2x the plain run time;
  * the records emitted for the designated events in one run stay <= 1 MiB.
"""

from __future__ import annotations

import pathlib
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from run_variants import QEMU, RAM_BASE, run_one  # noqa: E402

RECORD_BUDGET = 1024 * 1024


def timed_run(root: pathlib.Path, variant: str, repeats: int = 5) -> float:
    best = float("inf")
    for _ in range(repeats):
        start = time.perf_counter()
        run_one(root, variant)
        best = min(best, time.perf_counter() - start)
    return best


def main() -> int:
    root = pathlib.Path(__file__).resolve().parents[1]
    plain = timed_run(root, "none")
    diag = timed_run(root, "both_diag")
    ratio = diag / plain if plain else float("inf")

    transcript = (root / "runs" / "both_diag.out.txt").read_text()
    exc_bytes = sum(len(line) + 1 for line in transcript.splitlines()
                    if line.startswith("EXC "))

    print(f"plain run (none)      best of 5: {plain * 1000:8.2f} ms")
    print(f"diagnostics (both)    best of 5: {diag * 1000:8.2f} ms")
    print(f"diagnostics/plain time ratio : {ratio:.2f}x (limit 2.00x)")
    print(f"record bytes in one run      : {exc_bytes} B "
          f"(budget {RECORD_BUDGET} B)")

    ok_time = ratio <= 2.0
    ok_size = exc_bytes <= RECORD_BUDGET
    print(f"time budget satisfied : {ok_time}")
    print(f"size budget satisfied : {ok_size}")
    return 0 if ok_time and ok_size else 1


if __name__ == "__main__":
    sys.exit(main())
