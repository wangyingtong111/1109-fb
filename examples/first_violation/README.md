# FirstViolation — verified first-failure tracking over measurement records

This example contains a self-contained Lean 4 development
([`FirstViolation.lean`](FirstViolation.lean), no imports beyond the Lean core
library) and a Python driver
([`verify_first_violation.py`](verify_first_violation.py)) that checks it
interactively through LeanInteract.

## The Lean development

For a decidable condition `p : α → Bool` over measurement records:

* `allPass p xs` — the original overall boolean verdict (usage unchanged).
* `firstViolation p xs : Option (Nat × α)` — the first member failing `p`,
  together with its *true* index; `none` when there is no failing member.
* `PrefixValid p xs k` — retained evidence that every member strictly before
  position `k` still satisfies `p`.
* `Report p xs` / `evaluate p xs` — a per-condition evidence bundle: different
  conditions keep separate evidence identities, even when both overall
  verdicts are `false`.
* `evaluateBatch p batch` — independent per-round evaluation of a batch of
  inputs.

Key theorems (each an independent closed claim):

* `firstViolation_spec` — the delivered position is the true index of a
  failing member, and the whole prefix before it still passes.
* `allPass_eq_true_iff_no_violation` — a clean run is exactly an overall pass.
* `firstViolation_append`, `prefixValid_append` — two verified contiguous
  fragments, joined in their actual order, keep the prefix and the
  first-failure position; other general statements can rely on this directly.
* `prefixValid_set_of_firstViolation` — an edit at or after the old failure
  point keeps the previously confirmed prefix evidence valid.
* `evaluateBatch_getElem?` — each batch round keeps its own claimed position,
  independently of the other rounds.

## The Python driver

```bash
python verify_first_violation.py
```

demonstrates, through the REPL:

1. overall evaluation of the whole development in a clean session, plus
   interactive `#eval` queries on short inputs;
2. sequential confirmation of every closed state, and re-verification of key
   claims in fresh sessions;
3. failure isolation: one broken claim neither invalidates nor blocks the
   already confirmed results;
4. incremental updates: an edit after the old failure point reuses the
   confirmed prefix environment, and only the affected suffix is
   re-elaborated.

By default the driver downloads a REPL automatically. To use a prebuilt one:

```bash
LEAN_INTERACT_LOCAL_REPL=/path/to/repl LEAN_INTERACT_LAKE=/path/to/lake \
    python verify_first_violation.py
```

The same checks are available as unit tests in
[`tests/test_first_violation.py`](../../tests/test_first_violation.py).