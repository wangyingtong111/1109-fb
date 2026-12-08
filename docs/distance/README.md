# Boundary-distance study with PyMFEM (serial)

This package computes the Euclidean distance to the boundary of 2-D domains,
including a domain with a re-entrant (concave) corner, where two propagation
fronts meet on an interior equidistant ridge.  It is deliberately built so
that every numerical claim can be re-checked from geometry rather than from a
single aggregate error number.

## Layout

| File | Role |
| --- | --- |
| `distance/geometry.py` | Rectangle and L-shaped Cartesian grids, analytic distance, probe layouts, degenerate-input rejection |
| `distance/solver.py` | NumPy fast-sweeping Godunov eikonal solver with an explicit iteration budget |
| `distance/quality.py` | Fine reference field, discrete eikonal residual, re-entrant-corner slope-change detection |
| `distance/mfem_wrapper.py` | Serial MFEM mesh/H1 `GridFunction`, order projection, probe sampling, explicit release |
| `distance/memory.py` | Weak-reference + `tracemalloc` + RSS evidence that repeat runs release native state |
| `distance/run_study.py` | Serial CLI entry point (two shapes x two resolutions x selected orders) |
| `distance/native` | C++ mirror of the sweep kernel, CMake file and AddressSanitizer driver |
| `test/distance` | Pytest suite (pure-NumPy gates plus MFEM and native markers) |

## Method

The distance `u` solves the eikonal equation `|grad u| = 1` with `u = 0` on
the boundary.  The discretisation is the first-order Godunov upwind scheme on
a Cartesian vertex grid.  Four alternating sweep directions propagate
information along every characteristic family.  Convergence is declared when
the largest vertex change in a complete sweep group falls below a tolerance;
if the requested `max_iterations` is reached first, `SolverBudgetError` is
raised instead of silently returning an unfinished field.

Structural guarantees enforced on every run:

* boundary vertices stay at zero up to rounding (`boundary_abs_max`);
* every interior value is non-negative (`interior_min >= 0`);
* fronts are compared with a fine reference distance built on a 4x refined
  grid, and the fine-grid worst error is required to be smaller than the
  coarse-grid one in both geometries;
* the L-shape report locates the slope change next to the re-entrant corner.

## Serial entry point

```bash
python -m distance.run_study --resolutions 32 64 --orders 1 2
python -m distance.run_study --resolutions 24 48 --orders 1 2 3 --json report.json
```

Each block reports the sweep budget used, boundary/interior invariants,
analytic and fine-reference errors, the discrete eikonal residual, every
geometric probe, and (for the L-shape) the ridge location and slopes.

## Probe design

Probes are defined from geometry, not from grid indices, so translating the
domain keeps identical relative probe positions:

* boundary probes (outer walls, notch faces, the re-entrant corner itself);
* single-side probes dominated by one boundary;
* equidistant probes on the rectangle centre and on the L-shape bisector,
  where the two fronts meet.

## Order changes and cross-language memory

`DistanceSolver` owns the mesh, finite element collections/spaces and grid
functions.  The order-one backbone field is projected to an order-`p` H1
field with `GridFunction.ProjectGridFunction`.  `release()` drops every
holder and forces a garbage-collection pass; `MemoryGuard` records weak
references, Python allocations and process RSS before and after two
resolutions, failing if the previous large vectors remain resident.  On
runtimes without `psutil`, RSS is read from `/proc/self/status`.

## Degenerate input

`DegenerateGeometryError` is raised for non-positive cell counts, non-finite
or non-positive box dimensions, odd L-shape grids (the re-entrant corner
would not be a grid vertex), and unknown shape names.  A rejected case never
allocates native MFEM objects, and a subsequent valid geometry still solves.

## Native AddressSanitizer check

`distance/native/fsm_native.cpp` mirrors the Python local update and sweeps.
The driver builds it with `-fsanitize=address,undefined` and runs the three
required phases on small meshes:

1. solve with fixed zero boundary values and non-negative interior values;
2. stop, re-open the binary output and verify every stored value;
3. release every native buffer (ASan leak detection fails otherwise).

```bash
python -m distance.native.run_asan
```

## Offline guest execution

The evaluation guest provides prebuilt serial MFEM bindings but no network.
`distance/native/guest_runner.py` tars the working tree, copies the prebuilt
bindings into `mfem/` without overwriting tracked sources, and runs over SSH:

```bash
python distance/native/guest_runner.py pytest   # MFEM + NumPy gates
python distance/native/guest_runner.py study    # full serial report
python distance/native/guest_runner.py asan     # native three-phase check
```

## Test markers

* no marker: pure-NumPy geometry/solver/quality gates, runnable anywhere;
* `mfem`: requires the serial PyMFEM bindings;
* `native`: builds and sanitises the C++ mini-app.
