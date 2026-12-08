# Orientation-aware H(div) Face-Flux Audit

This directory adds a serial, reproducible PyMFEM audit for a small mesh with
mixed local cell ordering.  It solves a manufactured Raviart-Thomas H(div)
field with both the ordinary assembled solve and PyMFEM hybridization, then
reports every physical 2D face and the two element-side normal contributions.

The Python entry point is `run_face_flux_audit.py` at the repository root.

## Manufactured sample

The base domain is `[0, 2] × [0, 1]`, split into two unit quadrilaterals:

- left cell: vertices `(0,0), (1,0), (1,1), (0,1)`;
- right cell: vertices `(1,0), (2,0), (2,1), (1,1)`;
- manufactured flux: `q(x, y) = (x, y)`;
- finite element: lowest-order `RT_0` (`RT_FECollection(0, 2)`), which contains
  this linear field exactly on axis-aligned quads.

The sign convention is explicit: each reported side scalar is
`q · n_out`, where `n_out` is that adjacent element's outward normal.  For the
shared interior edge at `x = 1`:

- left cell outward normal is `(+1, 0)`, so its flux density is `+1`;
- right cell outward normal is `(-1, 0)`, so its flux density is `-1`;
- both sides have magnitude `1`;
- the two outward-convention contributions sum to `0`.

The right boundary at `x = 2` has `q · n = 2`; the two top boundary segments
at `y = 1` each have flux density `1`; the bottom segments and left edge have
zero normal flux.  The total boundary outward flux is `4`, matching
`∫Ω ∇·q dx = ∫Ω 2 dx = 4`.

## Mesh controls

`mesh_factory.py` generates four deterministic variants:

- `regular`: both cells use consistent CCW ordering;
- `mixed_reversed`: the adjacent right cell uses the reversed local vertex
  cycle `(1,4,5,2)`.  MFEM reports one wrong orientation and fixes it during
  loading; the audit records both the input topology and the post-load count;
- `renumbered`: only the two element records/IDs are exchanged.  Physical face
  keys use sorted endpoint coordinates and midpoint, not MFEM face or element
  indices;
- `illegal_repeated`: a declared quad repeats a vertex.  The validator raises
  `MeshOrientationError`, writes `invalid_orientation.json`, and never emits a
  partial successful report.

Each face record includes MFEM face/element indices and orientation information,
vertex IDs, physical coordinates, a stable physical key, mesh SHA-256, and the
source mesh text in the JSON report.  This is enough to map a reported face back
to the actual input grid even when element numbering changes.

## Solve and recovery path

The Python path uses serial `mfem.ser` C++ bindings:

- `RT_FECollection` / `FiniteElementSpace`;
- `LinearForm` with `VectorFEDomainLFIntegrator`;
- `BilinearForm` with `DivDivIntegrator` and `VectorFEMassIntegrator`;
- optional `DG_Interface_FECollection` + `NormalTraceJumpIntegrator`
  hybridization via `BilinearForm.EnableHybridization`;
- `FormLinearSystem`, `CGSolver`, and `RecoverFEMSolution`;
- face recovery through `FaceElementTransformations`,
  `GridFunction.GetVectorValue`, and `mfem.CalcOrtho`.

No global matrix is converted to a Python dense array or copied as a whole.
The solver uses an `OperatorPtr`/C++ `CGSolver` path, and face output is
recovered locally per face.

## Commands

From the repository root in the prepared MFEM guest:

```sh
gsb-guest mfem run_face_flux_audit.py audit
gsb-guest mfem examples/face_flux_audit.py audit
gsb-guest mfem run_face_flux_audit.py all
gsb-guest mfem -m pytest -q test/test_face_flux_audit.py
gsb-guest mfem face_flux_audit/native_check.py
gsb-guest mfem face_flux_audit/memory_profile.py
```

With a local or manually configured PyMFEM environment, the same commands can
be run with the workspace Python:

```sh
python run_face_flux_audit.py audit
python examples/face_flux_audit.py audit
python run_face_flux_audit.py all
python -m pytest -q test/test_face_flux_audit.py
```

The default audit writes:

- `face_flux_audit/results/face_flux_report.json`;
- `face_flux_audit/results/face_flux_faces.csv`;
- `face_flux_audit/results/invalid_orientation.json`.

`all` additionally writes `asan_lifecycle.json`, `memory_profile.json`, and
`all_summary.json`.

The native ASan check compiles `native/face_flux_native.cpp` against the MFEM
headers and `libmfem.so` shipped by the PyMFEM 4.10 runtime, then runs:

1. an ASan/UBSan CLI executable for eight repeated standard/hybrid C++ cycles
   with LeakSanitizer enabled;
2. the same C ABI shared library through Python `ctypes`, with ASan/UBSan
   active in the Python process.  The ctypes worker disables LSan only for
   CPython interpreter-shutdown allocations; the standalone CLI run is the
   leak-lifecycle evidence for MFEM objects.

The Linux guest needs a C++ compiler and `zlib1g-dev` for the MFEM header
include in this wheel layout.  The prepared validation guest already has both.

## Recorded validation

The artifacts in `results/guest-evidence/` were produced with PyMFEM
`4.10.0.3` on the prepared Linux serial guest.  The observed audit status was
`pass`:

- ordinary versus hybrid maximum comparable flux difference: `0.0`
  (requirement: `<= 1e-6`);
- regular, reversed-local-order, and renumbered physical-face difference:
  `0.0`;
- interior outward-convention cancellation maximum: `0.0`;
- fixed-boundary flux alignment maximum error: `0.0`;
- maximum H(div) `L2` error: `8.722735881576528e-17`;
- global boundary flux conservation relative error: `0.0`;
- invalid repeated-vertex mesh rejected with no valid partial result;
- `test/test_face_flux_audit.py`: `4 passed`;
- ASan/UBSan CLI and Python ctypes bridge: `pass` over eight cycles;
- memory profile for one refinement level records fresh-process peak RSS and
  mesh/DOF counts.  The tiny sample is dominated by the Python/MFEM runtime;
  raw values are preserved in `memory_profile.json` and the level logs.
