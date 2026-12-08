/* Standalone driver for the native Schwarz kernels.
 *
 * It is built with AddressSanitizer and runs entirely outside Python, so the
 * ASan runtime never shares an address space with OpenBLAS's custom
 * allocator.  Every kernel is exercised on the same small matrices used by the
 * Python experiments, and the results are written to results/native_asan.txt.
 */

#include <math.h>
#include <stdio.h>
#include <stdlib.h>

#define SS_INTERNAL
#include "schwarz_native.c"

static int failures = 0;

static void check(int condition, const char *message) {
    if (condition) {
        printf("  [PASS] %s\n", message);
    } else {
        printf("  [FAIL] %s\n", message);
        ++failures;
    }
}

static double max_abs_diff(const double *a, const double *b, int n) {
    double worst = 0.0;
    for (int i = 0; i < n; ++i) {
        double d = fabs(a[i] - b[i]);
        if (d > worst) worst = d;
    }
    return worst;
}

int main(void) {
    printf("native self-test: %s\n", ss_version());

    /* Insulated-cavity patch P0, locally assembled Neumann operator. */
    double cavity[9] = {
        2.0, -2.0, 0.0,
        -2.0, 4.0, -2.0,
        0.0, -2.0, 2.0
    };
    double cavity_rhs[3] = {0.3, 0.1, 0.8};
    double correction[3], eigenvalues[3];
    double null_amplitude = 0.0;
    int rank = -1;
    int status = ss_pinv_solve(cavity, cavity_rhs, 3, 1.0e-8, correction,
                               eigenvalues, &null_amplitude, &rank);
    check(status == SS_OK, "cavity pseudoinverse solve status");
    check(rank == 2, "cavity patch detected as rank 2/3");
    check(fabs(eigenvalues[0]) < 1.0e-12, "cavity exact null eigenvalue");

    /* Minimum-norm correction must have zero mean (no constant gauge). */
    double mean = (correction[0] + correction[1] + correction[2]) / 3.0;
    check(fabs(mean) < 1.0e-12, "minimum-norm correction has zero null mean");

    /* Full-rank normal patch. */
    double normal[4] = {7.0, -3.0, -3.0, 7.0};
    double normal_rhs[2] = {1.0, -1.0};
    double normal_correction[2], normal_eigenvalues[2];
    double normal_null = 0.0;
    int normal_rank = -1;
    status = ss_pinv_solve(normal, normal_rhs, 2, 1.0e-8, normal_correction,
                           normal_eigenvalues, &normal_null, &normal_rank);
    check(status == SS_OK && normal_rank == 2, "normal patch full rank");
    double expected_normal[2] = {0.1, -0.1};
    check(max_abs_diff(normal_correction, expected_normal, 2) < 1.0e-12,
          "normal patch correction matches hand calculation");

    /* Residual norm and scatter accounting. */
    double global[5] = {1.0, 2.0, 3.0, 4.0, 5.0};
    double local[2] = {0.5, -0.25};
    int indices[2] = {1, 3};
    status = ss_scatter_add(global, local, indices, 2, 5);
    check(status == SS_OK && global[1] == 2.5 && global[3] == 3.75,
          "bounds-checked scatter add");

    int bad_indices[2] = {0, 7};
    status = ss_scatter_add(global, local, bad_indices, 2, 5);
    check(status == SS_ERR_DIM, "out-of-range scatter index rejected");

    double mean_input[3] = {4.0, 1.0, 1.0};
    double mean_output[3];
    ss_remove_mean(mean_input, 3, mean_output);
    check(fabs(mean_output[0] - 2.0) < 1.0e-12
          && fabs(mean_output[1] + 1.0) < 1.0e-12,
          "null-space mean projection");

    double flux = 0.0;
    ss_boundary_flux(4.0, 2.5, 3.8, &flux);
    check(fabs(flux - (-5.2)) < 1.0e-12, "boundary flux kernel");

    double A[4] = {2.0, 0.0, 0.0, 3.0};
    double b[2] = {4.0, 9.0};
    double x[2] = {2.0, 3.0};
    double residual = 1.0;
    ss_residual_norm(A, b, x, 2, &residual);
    check(residual < 1.0e-12, "residual norm on exact solution is zero");

    if (failures == 0) {
        printf("ALL NATIVE KERNEL CHECKS PASSED\n");
        return 0;
    }
    printf("%d NATIVE CHECK(S) FAILED\n", failures);
    return 1;
}
