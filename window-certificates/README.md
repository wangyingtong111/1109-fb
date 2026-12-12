# Bound zero conclusions for sampled windows

This directory contains a dependency-free Lean 4.33 model for turning a
globally proved nonnegative zero sum into reusable, index-preserving member
zero conclusions.  It also records signed cancellation conflicts, independent
subinterval certificates, empty boundaries, missing-scope isolation, and
order/partition equivalence.

## Files

- `WindowCertificates.lean`: definitions, theorems, proof-bearing certificates,
  executable analysis records, and concrete fixtures.
- `WindowCertificatesCheck.lean`: a clean-session consumer that imports the
  library and checks the required examples with `decide`, `#check`, and
  `#eval`.
- `bench_window_records.py`: standard-library generator/reader benchmark for
  200 short inputs and bound interval conclusions.
- `lakefile.lean`, `lean-toolchain`: optional Lake build for Lean 4.33.1.

## Core contract

A raw sample is `Entry { index : Nat, value : Int }`.  The list order is the
read order; `index` is the original subscript and repeated entries remain
separate list elements.

The central theorem is:

```lean
theorem allZeroOfSumZeroAndNonnegative
    {values : List Int}
    (nonnegative : ∀ value ∈ values, 0 ≤ value)
    (sumZero : values.sum = 0) :
    ∀ value ∈ values, value = 0
```

`NonnegativeZeroCertificate window` packages the existing premise, the real
total, and the reusable member-zero proof.  Use
`NonnegativeZeroCertificate.zeroAt` when the next Lean declaration needs one
original member.  `NonnegativeZeroCertificate.indexedZeroMembers` returns
`(originalIndex, 0)` for every entry, preserving order, length, indices, and
duplicates.

A sum of zero alone does not create this certificate.  The signed
positive/negative fixture `signedCancellationWindow` has total `0`, but
`signedCancellation_not_nonnegative` and
`signedCancellation_not_all_zero` remain provable.  `ZeroConflict` and
`ConflictRecord` retain the real total, the earliest nonzero read-order fact,
the zero prefix, and the first negative correction.

## Intervals and scope

- `Segment.emptyBoundary` gives an explicit empty interval with total `0`
  and a vacuous member-zero boundary.
- `Segment.missingRange` records a gap; conclusions stay tied to the listed
  known entries and the declared scope.
- `CompositeWindow.segmentCertificate` shares a parent certificate with any
  member segment while retaining that segment's own range and entries.
- `CompositeWindow.certificateOfSegments` assembles independently closed
  child certificates into a parent certificate.
- `markSegmentMissing` changes only the selected segment;
  `markSegmentMissing_other_unchanged` proves other segments remain present
  and unchanged.
- `certificate_transport_perm` transports a certificate across reordering or
  equivalent partitions represented by `List.Perm`.
- `compareWindowFacts` compares member multisets, totals, scopes, and premises
  separately.  Equal numeric totals do not make a nonnegative zero
  certificate equivalent to a signed-cancellation conflict.

The original sum-only usage remains available as `Window.total` and
`Segment.total`; the certificate layer is additive.

## Verification

Build the library with Lake:

```powershell
cd window-certificates
lake build
lake build WindowCertificatesCheck
```

Or compile directly in a clean Lean process:

```powershell
cd window-certificates
lean -o WindowCertificates.olean WindowCertificates.lean
$env:LEAN_PATH = (Get-Location).Path
lean WindowCertificatesCheck.lean
```

The check file contains no `sorry` and exits successfully.  Its `#eval` output
shows the nonnegative duplicate window producing
`[(1, 0), (2, 0), (2, 0)]`, while the signed `[2, -2]` window reports a
conflict at read position `0` / original index `10` and first negative at
position `1` / original index `11`.

Run the record benchmark:

```powershell
python bench_window_records.py
```

Observed local result on the provided Windows/Lean 4.33.1 environment:

```text
records=598 counts={'input': 200, 'closed_interval': 200, 'conflict': 66,
'interval_zero_conclusion': 99, 'missing_interval': 33}
size_bytes=150340 (146.8 KiB; limit 12 MiB)
read_validate_seconds≈0.012 (limit 15s)
benchmark OK
```

The generated JSONL record file is written under `.bench/` by default and is
regenerated on each run.
