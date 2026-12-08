# CoqPyt obligation-owner scenario

Small, self-contained Coq fixtures for the declaration-scoped obligation
query API added to CoqPyt.  They need only Coq 8.20 and coq-lsp (no external
Coq libraries).

## Files

- `obligation_sample.v` — the main "before filling" sample: two tiny
  `Program Definition`s (`first_box`, `second_box`, each with two
  obligations) with the ordinary `Lemma first_box_bridge` sandwiched between
  them.  `first_box` obligation 1 is closed by a one-line automatic proof;
  `first_box` obligation 2 is the short obligation left open as the final
  command (the item the user fills).  The two definitions have textually
  identical obligation goal types, so identity must use owner + index, not
  goal text.
- `obligation_sample_done.v` — the completed sample; compiles with `coqc`
  and exposes both carrying definitions.
- `obligation_sample_modified.v` — post-edit state: `first_box`'s `S` branch
  changed to `S m + 0`, so Coq regenerates `first_box` obligation 2 with a new
  type/fingerprint and it is pending again.
- `obligation_user.v` — downstream file that imports the compiled completed
  library (`Require Import ObligationOwner.obligation_sample_done.`) and
  references `first_box`.
- `_CoqProject` — load-path mapping (`-Q . ObligationOwner`) for the
  compilable targets.

## Verify

From the repository root, with `coqc`, `coqtop` and `coq-lsp` on `PATH`:

```bash
python verify_obligation_owner.py
```

The script cross-checks the registry against real `coqc` results (before/after
compilation, the exact pending obligation name, and the cross-file import) and
exercises reverse-order queries, identical-goal disambiguation, fill/undo
identity, regeneration and scoped queries on a busy file.  The pytest suite
`coqpyt/tests/proof_file/test_obligation_owner.py` covers the same flow with
the real coq-lsp server; `coqpyt/tests/test_obligation_registry.py` is
server-free.

Manual Coq checks:

```bash
coqc obligation_sample.v            # fails: pending first_box_obligation_2
coqc obligation_sample_done.v      # succeeds
coqc -Q . ObligationOwner obligation_sample_done.v
coqc -Q . ObligationOwner obligation_user.v
```
