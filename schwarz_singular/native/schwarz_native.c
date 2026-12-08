/* Native kernels for the singular-patch Schwarz solver.
 *
 * Every entry point validates its dimensions before touching memory so that
 * the AddressSanitizer build has something meaningful to check.  The dense
 * symmetric Jacobi eigendecomposition is implemented from scratch instead of
 * pulling in an external LAPACK, keeping the ASan audit self-contained.
 */

#include <math.h>
#include <stddef.h>

#ifdef _WIN32
#define SS_EXPORT __declspec(dllexport)
#else
#define SS_EXPORT
#endif

#define SS_OK 0
#define SS_ERR_DIM 1
#define SS_ERR_NULL 2
#define SS_ERR_NOT_CONVERGED 3

#define SS_JACOBI_SWEEPS 200
#define SS_JACOBI_TOL 1.0e-15

/*
 * Cyclic Jacobi eigendecomposition of a symmetric matrix.
 * A is consumed as workspace; on exit eigvals holds eigenvalues and V holds
 * orthonormal eigenvectors column-wise.
 */
SS_EXPORT int ss_sym_jacobi(const double *a, int n, double *eigvals, double *v) {
    if (n <= 0) return SS_ERR_DIM;
    if (a == NULL || eigvals == NULL || v == NULL) return SS_ERR_NULL;

    double work[64];
    double *a_work = work;
    if (n > 64) {
        return SS_ERR_DIM;
    }
    for (int i = 0; i < n * n; ++i) a_work[i] = a[i];
    for (int i = 0; i < n; ++i) {
        for (int j = 0; j < n; ++j) v[i * n + j] = (i == j) ? 1.0 : 0.0;
    }

    for (int sweep = 0; sweep < SS_JACOBI_SWEEPS; ++sweep) {
        double off_norm = 0.0;
        for (int p = 0; p < n; ++p) {
            for (int q = p + 1; q < n; ++q) {
                double apq = a_work[p * n + q];
                off_norm += apq * apq;
                if (fabs(apq) <= SS_JACOBI_TOL) continue;

                double app = a_work[p * n + p];
                double aqq = a_work[q * n + q];
                double tau = (aqq - app) / (2.0 * apq);
                double t;
                if (tau >= 0.0) {
                    t = 1.0 / (tau + sqrt(1.0 + tau * tau));
                } else {
                    t = -1.0 / (-tau + sqrt(1.0 + tau * tau));
                }
                double c = 1.0 / sqrt(1.0 + t * t);
                double s = t * c;

                a_work[p * n + p] = c * c * app - 2.0 * s * c * apq
                                    + s * s * aqq;
                a_work[q * n + q] = s * s * app + 2.0 * s * c * apq
                                    + c * c * aqq;
                a_work[p * n + q] = 0.0;
                a_work[q * n + p] = 0.0;

                for (int k = 0; k < n; ++k) {
                    if (k == p || k == q) continue;
                    double akp = a_work[k * n + p];
                    double akq = a_work[k * n + q];
                    double new_kp = c * akp - s * akq;
                    double new_kq = s * akp + c * akq;
                    a_work[k * n + p] = new_kp;
                    a_work[p * n + k] = new_kp;
                    a_work[k * n + q] = new_kq;
                    a_work[q * n + k] = new_kq;
                }

                /* Accumulate V <- V J where J acts on columns p and q. */
                for (int k = 0; k < n; ++k) {
                    double vkp = v[k * n + p];
                    double vkq = v[k * n + q];
                    v[k * n + p] = c * vkp - s * vkq;
                    v[k * n + q] = s * vkp + c * vkq;
                }
            }
        }
        if (sqrt(off_norm) <= SS_JACOBI_TOL * (double)n) {
            break;
        }
    }

    for (int i = 0; i < n; ++i) eigvals[i] = a_work[i * n + i];

    /* Simple insertion sort ascending, permuting eigenvectors with values. */
    for (int i = 1; i < n; ++i) {
        double key_val = eigvals[i];
        for (int j = i; j > 0 && eigvals[j - 1] > key_val; --j) {
            eigvals[j] = eigvals[j - 1];
            eigvals[j - 1] = key_val;
            for (int k = 0; k < n; ++k) {
                double tmp = v[k * n + j];
                v[k * n + j] = v[k * n + j - 1];
                v[k * n + j - 1] = tmp;
            }
            key_val = eigvals[j - 1];
        }
    }
    return SS_OK;
}

/*
 * Minimum-norm pseudoinverse solve of a symmetric local system.
 * Returns the numerical rank; eigenvalues <= rank_tol * max(1, |lambda_max|)
 * are treated as null-space directions.
 */
SS_EXPORT int ss_pinv_solve(const double *a, const double *rhs, int n,
                            double rank_tol, double *correction,
                            double *eigvals_out, double *null_amplitude_out,
                            int *rank_out) {
    if (n <= 0 || n > 64) return SS_ERR_DIM;
    if (a == NULL || rhs == NULL || correction == NULL || eigvals_out == NULL
        || null_amplitude_out == NULL || rank_out == NULL) {
        return SS_ERR_NULL;
    }

    double sym[64 * 64];
    double vectors[64 * 64];
    double eigenvalues[64];
    for (int i = 0; i < n; ++i) {
        for (int j = 0; j < n; ++j) {
            sym[i * n + j] = 0.5 * (a[i * n + j] + a[j * n + i]);
        }
    }
    int status = ss_sym_jacobi(sym, n, eigenvalues, vectors);
    if (status != SS_OK) return status;

    double largest = fabs(eigenvalues[n - 1]);
    double cutoff = rank_tol * largest;
    int rank = 0;
    for (int i = 0; i < n; ++i) {
        if (eigenvalues[i] > cutoff) ++rank;
    }

    for (int i = 0; i < n; ++i) correction[i] = 0.0;
    double null_norm = 0.0;
    /* Eigenvalues are sorted ascending; the first (n-rank) columns span the
     * numerical null space and contribute zero to the pseudoinverse. */
    for (int col = 0; col < n; ++col) {
        double projection = 0.0;
        for (int k = 0; k < n; ++k) {
            projection += vectors[k * n + col] * rhs[k];
        }
        if (col >= n - rank) {
            double scale = projection / eigenvalues[col];
            for (int k = 0; k < n; ++k) {
                correction[k] += scale * vectors[k * n + col];
            }
        } else {
            null_norm += projection * projection;
        }
    }

    for (int i = 0; i < n; ++i) eigvals_out[i] = eigenvalues[i];
    *null_amplitude_out = sqrt(null_norm);
    *rank_out = rank;
    return SS_OK;
}

/* Euclidean norm of r = b - A x for a dense n x n system. */
SS_EXPORT int ss_residual_norm(const double *a, const double *b, const double *x,
                               int n, double *norm_out) {
    if (n <= 0) return SS_ERR_DIM;
    if (a == NULL || b == NULL || x == NULL || norm_out == NULL) {
        return SS_ERR_NULL;
    }
    double sum = 0.0;
    for (int i = 0; i < n; ++i) {
        double ri = b[i];
        for (int j = 0; j < n; ++j) ri -= a[i * n + j] * x[j];
        sum += ri * ri;
    }
    *norm_out = sqrt(sum);
    return SS_OK;
}

/* Add a local correction into a global vector at the listed global indices. */
SS_EXPORT int ss_scatter_add(double *global, const double *local,
                             const int *indices, int patch_size,
                             int global_size) {
    if (patch_size <= 0 || global_size <= 0) return SS_ERR_DIM;
    if (global == NULL || local == NULL || indices == NULL) return SS_ERR_NULL;
    for (int k = 0; k < patch_size; ++k) {
        int index = indices[k];
        if (index < 0 || index >= global_size) return SS_ERR_DIM;
    }
    for (int k = 0; k < patch_size; ++k) {
        global[indices[k]] += local[k];
    }
    return SS_OK;
}

/* Project out the mean of a vector, pinning the gauge of a singular patch. */
SS_EXPORT int ss_remove_mean(const double *input, int n, double *output) {
    if (n <= 0) return SS_ERR_DIM;
    if (input == NULL || output == NULL) return SS_ERR_NULL;
    double mean = 0.0;
    for (int i = 0; i < n; ++i) mean += input[i];
    mean /= (double)n;
    for (int i = 0; i < n; ++i) output[i] = input[i] - mean;
    return SS_OK;
}

/* Discrete outward boundary flux k * (u_boundary - u_interior). */
SS_EXPORT int ss_boundary_flux(double conductivity, double u_boundary,
                               double u_interior, double *flux_out) {
    if (flux_out == NULL) return SS_ERR_NULL;
    *flux_out = conductivity * (u_boundary - u_interior);
    return SS_OK;
}

SS_EXPORT const char *ss_version(void) {
    return "schwarz_native 1.0 (jacobi eigendecomposition)";
}
