# Singular-patch overlapping Schwarz for multi-material diffusion

A self-contained Python solver for a 1D multi-material diffusion problem in
which one overlapping Schwarz patch sits entirely inside an insulated cavity
and therefore has **no unique local solution**, while the global problem stays
solvable because another region carries a fixed (Dirichlet) boundary.

## Model

12 nodes, 11 linear elements, unit spacing:

```
   insulated cavity        weak wall                     fixed boundary
  0-----1-----2          3-----4-----...-----10-----11
  |<-- P0 -->|  kappa=1e-3                          u_11 = 2.5
```

- The wall element `(2,3)` has conductivity `1e-3`, far below the bulk
  conductivities, so the cavity is nearly adiabatic.
- The cavity patch `P0 = [0,1,2]` is assembled as a **local Neumann operator**
  over its internal edges only. It is exactly singular (smallest eigenvalue
  `~2e-16`, a constant null mode) and has no unique local solve.
- Every other patch is a principal sub-matrix of the globally assembled
  matrix and is symmetric positive definite.
- The global free-DOF matrix is SPD (smallest eigenvalue `~3.3e-4`), so the
  full problem has a unique direct solution.

## How the singular patch is handled

Each local system gets a rank-revealing eigen-decomposition. Eigenvalues at or
below `RANK_TOL * lambda_max` define a numerical null space, and the local
correction is the **minimum-norm pseudoinverse** solution, i.e. the gauge is
pinned to zero projection onto the null vector. This is a reproducible
convention, not an invented value.

The unresolvable constant mode is reported explicitly:

```
P0: RANK DEFICIENT 2/3, null-space component norm 6.928e-01 ...
    pseudoinverse correction accepted with zero-null gauge;
    the missing constant mode is not locally determinable
```

Because a singular patch cannot fix its own mean, the smoother adds a
one-dimensional **coarse correction** over the cavity constant basis. The mean
is then driven through the overlap with the full-rank neighbours `P1`/`P2`.
Normal-region residuals and the boundary flux are unaffected (see
`results/summary.json`).

## Patch cover

- `P0 = [0,1,2]` is the singular cavity patch; node `0` is covered only by it.
- `P1 = [1,2,3,4]` and `P2 = [1,2,3,4,5]` are nearly coincident (differ by
  node `5`).
- `P0` shares nodes `1,2` with `P1`/`P2` at the cavity edge. Their two
  corrections and effective supports are audited in
  `results/effective_ranges.json`.
- Together the patches cover all 11 free degrees of freedom.

## Transactional write semantics

Every patch update is staged and validated (finite values, magnitude limit, or
an injected fault) before it touches the global iterate. A rejected patch
writes nothing and aborts the rest of that sweep; patches committed earlier
stay committed. `results/transaction.json` shows the fault on `P2` leaving the
iterate unchanged at the rejected nodes while the `P0`,`P1` effect remains, and
two retries with different initial guesses both converge, which distinguishes
a partial commit from a clean retry.

## Bounded patch cache

Local factorizations live in an LRU `BoundedFactorCache` keyed by patch id and
a content fingerprint of the matrix. `results/cache_bound.json` records batch
runs at capacities 6 (patch count, no eviction) and 3 (forced LRU eviction).
The observed peak never exceeds the configured capacity regardless of overlap
count or number of batch runs.

## Native kernels and AddressSanitizer

The dense symmetric Jacobi eigendecomposition, pseudoinverse solve, residual
norm, bounds-checked scatter, mean projection and boundary flux are implemented
in `native/schwarz_native.c`.

The ASan runtime intercepts `malloc/free` and conflicts with the OpenBLAS
allocator inside the Python process, so two builds are produced:

- `build/schwarz_native.dll` — plain build loaded through `ctypes` in the
  production Python path and cross-checked against NumPy on every local solve.
- `build/schwarz_native_asan.dll` and `build/native_selftest.exe` —
  AddressSanitizer build and a standalone driver (no Python/OpenBLAS) that
  exercises every kernel.
- `build/asan_probe.exe` — a deliberate heap overflow proving the ASan flags
  really catch errors. Its expected report is stored in
  `results/asan_probe_expected_error.txt`.

## Reproduce

```powershell
powershell -ExecutionPolicy Bypass -File build_native.ps1
python run_all.py            # writes results/
python -m pytest -q          # 19 behavioural tests
.\build\native_selftest.exe  # ASan kernel audit, prints ALL ... PASSED
```

## Evidence in `results/`

| File | Contents |
| --- | --- |
| `residual_trajectory.csv` | per-sweep residual, error and boundary flux |
| `audit_journal.txt` | every accepted/rejected patch with rank and null mode |
| `invariance.json` | patch-order and row-permutation runs, worst rel. error `~5e-13` |
| `transaction.json` | rejected-patch isolation and retry outcomes |
| `effective_ranges.json` | singular/neighbour supports and per-patch corrections |
| `normal_region_isolation.json` | normal-region residual and boundary flux stay at round-off |
| `cache_bound.json` | LRU peak bound and eviction counts over batch runs |
| `native_asan.txt` | clean ASan run of all native kernels |
| `asan_probe_expected_error.txt` | ASan catching a deliberate overflow |
| `summary.json` | aggregate pass/fail of every claim |
