# Ordered-table goal recovery fixture

This small Lean 4 project is the exercise used by the recovery acceptance
walkthrough.  It uses the same `leanprover/lean4:v4.33.1` toolchain as
PyPantograph.

The source contains:

- `OrderedTable.Sorted`: a recursive ordered-list predicate.
- `OrderedTable.insertOrdered`: insertion into an ordered `List Nat`.
- `OrderedTable.insert_sorted_goal`: the unresolved ladder lemma.
- `OrderedTable.insert_length_goal`: a second named goal used for parallel
  recovery isolation checks.

## Run the end-to-end walkthrough

From the repository root:

```sh
python examples/ordered_recovery_demo.py
```

The script creates temporary copies of this project, archives two records under
the same name in one session, changes only an unrelated declaration in one
copy, changes `OrderedTable.Sorted` in another copy, reads a legacy unattested
pickle, and restores two named goals in parallel.  It also completes the
ordered proof through Pantograph and checks the generated completed file with
the real Lean executable.

## Run the regression tests

```sh
python -m pytest -q pantograph/test_recovery.py
```

The tests launch the bundled Pantograph REPL through ordinary pipes.  They use
an in-repository temporary work root and do not require network access.

## Python API

```python
from pathlib import Path
from pantograph.recovery import ArchiveStore, GoalRecoveryService, ReplClient

project = Path("examples/ordered_recovery")
store = ArchiveStore(project / ".goal-archives")
service = GoalRecoveryService(store)

with ReplClient(project) as backend:
    backend.process_source(project / "OrderedTable.lean")
    info = backend.inspect("OrderedTable.insert_sorted_goal")
    started = backend.start_goal(info["type"]["pp"])
    record = service.archive(
        name="ordered_insert_sorted",
        state=started["stateId"],
        target_declaration="OrderedTable.insert_sorted_goal",
        source_file=project / "OrderedTable.lean",
        backend=backend,
        project_root=project,
    )

restored = service.restore(record_id=record.record_id)
print(restored.status)  # verified, unverified, mismatch, not_found, or error
```

New records contain an immutable `record.json` sidecar, the native Pantograph
`goal.pickle`, declaration-level source/semantic fingerprints, toolchain
metadata, and a shared source-file cache.  A raw `goal.save` file without a
sidecar is read through `GoalRecoveryService.restore_legacy` and reported as
`unverified`; opening the pickle alone is never treated as proof that the
current work tree has the same obligation.

The command-line entry point is:

```sh
python -m pantograph.recovery verify --store <archive-store> --record-id <record-id> --project <project>
python -m pantograph.recovery legacy <goal.pickle> --project <project>
python -m pantograph.recovery parallel --store <archive-store> --record-id <id-a> --record-id <id-b>
```

`verify` exits `0` for `verified`, `2` for `mismatch`, `3` for `not_found`,
and `4` for other errors.
