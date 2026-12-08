# Course coverage annotation for the Coq section (task 74946)

This directory adds a self-contained Python annotation service around real
`coqc` compilation for the Coq course section in [`course/`](course/README.md).
It reports, for each requested declaration in *this* run, whether the kernel
actually checked it (`checked`), where Coq stopped after an error (`error`),
and which intervals were never accessed (`not_accessed`), including execution
results for `Compute`/`Eval` examples.

## What was delivered

- `course/bounded_count_course.v` — the course section: passing proof,
  computation examples, the preserved non-strict boundary premise with its
  adjacent proof, the new bounded-count lemma `step_stays_within_bound`
  (`count < bound -> count + 1 <= bound`), the equality-boundary control,
  same-named declarations in two modules, the deliberate error exercise, and
  successor short proofs after the error.
- `course/module_contrast.v` and `course/module_contrast_split.v` — same
  declaration name in different namespaces; the split file places an error
  between the namespaces so only the visited one can be reported checked.
- `course/versions/span_{pass,fail,recover}.v` — pass / fail / recover
  versions of one short document for the no-stale-cache requirement.
- `course/coverage-report.example.json` — a real JSON coverage report for the
  main section (`verdict: stopped_at_error`; 17 checked, 1 error, 3
  not_accessed).
- `course_coverage/` — the Python package: scanner (`scanner.py`), bounded
  coqc runner with diagnostic/compute parsing (`coq_runner.py`),
  content-addressed cache (`cache.py`), coverage classifier and report
  (`analyzer.py`), stdlib HTTP service with request/memory caps
  (`service.py`), CLI (`cli.py`), end-to-end self-check (`demo.py`), and
  independent compilation verification (`verify.py`).
- `tests/test_course_coverage.py` — 17 unittest/pytest cases (scanner,
  classification state machine with a fake checker, cache isolation, real
  coqc course scenarios, three-version CLI subprocesses over a shared cache,
  range/window bounds, HTTP 200/413, independent verification).
- `scripts/verify_course.py` — runs the independent coqc checks.

## Reproduce

```powershell
# Full self-checking scenario (19 assertions)
.\.venv\Scripts\python.exe -B -m course_coverage demo

# Independent Coq compilation evidence (9 checks)
.\.venv\Scripts\python.exe -B scripts\verify_course.py

# Test suite (17 tests; uses the installed coqc 8.20.1 on PATH)
.\.venv\Scripts\python.exe -B -m pytest tests\test_course_coverage.py -q

# Annotate the section as JSON
.\.venv\Scripts\python.exe -B -m course_coverage annotate `
  course\bounded_count_course.v --format json `
  --target step_stays_within_bound --target exercise_broken_advance `
  --target successor_double_zero --target CourseAlpha.bounded_step

# Bounded loopback service
.\.venv\Scripts\python.exe -B -m course_coverage serve --port 8765
```

Verified in this workspace with Coq 8.20.1: `demo` 19/19 checks pass,
`scripts/verify_course.py` 9/9 independent compilation checks pass, and the
pytest suite is 17/17 green. See [`course/README.md`](course/README.md) for
the coverage schema, status semantics, resource limits, and the
content-addressed cache guarantee across pass/fail/recover versions.
