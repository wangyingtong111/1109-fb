"""Spectral fractional-Laplacian study built on the PyMFEM serial binding.

The same 1-D mesh, H1 finite element space, boundary definition and set of
degrees of freedom are used for every fractional order ``alpha`` so that the
results are directly comparable across the integer order, the two near-order
points on either side, and an ordinary (distant) fractional order.

Model
-----
On ``(0, 1)`` with homogeneous Dirichlet conditions we assemble the MFEM
stiffness matrix ``K`` (the discrete ``-d2/dx2``) and mass matrix ``M``.
Restricting to the interior dofs gives the generalised eigenproblem
``K v = lambda M v``.  The spectral fractional operator is

    A_alpha = M Phi diag(lambda^alpha) Phi^T M,

which reproduces ``K`` *exactly* at ``alpha = 1`` and depends continuously on
``alpha`` on both sides of the integer order.  The discrete eigenbasis is
computed once for the shared mesh; only the diagonal power changes per order.

Work accounting
---------------
The operator for each order is handed back to a native (compiled C++) CG
kernel.  The driver reports the achieved residual, the iteration count and the
number of native sparse matrix-vector products required, so a jump in the
solve is attributable to the linear algebra rather than hidden inside a final
residual number.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import os

import numpy as np
from scipy.sparse import csr_matrix, diags

from .native_backend import get_backend


@dataclass
class OrderResult:
    """Outcome for one fractional order, fully describing the work performed."""

    alpha: float
    interior_dofs: int
    achieved_rel_residual: float
    requested_rel_tol: float
    max_iter_budget: int
    iterations: int
    native_matvec: int
    converged: bool
    condition_number: float
    solution: np.ndarray            # interior dof values only
    full_solution: np.ndarray       # includes the zero boundary dofs
    backend: str
    grid_refinements: int
    fe_order: int
    extra: dict = field(default_factory=dict)

    def summary_line(self) -> str:
        flag = "ok" if self.converged else "BUDGET-EXCEEDED"
        return (f"alpha={self.alpha:6.3f} dofs={self.interior_dofs:4d} "
                f"cond={self.condition_number:11.3e} "
                f"cg_iter={self.iterations:5d}/{self.max_iter_budget:<5d} "
                f"matvec={self.native_matvec:5d} "
                f"relres={self.achieved_rel_residual:9.2e} "
                f"target={self.requested_rel_tol:8.1e} [{flag}]")


def _require_mfem():
    import mfem.ser as mfem  # imported lazily so the numerics can be tested
    return mfem


class FractionalStudy:
    """Shared discretisation plus order-by-order fractional solves.

    The mesh and finite element space are built once.  Only one order's
    assembled linear system is alive at a time: each call to
    :meth:`solve_order` builds the operator, solves it and frees the scratch
    before returning, so a long parameter sweep keeps a flat memory profile.
    """

    def __init__(self, meshfile: str, refinements: int = 2, fe_order: int = 2,
                 asan: bool = False):
        self.mfem = _require_mfem()
        self.meshfile = meshfile
        self.refinements = int(refinements)
        self.fe_order = int(fe_order)
        self.backend = get_backend(asan=asan)
        self._build_discretisation()
        self._compute_eigenbasis()

    # ------------------------------------------------------------------ setup
    def _build_discretisation(self):
        mfem = self.mfem
        mesh = mfem.Mesh(self.meshfile, 1, 1)
        for _ in range(self.refinements):
            mesh.UniformRefinement()
        self.mesh = mesh

        fec = mfem.H1_FECollection(self.fe_order, mesh.Dimension())
        fespace = mfem.FiniteElementSpace(mesh, fec)
        self.fespace = fespace
        self.total_dofs = fespace.GetNDofs()

        # Homogeneous Dirichlet on every boundary attribute.  The essential
        # dof list is identical for all orders, fixing one boundary definition
        # and one set of free dofs across the whole study.
        ess_bdr = mfem.intArray(mesh.bdr_attributes.Max())
        ess_bdr.Assign(1)
        self.ess_tdof_list = mfem.intArray()
        fespace.GetEssentialTrueDofs(ess_bdr, self.ess_tdof_list)

        one = mfem.ConstantCoefficient(1.0)

        k_form = mfem.BilinearForm(fespace)
        k_form.AddDomainIntegrator(mfem.DiffusionIntegrator(one))
        k_form.Assemble()

        m_form = mfem.BilinearForm(fespace)
        m_form.AddDomainIntegrator(mfem.MassIntegrator(one))
        m_form.Assemble()

        self._K_full = self._to_csr(k_form.SpMat())
        self._M_full = self._to_csr(m_form.SpMat())

        # The inline segment mesh has two boundary (end-point) dofs; build the
        # interior/free dof mask once and reuse it for every order.
        ess = sorted(int(i) for i in self.ess_tdof_list.ToList())
        all_dofs = np.arange(self.total_dofs)
        self.free_dofs = np.array([i for i in all_dofs if i not in set(ess)],
                                  dtype=np.int64)
        self.boundary_dofs = np.array(ess, dtype=np.int64)
        self.interior_dofs = int(self.free_dofs.size)

        # Nodal coordinates of the H1 dofs, used for the mass-consistent load
        # and for aligning coarse/fine reference solutions at shared nodes.
        self.node_x = self._nodal_coordinates()

        # Constant unit forcing through the mass matrix gives a load rule that
        # is identical on every grid (b = M f(nodes)), keeping coarse and fine
        # reference problems consistent.
        f_nodes = np.ones(self.total_dofs, dtype=np.float64)
        rhs_full = self._M_full @ f_nodes
        self.rhs_free = rhs_full[self.free_dofs].astype(np.float64)

    def _nodal_coordinates(self):
        mesh = self.mesh
        # In 1-D the H1 nodal Lagrange dofs coincide with the mesh nodes; read
        # them directly from the (possibly refined) node grid function.
        if mesh.GetNodes() is not None:
            node_gf = mesh.GetNodes()
            arr = node_gf.GetDataArray()
            if arr.size == self.total_dofs:
                return np.asarray(arr, dtype=np.float64).copy()
        # Fallback for layouts where the node grid function and the scalar H1
        # space differ in length: read the 1-D mesh vertex coordinates.
        try:
            vertices = mesh.GetVertexArray()
            coords = np.array([float(v[0]) for v in vertices], dtype=np.float64)
            if coords.size == self.total_dofs:
                return coords
        except Exception:
            pass
        # Fallback: uniform spacing inferred from the mesh extent.
        return np.linspace(0.0, 1.0, self.total_dofs)

    @staticmethod
    def _to_csr(spmat) -> csr_matrix:
        ia = np.asarray(spmat.GetIArray(), dtype=np.int64)
        ja = np.asarray(spmat.GetJArray(), dtype=np.int64)
        data = np.asarray(spmat.GetDataArray(), dtype=np.float64)
        n = spmat.Height()
        return csr_matrix((data, ja, ia), shape=(n, n)).copy()

    # ------------------------------------------------------------- eigenbasis
    def _compute_eigenbasis(self):
        K = self._K_full[np.ix_(self.free_dofs, self.free_dofs)].toarray()
        M = self._M_full[np.ix_(self.free_dofs, self.free_dofs)].toarray()
        # Symmetric whitening L L^T = M, then Kt = L^-1 K L^-T.
        L = np.linalg.cholesky(M)
        Linv = np.linalg.inv(L)
        Kt = Linv @ K @ Linv.T
        Kt = 0.5 * (Kt + Kt.T)
        w, W = np.linalg.eigh(Kt)
        self.eigenvalues = np.clip(w, 0.0, None)
        # Phi = L^-T W is M-orthonormal: Phi^T M Phi = I, K Phi = M Phi diag(l).
        self.eigenvectors = Linv.T @ W
        self._M_free = M

    def spectral_operator(self, alpha: float) -> csr_matrix:
        # Assemble A_alpha = M Phi diag(lambda^alpha) Phi^T M sparsely.  The
        # eigenbasis itself is the only dense scratch and is shared across the
        # whole study; only this per-order operator is transient.
        powered = diags(self.eigenvalues ** float(alpha))
        phi = self.eigenvectors
        m_phi = self._M_free @ phi
        dense = m_phi @ powered @ phi.T @ self._M_free
        dense = 0.5 * (dense + dense.T)
        # Snap numerical noise so the CSR representation stays compact.
        scale = abs(np.diag(dense)).max()
        if not np.isfinite(scale) or scale == 0.0:
            scale = abs(dense).max() or 1.0
        dense[abs(dense) < 1e-14 * scale] = 0.0
        return csr_matrix(dense)

    def condition_number(self, alpha: float) -> float:
        powered = self.eigenvalues ** float(alpha)
        return float(powered.max() / powered.min())

    # ------------------------------------------------------------------- solve
    def solve_order(self, alpha: float, rel_tol: float = 1e-10,
                    max_iter: int = 1000) -> OrderResult:
        """Solve one order and immediately release the operator scratch."""
        operator = self.spectral_operator(alpha)
        x = np.zeros(self.interior_dofs, dtype=np.float64)
        rel, iters, matvec = self.backend.cg(
            operator, self.rhs_free, x, int(max_iter), float(rel_tol))
        # Standard solver convention: convergence is determined solely by the
        # achieved relative residual.  A run that exhausts its budget before
        # reaching the tolerance simply reports converged=False.
        converged = bool(rel <= rel_tol)

        full = np.zeros(self.total_dofs, dtype=np.float64)
        full[self.free_dofs] = x

        result = OrderResult(
            alpha=float(alpha),
            interior_dofs=self.interior_dofs,
            achieved_rel_residual=float(rel),
            requested_rel_tol=float(rel_tol),
            max_iter_budget=int(max_iter),
            iterations=int(iters),
            native_matvec=int(matvec),
            converged=converged,
            condition_number=self.condition_number(alpha),
            solution=x.copy(),
            full_solution=full,
            backend=("native" if getattr(self.backend, "native", False)
                     else "python-fallback"),
            grid_refinements=self.refinements,
            fe_order=self.fe_order,
        )
        # Explicitly drop the per-order system before returning, guaranteeing
        # that intermediate operators never co-reside during a sweep.
        del operator
        return result

    def run_sweep(self, alphas, rel_tol=1e-10, max_iter=1000,
                  stop_after=None):
        """Sequentially solve a batch of (possibly repeated) orders.

        ``stop_after`` optionally aborts the sweep part-way, exercising the
        bounded-memory / early-exit path without leaving systems resident.
        """
        results = []
        for index, alpha in enumerate(alphas):
            if stop_after is not None and index >= stop_after:
                break
            results.append(self.solve_order(alpha, rel_tol, max_iter))
        return results

    # ------------------------------------------------------------- comparison
    def shared_nodes_with(self, other: "FractionalStudy") -> np.ndarray:
        """Indices into ``other`` of this study's nodal coordinates."""
        xf = other.node_x
        return np.array([int(np.argmin(abs(xf - x))) for x in self.node_x],
                        dtype=np.int64)

    def relative_nodal_error(self, coarse: OrderResult,
                             reference: OrderResult,
                             node_map: np.ndarray) -> float:
        """Relative L2 error at shared nodal dofs against a fine reference."""
        ref_vals = reference.full_solution[node_map]
        diff = coarse.full_solution - ref_vals
        denom = np.linalg.norm(ref_vals)
        return float(np.linalg.norm(diff) / denom) if denom else float("nan")
