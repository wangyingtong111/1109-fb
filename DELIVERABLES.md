# Task deliverable — fixed-width signed widening

All work for the fixed-width integer exercise lives in
[`fixed_width_signed/`](fixed_width_signed/README.md).

- Certificate (independent Lean 4.33 kernel check, core `BitVec` only):
  `fixed_width_signed/Cert/FixedWidthCertificate.lean`
- Budgeted stepwise candidate checker (stdlib Python):
  `fixed_width_signed/tools/step_prover.py`
- One-command verification:
  `powershell -ExecutionPolicy Bypass -File fixed_width_signed\verify.ps1`
- Evidence reports:
  - `fixed_width_signed/output/candidate_report.md` — 18 candidates, verdicts,
    trap classes, explicit 20-check budget (18 used)
  - `fixed_width_signed/output/candidate_report.json` — machine-readable results
  - `fixed_width_signed/output/bitmap_table.md` — kernel-produced 5/8/13/17 table
    and axiom audit
  - `fixed_width_signed/output/certificate_check.log` — fresh-kernel log
  - `fixed_width_signed/output/effective_short_step.lean` — delivered short step
  - `fixed_width_signed/output/run_summary.json` — `PASS` summary

The effective short step is
`rw [BitVec.toInt_signExtend_of_le h]`, which proves
`(c.signExtend W).toInt = c.toInt` from `h : w ≤ W` for all widths, while the
width-only `decide`, unsigned zero-extension, deleted-`hUpper`, and
positive-only candidates are recorded with explicit kernel results.
