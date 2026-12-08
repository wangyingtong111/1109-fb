"""P2 (quadratic H1) version of the spectral fractional Laplacian prototype."""
import numpy as np


def ref_basis(xi):
    """Quadratic Lagrange basis on reference element xi in [0,1]."""
    return np.array([(1 - xi) * (1 - 2 * xi),
                     4 * xi * (1 - xi),
                     xi * (2 * xi - 1)])


def ref_basis_d(xi):
    return np.array([4 * xi - 3,
                     4 - 8 * xi,
                     4 * xi - 1])


# 3-point Gauss-Legendre on [0,1]
GL_XI = np.array([0.5 - 0.5 * np.sqrt(3 / 5), 0.5, 0.5 + 0.5 * np.sqrt(3 / 5)])
GL_W = np.array([5 / 18, 4 / 9, 5 / 18])


def p2_mass_stiffness(nel):
    """Global P2 mass/stiffness on [0,1]; dof order is nodal (vertex/midpoint)."""
    h = 1.0 / nel
    n = 2 * nel + 1
    M = np.zeros((n, n))
    K = np.zeros((n, n))
    for e in range(nel):
        dof = [2 * e, 2 * e + 1, 2 * e + 2]
        ml = np.zeros((3, 3))
        kl = np.zeros((3, 3))
        for q in range(3):
            xi, w = GL_XI[q], GL_W[q]
            phi = ref_basis(xi)
            dphi = ref_basis_d(xi) / h
            ml += w * h * np.outer(phi, phi)
            kl += w * h * np.outer(dphi, dphi)
        for i in range(3):
            for j in range(3):
                M[dof[i], dof[j]] += ml[i, j]
                K[dof[i], dof[j]] += kl[i, j]
    return M, K


def fractional(nel, alpha, f):
    M, K = p2_mass_stiffness(nel)
    # homogeneous Dirichlet: drop first and last dof
    Mi, Ki = M[1:-1, 1:-1], K[1:-1, 1:-1]
    xn = np.linspace(0.0, 1.0, 2 * nel + 1)
    b = (M @ f(xn))[1:-1]
    L = np.linalg.cholesky(Mi)
    Linv = np.linalg.inv(L)
    Kt = 0.5 * (Linv @ Ki @ Linv.T + (Linv @ Ki @ Linv.T).T)
    w, W = np.linalg.eigh(Kt)
    Phi = Linv.T @ W
    lam = np.clip(w, 0.0, None)
    A = Mi @ Phi @ np.diag(lam ** alpha) @ Phi.T @ Mi
    A = 0.5 * (A + A.T)
    return A, b


def cg(A, b, tol=1e-13, maxit=200000):
    x = np.zeros_like(b)
    r = b - A @ x
    p = r.copy()
    rs = r @ r
    bn = np.linalg.norm(b)
    it = 0
    while it < maxit and np.sqrt(rs) / bn > tol:
        Ap = A @ p
        a = rs / (p @ Ap)
        x += a * p
        r -= a * Ap
        rs2 = r @ r
        p = r + (rs2 / rs) * p
        rs = rs2
        it += 1
    return x, it, np.sqrt(rs) / bn


def relerr(nel, alpha, f, nel_ref):
    A, b = fractional(nel, alpha, f)
    x, _, _ = cg(A, b)
    Ar, br = fractional(nel_ref, alpha, f)
    xr, _, _ = cg(Ar, br)
    xc = np.linspace(0, 1, 2 * nel + 1)
    uc = np.concatenate([[0], x, [0]])
    xf = np.linspace(0, 1, 2 * nel_ref + 1)[1:-1]
    us = np.interp(xf, xc, uc)
    return np.linalg.norm(us - xr) / np.linalg.norm(xr)


if __name__ == "__main__":
    f = lambda x: np.ones_like(x)
    for nel in [4, 8, 16]:
        errs = [relerr(nel, a, f, 128) for a in (0.5, 0.95, 0.99, 1.0, 1.01, 1.05)]
        print(f"P2 nel={nel:3d} dofs={2*nel-1:3d}  " +
              "  ".join(f"a={a}:{e:.2e}" for a, e in
                        zip((0.5, .95, .99, 1, 1.01, 1.05), errs)))
