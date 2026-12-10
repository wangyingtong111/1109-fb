# Sensor availability evidence course

This directory contains an Alectryon/Coq course for checking whether a set of
sensor positions can join the next stage.

## Semantics

- `all_ready_b` is the ordinary Boolean `forallb` interface. It returns `true`
  for `[]` and for a non-empty list whose readings are all true.
- `Observation` and `CanJoinNext` require a non-empty member list plus
  member-local proofs that each relevant reading is true.
- `Report` has four visibly distinct outcomes: `EMPTY`, `ALL_PASSED`,
  `FAILED`, and `PENDING`.
- `FAILED` carries the concrete first failing position, its membership proof,
  and a `ready position = false` certificate.
- `PENDING` marks an existing claim whose evidence declaration is not closed;
  the other blocks remain fully checked.
- Every generated case has a unique module, case ID, member list, readiness
  match, and certificate context. Two blocks with the same Boolean reading do
  not share member data or premises.

## Run

From the repository root with the prepared virtual environment:

```powershell
.venv\Scripts\python.exe -m sensor_course verify
.venv\Scripts\python.exe -m sensor_course build
.venv\Scripts\python.exe -m sensor_course reopen case-0002
```

`verify` generates 200 deterministic inputs, annotates them through Alectryon's
SerAPI driver, parses the Coq report lines, and checks the 15-second and
12 MiB budgets. `build` also renders `build/course.html`. `reopen` runs one
short exercise in a fresh SerAPI session and independently rechecks its
evidence.

The pytest coverage is in `sensor_course/tests/test_sensor_course.py`.

## Generated evidence

- `build/corpus.json`: the 200 inputs and expected outcomes.
- `build/corpus.chunks.json`: exact Coq chunks sent to Alectryon.
- `build/alectryon-annotations.json`: Alectryon sentence, message, and goal
  annotations.
- `build/results.json`: per-case parsed reports, checks, timings, and sizes.
- `build/course.html`: browsable Alectryon course with the canonical empty,
  two all-passed, failed, and pending blocks.

The core Coq model is `SensorAvailability.v`; it compiles with the prepared
Coq/Rocq 8.20 toolchain and is also used as the shared prelude in every batch.
