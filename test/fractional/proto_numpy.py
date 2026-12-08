"""Pure numpy/scipy prototype of the spectral fractional Laplacian driver.

This mirrors the numerics of examples/fractional/ex_spectral_fractional.py
without depending on the (unbuilt, Linux-only) PyMFEM native module, so the
math can be validated on any machine with numpy/scipy.
"""
import numpy as np
from scipy.sparse import csr_matrix, diags, eye
from scipy.sparse.linalg import cg, eigsh


def p1_mass_stiffness(nel):
    """P1 FEM mass M and stiffness K on [0,1], nel uniform elements."""
    h = 1.0 / nel
    n = nel + 1
    # local mass h/6 * [[2,1],[1,2]], local stiffness 1/h * [[1,-1],[-1,1]]
    M = np.zeros((n, n))
    K = np.zeros((n, n))
    ml = h / 6.0 * np.array([[2.0, 1.0], [1.0, 2.0]])
    kl = 1.0 / h * np.array([[1.0, -1.0], [-1.0, 1.0]])
    for e in range(nel):
        idx = [e, e + 1]
        for i in range(2):
            for j in range(2):
                M[idx[i], idx[j]] += ml[i, j]
                K[idx[i], idx[j]] += kl[i, j]
    return M, K


def build_rhs(nel, f, M):
    """Mass-consistent nodal load b = M f(x_nodes), identical rule on every grid."""
    n = nel + 1
    x = np.linspace(0.0, 1.0, n)
    return M @ f(x)


def fractional_system(nel, alpha, f):
    """Return interior DOF operator A_alpha and rhs.

    Homogeneous Dirichlet on the two end nodes leaves the n-1 interior dofs,
    which are *identical* for every alpha (same mesh / same FE space).
    A_alpha = Phi Lambda^alpha Phi^T where (K_interior, M_interior) eigen-decomp
    is used in M-inner-product form.
    """
    M, K = p1_mass_stiffness(nel)
    Mi, Ki = M[1:-1, 1:-1], K[1:-1, 1:-1]
    b = build_rhs(nel, f, M)[1:-1]

    # Generalized symmetric eigenproblem K v = lambda M v.
    # Whitening: L = chol(M); solve L^-1 K L^-T w = lambda w.
    # Whitening with L L^T = M:  Kt = L^-1 K L^-T is symmetric.
    # If Kt W = W diag(lam), then Phi = L^-T W satisfies K Phi = M Phi lam
    # and Phi^T M Phi = I.
    L = np.linalg.cholesky(Mi)
    Linv = np.linalg.inv(L)
    Kt = Linv @ Ki @ Linv.T
    Kt = 0.5 * (Kt + Kt.T)
    w, W = np.linalg.eigh(Kt)          # ascending eigenvalues
    Phi = Linv.T @ W                   # = L^-T W, M-orthonormal
    lam = np.clip(w, 0.0, None)
    # M-orthonormal spectral form. At alpha=1, M Phi lam Phi^T M = K exactly.
    Aalpha = Mi @ Phi @ np.diag(lam ** alpha) @ Phi.T @ Mi
    Aalpha = 0.5 * (Aalpha + Aalpha.T)
    return Aalpha, b, lam, Phi, Mi, Ki


def solve_cg(A, b, maxiter, tol):
    """Native-work proxy: unpreconditioned CG, report iterations and residual."""
    n = A.shape[0]
    x = np.zeros(n)
    r = b - A @ x
    p = r.copy()
    rs = r @ r
    bnorm = np.linalg.norm(b)
    iters = 0
    final_rel = np.sqrt(rs) / bnorm
    history = [final_rel]
    while iters < maxiter and final_rel > tol:
        Ap = A @ p
        pAp = p @ Ap
        step = rs / pAp
        x += step * p
        r -= step * Ap
        rs_new = r @ r
        p = r + (rs_new / rs) * p
        rs = rs_new
        iters += 1
        final_rel = np.sqrt(rs) / bnorm
        history.append(final_rel)
    converged = final_rel <= tol
    return x, iters, final_rel, converged, history


def reference_solution(nel_ref, alpha, f, tol=1e-13):
    """High-accuracy discrete reference on a much finer grid."""
    A, b, lam, Phi, Mi, Ki = fractional_system(nel_ref, alpha, f)
    x, it, rel, ok, hist = solve_cg(A, b, maxiter=200000, tol=tol)
    return x


def interpolate_to_fine(nel_coarse, x_coarse_interior, nel_ref):
    """Sample the coarse P1 interior solution onto the fine interior grid."""
    xc = np.linspace(0.0, 1.0, nel_coarse + 1)
    uc = np.concatenate([[0.0], x_coarse_interior, [0.0]])
    xf = np.linspace(0.0, 1.0, nel_ref + 1)[1:-1]
    return np.interp(xf, xc, uc)


def relerr_to_reference(nel, alpha, f, nel_ref):
    """Relative L2 error of coarse interior solution vs fine-grid reference."""
    A, b, *_ = fractional_system(nel, alpha, f)
    x, *_ = solve_cg(A, b, maxiter=200000, tol=1e-13)
    xref = reference_solution(nel_ref, alpha, f)
    xfine = interpolate_to_fine(nel, x, nel_ref)
    assert xfine.shape == xref.shape, (xfine.shape, xref.shape)
    return np.linalg.norm(xfine - xref) / np.linalg.norm(xref)


if __name__ == "__main__":
    def f(x):
        return np.ones_like(x)

    nel = 8
    nel_ref = 256
    print(f"coarse nel={nel} dofs={nel-1}  reference nel={nel_ref}")
    alphas = [0.5, 0.95, 0.99, 1.0, 1.01, 1.05]
    prev = None
    prev_a = None
    for alpha in alphas:
        A, b, lam, Phi, Mi, Ki = fractional_system(nel, alpha, f)
        x, it, rel, ok, hist = solve_cg(A, b, maxiter=100000, tol=1e-12)
        cond = (lam.max() ** alpha) / (lam.min() ** alpha)
        relerr = relerr_to_reference(nel, alpha, f, nel_ref)
        jump = "" if prev is None else f"  d_sol_vs_a={prev_a}={np.linalg.norm(x-prev):.2e}"
        print(f"alpha={alpha:5.2f} cond={cond:11.3e} iters={it:4d} relres={rel:8.1e} "
              f"relerr_to_ref={relerr:9.2e}{jump}")
        prev, prev_a = x, alpha

    print("\nContinuity as alpha -> 1 (solution change must -> 0):")
    base = None
    for alpha in [0.8, 0.9, 0.99, 0.999, 1.0, 1.001, 1.01, 1.1, 1.2]:
        A, b, *_ = fractional_system(nel, alpha, f)
        x, *_ = solve_cg(A, b, maxiter=100000, tol=1e-12)
        if base is None:
            base = (alpha, x)
        A1, b1, *_ = fractional_system(nel, 1.0, f)
        x1, *_ = solve_cg(A1, b1, maxiter=100000, tol=1e-12)
        d = np.linalg.norm(x - x1)
        print(f"  alpha={alpha:7.3f}  ||u(a)-u(1)||={d:.3e}")
