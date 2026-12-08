"""
Incremental checking of a Lean exercise file across revisions.

Run with the project's virtualenv:

```bash
python examples/incremental_checking.py
```

The checker stores results on disk, so an unrelated edit in another section reuses
every previous conclusion instead of re-elaborating the whole file.
"""

from pathlib import Path

from lean_interact import CheckStatus, IncrementalChecker, LeanREPLConfig

REPL_PATH = r"E:\GSB\lowlevel-formal-20261209\tools\lean-interact-repl"

INITIAL = """def boundary (n : Nat) : Nat := n + 1

theorem lemma_one (n : Nat) : boundary n = n + 1 := rfl

theorem lemma_two (n : Nat) : boundary n = n + 1 := by
  unfold boundary
  rfl
"""

UNRELATED_COMMENT = "-- unrelated documentation note\n" + INITIAL

BOUNDARY_CHANGED = INITIAL.replace("n + 1", "n + 2", 1)

PROOFS_FIXED = """def boundary (n : Nat) : Nat := n + 2

theorem lemma_one (n : Nat) : boundary n = n + 2 := rfl

theorem lemma_two (n : Nat) : boundary n = n + 2 := by
  unfold boundary
  rfl
"""


def summarize(report):
    print(f"\n=== revision {report.revision_label} ({report.lean_requests} Lean requests) ===")
    print("re-checked:", report.checked_names)
    print("reused:    ", report.reused_names)
    print("unchecked: ", report.unchecked_names)
    print("removed:   ", report.removed_names)
    for name, result in report.declarations.items():
        origin = f"reused from {result.reused_from}" if result.reused_from else "freshly checked"
        print(f"  - {name}: {result.status.value} ({origin})")


def main():
    workdir = Path("tmp_incremental_example")
    workdir.mkdir(exist_ok=True)
    lean_file = workdir / "Exercise.lean"
    storage = workdir / "incremental_state.json"
    lean_file.write_text(INITIAL, encoding="utf-8")

    config = LeanREPLConfig(local_repl_path=REPL_PATH, build_repl=False)
    with IncrementalChecker(config, storage) as checker:
        summarize(checker.check_full_file(lean_file, revision_label="r0"))
        summarize(checker.check_file(lean_file, source=UNRELATED_COMMENT, revision_label="r1"))
        summarize(checker.check_file(lean_file, source=BOUNDARY_CHANGED, revision_label="r2"))
        summarize(checker.check_file(lean_file, source=PROOFS_FIXED, revision_label="r3"))

        assert all(
            result.status is CheckStatus.VALID
            for result in checker.check_file(lean_file, source=PROOFS_FIXED, revision_label="r4").declarations.values()
        )


if __name__ == "__main__":
    main()
