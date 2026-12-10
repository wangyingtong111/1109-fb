# Fixed-width signed widening — certificate & budgeted step checker

This package delivers the requested solution for the fixed-width integer
exercise: the same raw bitmap is shown at two theorem sites (an
interpretation-free sampling-code discussion and the signed-magnitude goal),
and the work below makes the adopted numerical meaning explicit, proves the
faithful widening step, and records every candidate short step with an
explicit checking budget and kernel verdict.

Everything is checked by the real Lean 4.33.1 kernel using only the core
library (`BitVec`); no Mathlib, network access or LSP state is required.

## Adopted proposition

The finite-width input is the raw bitmap `BitVec w` for
`w ∈ {5, 8, 13, 17}`. The "same class of negative numbers" is the w-bit
two's-complement encoding of `-3`, i.e. the bitmap whose unsigned number is
`2^w - 3` (pattern `111...1101`):

| width `w` | raw bitmap | unsigned `toNat` | signed `toInt` | `signExtend 32` → signed | `zeroExtend 32` → signed |
|---:|:---|---:|---:|---:|---:|
| 5  | `11101`               | 29      | -3 | -3 | 29      |
| 8  | `11111101`            | 253     | -3 | -3 | 253     |
| 13 | `1111111111101`      | 8189    | -3 | -3 | 8189    |
| 17 | `11111111111111101`  | 131069  | -3 | -3 | 131069  |

Interpretations are deliberately distinct and both valid for the same
width-`w` code:

- signed meaning: `BitVec.toInt` (two's complement); faithful widening is
  `BitVec.signExtend W` under the local bound `w ≤ W`;
- unsigned meaning: `BitVec.toNat`; the corresponding widening is
  `BitVec.zeroExtend W`, which preserves the raw code and turns each negative
  sample into the large positive `2^w - 3` after widening.

The general short lemma is

```lean
theorem signed_widen_preserves {w W : Nat} (h : w ≤ W) (c : BitVec w) :
    (c.signExtend W).toInt = c.toInt :=
  BitVec.toInt_signExtend_of_le h
```

and the delivered effective short tactic step is

```lean
rw [BitVec.toInt_signExtend_of_le h]
```

It closes the actual parameterized subgoal for arbitrary widths, including
5/8/13/17 and any wider `W`. The certificate also proves, for each required
width, arbitrary-`W` instantiations (`w5_preserves_any_wider`, …) so closing
the concrete W = 32 cases does not pin the argument to one width.

## Files

- `Cert/FixedWidthCertificate.lean` — the reviewable certificate: Site A
  (raw sampling codes, shared bitmaps, interpretation readings), Site B
  (the short widening lemma, auxiliary lemmas, the four-width signed vs
  zero-extension claims and kernel discrimination), a kernel-emitted `ROW`
  table and a `#print axioms` audit.
- `tools/step_prover.py` — stdlib-only stepwise candidate checker. Renders
  each candidate into an isolated probe under `output/probes/`, runs `lean`
  with a declared budget and per-check timeout, classifies the kernel
  diagnostic, verifies the certificate in a fresh process, and writes the
  reports. Failed candidates never touch `Cert/`.
- `verify.ps1` — one-command Windows entry point.
- `output/candidate_report.md` / `candidate_report.json` — per-candidate
  verdicts, trap classes, budget usage, chosen step and diagnostics.
- `output/bitmap_table.md` — kernel-produced table plus axiom audit.
- `output/certificate_check.log` — raw independent kernel run.
- `output/effective_short_step.lean` — the delivered short step as a standalone
  probe that can be checked in any independent Lean session.
- `output/run_summary.json` — machine-readable PASS/FAIL summary and budget.

## Reproduce

```powershell
# From the repository root (uses .venv Python when present):
powershell -ExecutionPolicy Bypass -File fixed_width_signed\verify.ps1

# Or directly:
.\.venv\Scripts\python.exe fixed_width_signed\tools\step_prover.py all
```

Subcommands: `probe` (candidate checks only), `cert` (certificate only).
Override the Lean binary with `LEAN_BIN=C:\path\to\lean.exe` or `--lean`.

Independent Lean session, no tooling needed:

```powershell
lean fixed_width_signed\Cert\FixedWidthCertificate.lean
lean fixed_width_signed\output\effective_short_step.lean
```

A clean run exits 0 and prints the four `ROW` lines and the axiom audit;
the checker additionally fails if any `error:` diagnostic or `sorryAx`
appears.

## Candidate results and the trap taxonomy

The budget is explicit in `output/candidate_report.json`: at most 20 candidate
checks (this suite uses 18), 30 s per check, 180 s for the certificate,
600 s global; the run performs 19 Lean invocations in about 15 s.

- Effective step (C01/C02/C16): the `BitVec.toInt_signExtend_of_le h`
  application/rw/simp closes the general signed goal and all four width
  parameterizations (C03–C06), and survives an extra local bound `W ≤ 16`
  (C17).
- Width-only decoy (C07): `decide` fails on the variable-width goal
  ("Expected type must not contain free variables"), while the same `decide`
  closes each displayed concrete bitmap (C08–C11). Those are legitimate
  auxiliary facts in the certificate but do not advance the general subgoal.
- Positive-only control (C12): `3#8 → 16` closes by `decide` because sign
  and zero extension coincide for small positives.
- Deleted local constraint (C13): a hint naming `hUpper` fails with
  `Unknown identifier 'hUpper'` in the real context.
- Wrong interpretation (C14/C18): rewriting `zeroExtend` inside the signed
  goal fails (pattern absent); the unsigned lemma C18 is accepted only for
  the alternative `toNat`/zero-extension proposition and is explicitly
  marked out of scope for the signed target.
- Brute force (C15): `omega` alone cannot relate `BitVec.toInt` to
  sign extension.

## Axiom note

The certificate uses no `sorry`/`admit` and the log contains no `sorryAx`.
The raw sample readings `bitmap{5,8,13,17}_signed` and some zero-extension
facts are kernel-decided with no axioms; other concrete `decide`/`rfl`
facts and the general library lemma report the standard Lean foundation
axioms (`propext`, and in some proofs `Classical.choice`/`Quot.sound`). The
full per-declaration footprint is in `output/bitmap_table.md` and
`output/certificate_check.log`. The kernel independently checks every proof
term and distinguishes the signed `-3` samples from the zero-extended large
positives via the proved `w*_sign_ne_zero32` inequalities.
