# Remove the First Occurrence

## Operation

`removeFirst l a` removes only the **first** element of `l` equal to `a`.

* If `a` is absent, `l` is returned unchanged (this also covers `l = []`).
* If `a` occurs several times, only one copy is removed; later copies and the
  relative order of every surviving record are preserved.
* Repeated calls each act on their own input: removing `a` then `b` is the
  same as removing `b` then `a`.

This deliberately differs from the "remove every equal element" shortcut,
which only looks correct when the target happens to occur once, and from a
length-only count, which cannot show that the surviving records kept their
order.

## Files

* `RemoveFirst.lean` — the definition and the general theorems, plus concrete
  evaluations including the zero target, repeated targets, a missing target
  and the empty list. No `sorry` / `admit`.
* `verify.py` — the course entry point. It drives Pantograph (Lean 4) to
  re-check the theorems, the membership queries and the exact resulting lists,
  then runs a deterministic batch of at most 200 short targets against an
  independent Python reference model.
* `verification-report.json` — written by the verifier; holds the accepted
  results and any rejection report.

## Re-check

From the repository root, with the project virtual environment:

```sh
.venv/Scripts/python.exe exercises/remove-first/verify.py
```

The process exits `0` only when every theorem and every batch case is
accepted. A failed theorem, a wrong evaluation, a `sorry`, or a run over
15 seconds flips `accepted` to `false` (exit code `1`) and records the reason.
The check is deterministic and starts a fresh Pantograph server, so the same
conclusion is reproduced in a clean session.

## Proven contract

* `removeFirst_of_not_mem` — absent target, no deletion event.
* `length_removeFirst_of_mem` — present target, length drops by exactly one.
* `removeFirst_comm` — two successive removals commute.
* `mem_iff_length_removeFirst_lt` — the membership query ("was it found?")
  matches whether the length changed.
* `removeFirst_eq_erase` — the definition agrees with the kernel's
  first-occurrence `List.erase`.
