// Native (C++) numerical kernels for the spectral fractional-Laplacian driver.
//
// This file is intentionally self-contained: it only depends on the C++
// standard library so it can be compiled with the system g++ inside the
// disposable guest (including an AddressSanitizer build) without needing
// MFEM development headers. The Python driver owns all of the MFEM assembly;
// these kernels operate on plain CSR matrices and dense vectors and report
// the *native work* (matrix-vector products and solver iterations) actually
// spent reaching the reported accuracy.
//
// Entry points use C linkage and a stable ABI so they can be called through
// ctypes. All memory passed across the boundary is owned by the caller (NumPy
// / SciPy arrays), which keeps ownership unambiguous and ASan-clean.

#include <cmath>
#include <cstdint>

extern "C" {

// y = A * x for a CSR matrix A (row pointers ia, column indices ja, values a).
// Counts one native sparse matrix-vector product through the work counter.
void fsp_csr_matvec(const int64_t n,
                    const int64_t *ia,
                    const int64_t *ja,
                    const double *a,
                    const double *x,
                    double *y,
                    int64_t *matvec_count) {
    for (int64_t row = 0; row < n; ++row) {
        double acc = 0.0;
        const int64_t end = ia[row + 1];
        for (int64_t k = ia[row]; k < end; ++k) {
            acc += a[k] * x[ja[k]];
        }
        y[row] = acc;
    }
    if (matvec_count) {
        ++(*matvec_count);
    }
}

// Unpreconditioned conjugate gradient for symmetric positive-definite A.
//
// Runs at most max_iter iterations and stops once the residual relative to
// ||b|| is below rel_tol. The returned value is the achieved relative residual
// and the number of iterations / matvecs are reported through the counters so
// a caller that supplied a deliberately small budget receives a verifiable,
// not-yet-converged result rather than an exception.
double fsp_cg_solve(const int64_t n,
                    const int64_t *ia,
                    const int64_t *ja,
                    const double *a,
                    const double *b,
                    double *x,
                    const int64_t max_iter,
                    const double rel_tol,
                    int64_t *iterations,
                    int64_t *matvec_count) {
    double *r = new double[n];
    double *p = new double[n];
    double *Ap = new double[n];

    int64_t mv = 0;

    // r = b - A x0  (x0 is supplied, typically zero).
    fsp_csr_matvec(n, ia, ja, a, x, Ap, &mv);
    double bnorm2 = 0.0;
    for (int64_t i = 0; i < n; ++i) {
        r[i] = b[i] - Ap[i];
        p[i] = r[i];
        bnorm2 += b[i] * b[i];
    }
    double bnorm = std::sqrt(bnorm2);
    if (bnorm == 0.0) {
        bnorm = 1.0;
    }

    double rs = 0.0;
    for (int64_t i = 0; i < n; ++i) {
        rs += r[i] * r[i];
    }
    double rel = std::sqrt(rs) / bnorm;
    int64_t it = 0;

    while (it < max_iter && rel > rel_tol) {
        fsp_csr_matvec(n, ia, ja, a, p, Ap, &mv);
        double pAp = 0.0;
        for (int64_t i = 0; i < n; ++i) {
            pAp += p[i] * Ap[i];
        }
        const double step = rs / pAp;
        double rs_new = 0.0;
        for (int64_t i = 0; i < n; ++i) {
            x[i] += step * p[i];
            r[i] -= step * Ap[i];
            rs_new += r[i] * r[i];
        }
        const double beta = rs_new / rs;
        for (int64_t i = 0; i < n; ++i) {
            p[i] = r[i] + beta * p[i];
        }
        rs = rs_new;
        rel = std::sqrt(rs) / bnorm;
        ++it;
    }

    delete[] r;
    delete[] p;
    delete[] Ap;

    if (iterations) {
        *iterations = it;
    }
    if (matvec_count) {
        *matvec_count = mv;
    }
    return rel;
}

}  // extern "C"
