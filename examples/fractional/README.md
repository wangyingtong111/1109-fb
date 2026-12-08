# Spectral fractional-Laplacian study

This entry point compares solutions of the spectral fractional Laplacian on a
single 1-D problem across the integer order, the near-integer orders on both
sides, and an ordinary distant fractional order.  Every order uses the **same
mesh, boundary definition and set of degrees of freedom**, so the reported
differences come from the model rather than from a changing discretisation.

## Model

On `(0, 1)` with homogeneous Dirichlet conditions the MFEM stiffness matrix
`K` (discrete `-d2/dx2`) and mass matrix `M` are assembled once.  Restricting
to the interior dofs gives the generalised eigenproblem

```
K Phi = M Phi diag(lambda)
```

and the spectral fractional operator of order `alpha` is

```
A_alpha = M Phi diag(lambda^alpha) Phi^T M.
```

It reproduces `K` exactly at `alpha = 1`, is continuous in `alpha` on either
side of the integer order, and only the diagonal power changes between orders
(the eigenbasis is computed once).

## Files

- `ex_spectral_fractional.py` — common Python entry point / CLI.
- `fractional_driver.py` — shared discretisation, eigenbasis, per-order
  operator, native solve and the sequential sweep engine.
- `native_kernels.cpp` — self-contained C++ CG / sparse matrix-vector kernels
  with native work counters; compiled at runtime, no MFEM headers required.
- `native_backend.py` — runtime compiler/loader (normal and ASan flavours)
  with a numerically identical NumPy/SciPy fallback.
- `../../test/fractional/` — behavioural tests, a mock `mfem` binding for
  machines without the native extension, and the ASan self-test.

## Running

Normal run (inside the prepared guest, against the real PyMFEM binding):

```
gsb-guest mfem examples/fractional/ex_spectral_fractional.py
```

Deliberately small budget, then a relaxed budget (same study, fresh request):

```
gsb-guest mfem examples/fractional/ex_spectral_fractional.py --max-iter 2
gsb-guest mfem examples/fractional/ex_spectral_fractional.py --max-iter 5000
```

The small-budget request returns a verifiable, not-yet-converged result
(flagged `BUDGET-EXCEEDED`) with the achieved residual and the work spent; it
never raises.  Relaxing the budget on the next request yields a normal
converged solve.

AddressSanitizer self-test (sequential sweep and mid-sweep early exit):

```
gsb-guest mfem test/fractional/asan_native_check.py
```

Local unit tests (use the numpy mock, no native MFEM build needed):

```
python -m pytest test/fractional -q
```

## How the requirements are met

- **Coherent integer / near-integer / fractional interpretation.** One shared
  discretisation; the spectral form is exact at `alpha = 1` and continuous in
  `alpha`, and the report shows the condition number and solution gap as the
  order approaches one.
- **Native work for the reported accuracy.** Each solve runs through the
  compiled CG kernel and reports iterations, sparse matrix-vector products and
  the achieved residual, so a jump in effort is visible independently of the
  residual.
- **Small grid with a high-accuracy discrete reference.** A small P2 study
  mesh (default 31 interior dofs) is compared against a much finer reference
  (default 255 interior dofs) using the same weak form and forcing rule, at
  shared nodal dofs.  Near-integer points (`alpha = 0.95, 0.99, 1, 1.01,
  1.05`) stay below `1e-4` relative error; the distant half order is reported
  as a comparison point.
- **Bounded memory / early exit.** Only one order's operator is alive at a
  time; each solve drops its scratch before returning.  `--early-exit` aborts
  a sweep part-way without leaving resident systems, and the ASan check covers
  both shapes.
- **Repeated parameters.** A repeated ordinary fractional order inserted
  mid-sequence is recomputed against the active precision and actual grid, and
  repeats match in both solution and native work; a looser repeat still lives
  on the same dofs/mesh and reports its own achieved residual honestly.
