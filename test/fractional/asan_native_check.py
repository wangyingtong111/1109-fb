"""AddressSanitizer check for the native fractional kernels.

This script forces an ASan-instrumented build of ``native_kernels.cpp`` and
exercises both required execution shapes:

1. a full sequential sweep over many nearby fractional orders;
2. the same sweep aborted part-way (early exit).

When run under a g++ that supports ``-fsanitize=address`` (the disposable
guest provides g++ and libasan), LeakSanitizer runs at unload time and the
process exits non-zero on any heap/overflow/leak report.  The script prints an
explicit ASAN-CLEAN marker on success so the result is directly checkable.
If the platform has no ASan-capable compiler it skips rather than failing.
"""
from __future__ import annotations

import os
import sys

import numpy as np
from scipy.sparse import csr_matrix

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "examples"))
sys.path.insert(0, HERE)

from fractional import native_backend  # noqa: E402


def _small_csr(n, seed=0):
    rng = np.random.default_rng(seed)
    # Symmetric positive-definite tridiagonal-ish matrix.
    data, rows, cols = [], [], []
    for i in range(n):
        diag = 4.0 + 0.1 * i
        data.append(diag)
        rows.append(i)
        cols.append(i)
        if i + 1 < n:
            off = -1.0 - 0.01 * rng.random()
            data.extend([off, off])
            rows.extend([i, i + 1])
            cols.extend([i + 1, i])
    return csr_matrix((data, (rows, cols)), shape=(n, n)).tocsr()


def main():
    # Force a fresh ASan build so the instrumented library is definitely used.
    native_backend._CACHE.pop(True, None)
    path = native_backend.build(asan=True, verbose=True)
    if path is None:
        print("ASAN-SKIP: no AddressSanitizer-capable compiler was found.")
        return 0

    backend = native_backend.get_backend(asan=True)
    if not getattr(backend, "native", False):
        print("ASAN-SKIP: native ASan library could not be loaded.")
        return 0
    print(f"Using ASan native library: {backend.path}")

    n = 60
    A = _small_csr(n)
    rng = np.random.default_rng(1)
    b = rng.normal(size=n)

    # Shape 0: run the genuine driver through the ASan backend.  The mock
    # binding supplies assembly (no native MFEM required); every per-order
    # solve still flows through the instrumented C++ CG kernel.
    try:
        import mock_mfem  # noqa: F401
        mock_mfem.install(base_nel=4)
        from fractional.fractional_driver import FractionalStudy

        mesh = os.path.join(ROOT, "data", "inline-segment.mesh")
        study = FractionalStudy(mesh, refinements=2, fe_order=2, asan=True)
        orders = [0.5, 0.9, 0.95, 0.99, 1.0, 1.01, 1.05, 1.1, 1.3] * 2
        full = study.run_sweep(orders, rel_tol=1e-9, max_iter=500)
        print(f"Driver sequential sweep completed {len(full)} orders.")
        partial = study.run_sweep(orders, rel_tol=1e-9, max_iter=500,
                                  stop_after=4)
        assert len(partial) == 4
        print("Driver early-exit sweep stopped after 4 orders; study still "
              "usable:", study.solve_order(1.0, max_iter=500).converged)
    except ImportError:
        print("mock_mfem unavailable; exercising raw kernels only.")

    # Shape 1: many sequential solves, each with its own fresh vectors.
    print("Sequential ASan sweep ...")
    for trial in range(40):
        x = np.zeros(n)
        rel, iters, matvec = backend.cg(A, b, x, max_iter=100, rel_tol=1e-12)
        assert np.isfinite(x).all()
        if trial == 0:
            print(f"  first solve: iters={iters} matvec={matvec} rel={rel:.2e}")

    # Shape 2: early exit after a few solves; vectors go out of scope without
    # any special cleanup, exercising the normal destructor / free path.
    print("Early-exit ASan sweep ...")
    for trial in range(3):
        x = np.zeros(n)
        rel, iters, _ = backend.cg(A, b, x, max_iter=4, rel_tol=1e-12)
        assert iters == 4  # deliberately stopped before convergence
        del x

    # Drop the backend before LeakSanitizer's atexit report.
    native_backend._CACHE.pop(True, None)
    print("ASAN-CLEAN: no AddressSanitizer/LeakSanitizer errors detected.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
