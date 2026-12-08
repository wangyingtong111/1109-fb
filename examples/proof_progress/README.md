# CoqPyt proof-progress checkpoint sample

This sample exercises the distinction between three stopping positions that a
single boolean `can_close_proof` cannot represent:

1. `main-active`: the existence proof still has a foreground goal.
2. `main-shelved`: the active area is empty, but `0 < 1` is on Coq's shelf and
   can be retrieved with `Unshelve`.
3. `main-ready`: the retrieved obligation is solved and the proof is ready for
   the original `Qed`.

The main fixture is `exists_progress.v`.  The shelf obligation is retrieved by
`Unshelve` and closed with `repeat constructor`; `successor_reference.v` then
references `exists_deferred_witness` in a separate `coqc` invocation.

Two additional caller outcomes are checked:

- `abandon_progress.v` uses `give_up`; CoqPyt reports a non-recoverable
  `given_up_obligations` blocker and the declaration is closed with
  `Admitted`.
- `proactive_exit_partial.v` is created by the verifier with an active goal
  and no closing command.  The CoqPyt session is closed deliberately; the
  caller conclusion is `PROACTIVE_SESSION_EXIT_WITH_ACTIVE_GOALS`, which is
  different from the abandoned-obligation conclusion.  A new
`next_short_theorem.v` session then starts and completes immediately.

Run the JSON verifier with a Coq/coq-lsp toolchain on `PATH`:

```sh
python examples/proof_progress/verify_progress_sample.py \
  --output /tmp/proof-progress-report.json
```

The script copies the fixtures to a temporary directory, drives them with real
CoqPyt/coq-lsp sessions, replays named checkpoint snapshots without issuing
new goal queries, and runs independent `coqc` checks.  It exits nonzero if any
assertion fails.

A completed run against `coq-lsp 0.2.4` and Coq/Rocq `coqc 8.20.1` is recorded
in `verification-summary.json` (with the full payload in
`verification-report.json`): all 17 assertions passed, all five independent
`coqc` commands returned zero, and three repeated reads of the old shelved
checkpoint added zero `proof/goals` RPCs.  The observed zero-based LSP positions
were `(line 10, character 2)` for the active conjunction, `(13, 2)` for
`shelf:0 < 1`, and `(15, 0)` for the ready state.

The reusable classification API is in `coqpyt.coq.progress`:

```python
from coqpyt.coq.progress import ProgressStatus, progress_from_goal_answer

report = progress_from_goal_answer(proof_file.current_goals, "checkpoint-1")
if report.status is ProgressStatus.SHELVED_OBLIGATIONS:
    print(report.shelved_obligations[0].goal_type)
```

`ProofFile.progress` returns the same report for the current position, while
`ProofProgressTracker` stores immutable named observations for later replay.
