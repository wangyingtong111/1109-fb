# Segmented signed-correction lesson

An Alectryon + Coq course page that treats a signed correction stream as a
finite list of **segments**. Each segment owns its input list and its own
applicability condition, and the page records a concrete value plus a citable
proof state for every segment instead of only the grand total.

The same grand total can correspond to legally different conclusions:

* a nonempty segment whose corrections cancel internally;
* two nonzero segments that cancel each other;
* an empty segment that had no inputs at all;
* an inactive segment whose condition makes its claim vacuous.

Segment-local lemmas keep those cases distinguishable.

## Files

| File | Role |
| --- | --- |
| `SegmentedFolds.v` | General Coq theory for finite segments |
| `sandbox_driver.py` | SerAPI driver that runs the prover with a readable cwd |
| `build_lesson.py` | Generates Coq, evaluates each segment, caches evidence, emits the page |
| `render_html.py` | Self-contained HTML rendering of the report and proof states |
| `verify_lesson.py` | Re-opens a build and re-checks every segment from its evidence |
| `make_benchmark.py` | Generates 200 short local segments |
| `segments.example.json` | Small input covering every verdict shape |
| `test_segmented.py` | Behavioural test suite |

## Quick start

```powershell
# Compile the theory (embeds the logical library name).
coqc -Q segmented Segmented segmented\SegmentedFolds.v

# Build the example lesson.
.venv\Scripts\python.exe segmented\build_lesson.py `
  segmented\segments.example.json --out segmented\build

# Re-open the built page's evidence and re-verify every segment.
.venv\Scripts\python.exe segmented\verify_lesson.py segmented\build

# 200-segment benchmark.
.venv\Scripts\python.exe segmented\make_benchmark.py
.venv\Scripts\python.exe segmented\build_lesson.py `
  segmented\segments.bench200.json --out segmented\bench200

# Tests.
.venv\Scripts\python.exe -m pytest segmented\test_segmented.py -q
```

## Guarantees

* **General, for any finite segment list.** `total_is_concat_sum` in
  `SegmentedFolds.v` states that the segment-wise fold equals the single
  whole-stream fold; `all_hold_total_zero` is the only total-to-local
  implication, and `seg_holds_local` pins each verdict to its own fields.
* **Attribution.** Every generated lemma name contains the segment id, and
  each evidence file contains only that segment's code. A failure or an equal
  value in another segment cannot mark this segment.
* **Concrete values, including edge cases.** Empty segments, duplicated
  corrections and mutually-cancelling nonzero segments all get exact sums and
  either a proved `Lemma` or a proved `_denied` counterexample — never an
  `Admitted` claim.
* **Incremental evidence.** Each segment is stored under its own content hash.
  Changing one segment recomputes only that segment; untouched evidence files
  are not rewritten.
* **Re-openable verification.** `verify_lesson.py` recomputes sums and verdicts
  from the stored segment-owned inputs and conditions rather than trusting the
  report's flags, and detects tampered evidence.

## Sandbox note

In this environment the default working directory cannot be enumerated, so the
Coq toplevel cannot bind the `Coq.` library prefix. `sandbox_driver.py` starts
`sertop` with the toolchain root as working directory while keeping lesson
paths relative to the lesson directory.
