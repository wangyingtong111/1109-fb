# Rigid-candidate retention evidence

This directory contains the reproducible acceptance evidence for the
rank-aware rigid-body candidate work in `pyamg/aggregation/rigid_candidates.py`
and the Python entry `bench/rigid_candidate_audit.py`.

## Files

- `rigid_candidate_audit.json` / `.md`: release double-precision run for the
  small three-role mesh and its one-level refinement.
- `rigid_candidate_audit_asan.json` / `.md`: the same continuous audit with
  AddressSanitizer-instrumented PyAMG C++ extensions loaded.
- `asan-rigid-audit.log`: stdout from the ASan audit. It contains the three
  success lines and no `AddressSanitizer`, runtime error, leak, or summary
  diagnostic.
- `asan-build-manifest.json`: toolchain, Meson/ASan options, 18 compile/link
  commands, exit statuses, and SHA-256 hashes for the ASan extensions.
- `asan-build.commands.txt` and `asan-build-commands.status.txt`: exported
  Ninja commands and their sequential execution status.

## Measured acceptance values

| scale | retained coarse DOFs | max tentative rigid reconstruction | max smoothed-transfer reconstruction | C++ `fit_candidates` error |
|---|---:|---:|---:|---:|
| small, 7 nodes / 14 DOFs | 8 | `1.71e-11` | `6.04e-12` | `0.00e+00` |
| refined one level, 20 nodes / 40 DOFs | 11 | `1.51e-10` | `8.27e-11` | `1.14e-17` |

Both scales include a one-node degenerate aggregate retaining two local
displacement directions, a `1e-7` near-degenerate edge retaining all three
rigid directions, a regular aggregate, and an empty aggregate. A separate
zeroed-candidate aggregate has rank zero while the neighboring near-degenerate
and regular aggregates remain active and the subsequent solver returns finite
vectors.

All 23 checks in each JSON report pass, including the `1e-8` reconstruction
threshold, aggregate renumbering, candidate scaling by `1e-12`/`1`/`1e9`,
explainable invalid/non-finite directions, finite solver trajectories, and
sparse storage proportional to retained rank.

## Reproduction

Release run from the repository root:

```powershell
.\.venv\Scripts\python.exe -B -u bench\rigid_candidate_audit.py --maxiter 160
```

The ASan artifacts were produced with clang 23.1.7 and
`-Db_sanitize=address -Db_lundef=false`. On this Windows LLVM runtime,
LeakSanitizer is unavailable, so the run used:

```powershell
$env:PYAMG_RIGID_ASAN = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:OMP_NUM_THREADS = '1'
$env:MKL_NUM_THREADS = '1'
$env:ASAN_OPTIONS = 'detect_leaks=0:abort_on_error=1:symbolize=1:halt_on_error=1'
```

The environment-provided build helper is `gsb-pyamg-build --asan`; the manifest
records the equivalent command-level build used when the agent sandbox could
not create the helper's global `scratch/native-builds` directory. The audit
uses the native C++ `pyamg.amg_core.smoothed_aggregation.fit_candidates` path
and PyAMG Gauss-Seidel cycling; its rank reveal uses a dependency-free
scale-relative pivoted MGS-QR path so the ASan process does not enter an
uninstrumented OpenBLAS/LAPACK SVD path.
