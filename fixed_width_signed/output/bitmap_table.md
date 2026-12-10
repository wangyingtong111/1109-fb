# Kernel-produced bitmap evidence

Source: `Cert/FixedWidthCertificate.lean` `#eval` table; checked with Lean (version 4.33.1, x86_64-w64-windows-gnu, commit 819816b2e0a3bf405af45ae5c7af2491d8f5bee6, Release).
Numbers below are emitted by the Lean kernel/evaluator during the independent
certificate run (see `certificate_check.log`), not computed by this Python tool.

| width `w` | raw bitmap | unsigned `toNat` | signed `toInt` | `signExtend 32`.toInt` | `zeroExtend 32`.toNat | `zeroExtend 32`.toInt |
|---:|:---|---:|---:|---:|---:|---:|
| 5 | `11101` | 29 | -3 | -3 | 29 | 29 |
| 8 | `11111101` | 253 | -3 | -3 | 253 | 253 |
| 13 | `1111111111101` | 8189 | -3 | -3 | 8189 | 8189 |
| 17 | `11111111111111101` | 131069 | -3 | -3 | 131069 | 131069 |

Certificate kernel check: **PASS** (exit 0, no diagnostics, no `sorryAx`).

## Axiom audit (`#print axioms`)

| declaration | axioms |
|:---|:---|
| `FixedWidthExercise.bitmap5_signed` | none (kernel-decided) |
| `FixedWidthExercise.bitmap8_signed` | none (kernel-decided) |
| `FixedWidthExercise.bitmap13_signed` | none (kernel-decided) |
| `FixedWidthExercise.bitmap17_signed` | none (kernel-decided) |
| `FixedWidthExercise.w5_zero_extend32_big_positive` | none (kernel-decided) |
| `FixedWidthExercise.w17_zero_extend32_big_positive` | none (kernel-decided) |
| `FixedWidthExercise.signed_widen_preserves` | `propext`, `Classical.choice`, `Quot.sound` |
| `FixedWidthExercise.zero_widen_preserves_nat` | `propext`, `Quot.sound` |
| `FixedWidthExercise.negThreeCode_toNat` | `propext`, `Quot.sound` |
| `FixedWidthExercise.w5_sign_extend32` | `propext` |
| `FixedWidthExercise.w5_sign_ne_zero32` | `propext` |
| `FixedWidthExercise.w17_sign_ne_zero32` | `propext` |
| `FixedWidthExercise.positive_three_8_sign16` | `propext` |
| `FixedWidthExercise.w5_preserves_any_wider` | `propext`, `Classical.choice`, `Quot.sound` |
| `FixedWidthExercise.w17_preserves_any_wider` | `propext`, `Classical.choice`, `Quot.sound` |
| `FixedWidthExercise.final_four_widths_claim` | `propext` |
