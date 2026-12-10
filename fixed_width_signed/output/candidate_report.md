# Candidate check report — fixed-width signed widening

- Generated: `2026-12-10T14:14:10`
- Lean: `Lean (version 4.33.1, x86_64-w64-windows-gnu, commit 819816b2e0a3bf405af45ae5c7af2491d8f5bee6, Release)` (`F:\GSB\batches\lowlevel-formal-20261209\tools\lean\lean-4.33.1-windows\bin\lean.EXE`)
- Overall: **PASS** — all candidate verdicts match the intended scope and the certificate is kernel-verified.

## Check budget (explicit)

| item | limit | used |
|:---|---:|---:|
| candidate checks (one Lean process each) | 20 | 18 |
| candidate checks remaining | — | 2 |
| certificate verification runs | 1 | 1 |
| total Lean invocations | — | 19 |
| per-candidate timeout | 30 s | — |
| certificate timeout | 180 s | — |
| wall time | global cap 600 s | 14.8 s |

## Delivered effective short step

- Candidate: `C01_chosen_rw_general`
- Tactic: `rw [BitVec.toInt_signExtend_of_le h]`
- Certificate theorem: `FixedWidthExercise.signed_widen_preserves` (proof `BitVec.toInt_signExtend_of_le h`)
- Standalone snippet for an independent session: `output\effective_short_step.lean`

This step applies the core lemma `BitVec.toInt_signExtend_of_le` with the local width bound `h : w ≤ W`; it closes the parameterized signed subgoal for every width, including 5, 8, 13 and 17 and any wider `W`.

## Candidate results

| ID | Short step / candidate | Context & scope | Expected | Kernel | Result |
|:---|:---|:---|:---|:---|:---|
| `C01_chosen_rw_general` | **`rw [BitVec.toInt_signExtend_of_le h]`**<br>Delivered short step: rewrite with the signed-widening lemma | current subgoal: arbitrary widths w ≤ W with the local bound h | accepted | ✅ accepted | kernel accepted (exit 0, no diagnostics) |
| `C02_exact_term_general` | `exact BitVec.toInt_signExtend_of_le h`<br>Same step in term mode (the certificate proof) | current subgoal: arbitrary widths w ≤ W with the local bound h | accepted | ✅ accepted | kernel accepted (exit 0, no diagnostics) |
| `C03_rw_width5_param` | `rw [BitVec.toInt_signExtend_of_le h]`<br>Chosen step on the width-5 parameterized instance | width 5, arbitrary wider W ≥ 5 | accepted | ✅ accepted | kernel accepted (exit 0, no diagnostics) |
| `C04_rw_width8_param` | `rw [BitVec.toInt_signExtend_of_le h]`<br>Chosen step on the width-8 parameterized instance | width 8, arbitrary wider W ≥ 8 | accepted | ✅ accepted | kernel accepted (exit 0, no diagnostics) |
| `C05_rw_width13_param` | `rw [BitVec.toInt_signExtend_of_le h]`<br>Chosen step on the width-13 parameterized instance | width 13, arbitrary wider W ≥ 13 | accepted | ✅ accepted | kernel accepted (exit 0, no diagnostics) |
| `C06_rw_width17_param` | `rw [BitVec.toInt_signExtend_of_le h]`<br>Chosen step on the width-17 parameterized instance | width 17, arbitrary wider W ≥ 17 | accepted | ✅ accepted | kernel accepted (exit 0, no diagnostics) |
| `C07_decide_general` | `decide`<br>Hint `decide` on the parameterized general goal | general goal with variable w, W | rejected | ❌ rejected | valid_only_at_concrete_width — Expected type must not contain free variables |
| `C08_decide_concrete_w5` | `decide`<br>Hint `decide` on the concrete width-5 sample (11101 → 32) | concrete width 5 only, target W = 32 | accepted | ✅ accepted | kernel accepted (exit 0, no diagnostics) |
| `C09_decide_concrete_w8` | `decide`<br>Hint `decide` on the concrete width-8 sample (11111101 → 16) | concrete width 8 only, target W = 16 | accepted | ✅ accepted | kernel accepted (exit 0, no diagnostics) |
| `C10_decide_concrete_w13` | `decide`<br>Hint `decide` on the concrete width-13 sample (→ 32) | concrete width 13 only, target W = 32 | accepted | ✅ accepted | kernel accepted (exit 0, no diagnostics) |
| `C11_decide_concrete_w17` | `decide`<br>Hint `decide` on the concrete width-17 sample (→ 32) | concrete width 17 only, target W = 32 | accepted | ✅ accepted | kernel accepted (exit 0, no diagnostics) |
| `C12_positive_three_w8` | `decide`<br>Small positive control `3#8` sign-extended to 16 | small positive value 3, width 8 → 16 | accepted | ✅ accepted | kernel accepted (exit 0, no diagnostics) |
| `C13_missing_local_bound` | `exact BitVec.toInt_signExtend_of_le hUpper`<br>Hint referencing the deleted local upper bound `hUpper` | current context has only `h : w ≤ W`; no `hUpper : W ≤ 16` | rejected | ❌ rejected | requires_deleted_local_constraint — Unknown identifier `hUpper` |
| `C14_zero_rewrite_on_signed_goal` | `rw [BitVec.zeroExtend_eq_setWidth]`<br>Unsigned/zero-extension rewrite aimed at the signed goal | signed goal mentions `signExtend`; candidate rewrites `zeroExtend` | rejected | ❌ rejected | other_signed_interpretation — Tactic `rewrite` failed: Did not find an occurrence of the pattern |
| `C15_omega_general` | `omega`<br>Brute `omega` on the BitVec signed-widening goal | general signed goal | rejected | ❌ rejected | tactic_does_not_know_bitvec — omega could not prove the goal: |
| `C16_simp_library_general` | `simp only [BitVec.toInt_signExtend_of_le h]`<br>Alternative short step: `simp only` with the lemma | current subgoal: arbitrary widths with the local bound | accepted | ✅ accepted | kernel accepted (exit 0, no diagnostics) |
| `C17_chosen_with_upper_bound` | `rw [BitVec.toInt_signExtend_of_le h]`<br>Chosen step in a context that still has `hUpper : W ≤ 16` | general goal plus an extra local upper bound | accepted | ✅ accepted | kernel accepted (exit 0, no diagnostics) |
| `C18_unsigned_zero_lemma` | `full proof`<br>Valid proof of the UNSIGNED zero-extension Nat goal | alternative interpretation: `(c.zeroExtend W).toNat = c.toNat` | accepted | ✅ accepted | kernel accepted (exit 0, no diagnostics) |

## Explicit results for out-of-scope candidates

The task requires candidates that only work under another width, another signed interpretation, or a deleted local constraint to receive explicit outcomes:

- **`C07_decide_general` — class `valid_only_at_concrete_width`**: kernel rejected. Hint `decide` on the parameterized general goal. Kernel decision cannot reduce free width variables; the hint that closes a displayed concrete bitmap cannot advance the parameterized subgoal. Kernel diagnostic: Expected type must not contain free variables
- **`C13_missing_local_bound` — class `requires_deleted_local_constraint`**: kernel rejected. Hint referencing the deleted local upper bound `hUpper`. The same-looking step from the earlier bounded context names a hypothesis that was removed; the kernel reports `Unknown identifier hUpper`. Kernel diagnostic: Unknown identifier `hUpper`
- **`C14_zero_rewrite_on_signed_goal` — class `other_signed_interpretation`**: kernel rejected. Unsigned/zero-extension rewrite aimed at the signed goal. This step belongs to the unsigned reading; the pattern is absent from the signed target, so it cannot advance the actual subgoal. Kernel diagnostic: Tactic `rewrite` failed: Did not find an occurrence of the pattern
- **`C15_omega_general` — class `tactic_does_not_know_bitvec`**: kernel rejected. Brute `omega` on the BitVec signed-widening goal. Linear arithmetic alone cannot relate `BitVec.toInt` and sign extension. Kernel diagnostic: omega could not prove the goal:
- **`C18_unsigned_zero_lemma` — class `valid_only_under_unsigned_interpretation`**: kernel accepted. Valid proof of the UNSIGNED zero-extension Nat goal. Explicit alternative result: this candidate closes the unsigned proposition but is not a proof of the signed subgoal. Kernel diagnostic: 

Concrete `decide` probes for widths 5/8/13/17 and the small positive control are recorded as accepted *scope-limited* facts (they are also baked into the certificate as kernel-decided auxiliary lemmas); none is promoted as the general step. Failed probes are isolated files and never modify `Cert/`.

## Certificate verification

- `Cert\FixedWidthCertificate.lean`: **VERIFIED** (exit 0, 827 ms, `sorryAx` present: False)
- Full kernel log: `output\certificate_check.log`
- Kernel bitmap table and axiom audit: `output/bitmap_table.md`

### Kernel table

| w | bitmap | unsigned | signed | signExtend32 signed | zeroExtend32 | zeroExtend32 signed |
|---:|:---|---:|---:|---:|---:|---:|
| 5 | `11101` | 29 | -3 | -3 | 29 | 29 |
| 8 | `11111101` | 253 | -3 | -3 | 253 | 253 |
| 13 | `1111111111101` | 8189 | -3 | -3 | 8189 | 8189 |
| 17 | `11111111111111101` | 131069 | -3 | -3 | 131069 | 131069 |

### Axiom footprint

- `FixedWidthExercise.bitmap5_signed`: none
- `FixedWidthExercise.bitmap8_signed`: none
- `FixedWidthExercise.bitmap13_signed`: none
- `FixedWidthExercise.bitmap17_signed`: none
- `FixedWidthExercise.w5_zero_extend32_big_positive`: none
- `FixedWidthExercise.w17_zero_extend32_big_positive`: none
- `FixedWidthExercise.signed_widen_preserves`: propext, Classical.choice, Quot.sound
- `FixedWidthExercise.zero_widen_preserves_nat`: propext, Quot.sound
- `FixedWidthExercise.negThreeCode_toNat`: propext, Quot.sound
- `FixedWidthExercise.w5_sign_extend32`: propext
- `FixedWidthExercise.w5_sign_ne_zero32`: propext
- `FixedWidthExercise.w17_sign_ne_zero32`: propext
- `FixedWidthExercise.positive_three_8_sign16`: propext
- `FixedWidthExercise.w5_preserves_any_wider`: propext, Classical.choice, Quot.sound
- `FixedWidthExercise.w17_preserves_any_wider`: propext, Classical.choice, Quot.sound
- `FixedWidthExercise.final_four_widths_claim`: propext

## Reproduce in an independent Lean session

```powershell
# Full budgeted check (candidates + certificate + reports)
powershell -ExecutionPolicy Bypass -File fixed_width_signed\verify.ps1

# Or directly with the Lean kernel:
lean fixed_width_signed\Cert\FixedWidthCertificate.lean
lean fixed_width_signed\output\effective_short_step.lean
```
