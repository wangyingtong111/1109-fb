"""Adapters so the smoother accepts the permuted problem representation."""

from dataclasses import dataclass

import numpy as np


@dataclass
class ProblemView:
    """Minimal interface consumed by :class:`SchwarzSmoother`."""

    A: np.ndarray
    b: np.ndarray
    patches: dict
    kappa: np.ndarray
    dirichlet_value: float
    n_free: int
    reference: np.ndarray
    local_operators: dict
    coarse_basis: np.ndarray = None

    def residual(self, u):
        return self.b - self.A @ np.asarray(u, dtype=float)

    def direct_solve(self):
        return self.reference.copy()

    def expand_with_boundary(self, u_free):
        return np.concatenate([np.asarray(u_free, dtype=float),
                               [self.dirichlet_value]])

    def boundary_flux(self, u_full):
        return float(self.kappa[-1]) * (float(u_full[-1]) - float(u_full[-2]))

    def local_operator(self, patch: str) -> np.ndarray:
        return self.local_operators[patch]

    def cavity_coarse_basis(self) -> np.ndarray:
        if self.coarse_basis is None:
            raise AttributeError("no cavity coarse basis available")
        return self.coarse_basis


def view_from_base(problem):
    return ProblemView(
        A=problem.A,
        b=problem.b,
        patches=dict(problem.patches),
        kappa=problem.kappa,
        dirichlet_value=problem.dirichlet_value,
        n_free=problem.n_free,
        reference=problem.direct_solve(),
        local_operators={
            patch: problem.local_operator(patch)
            for patch in problem.patches
        },
        coarse_basis=problem.cavity_coarse_basis(),
    )


def view_from_permuted(base_problem, permuted):
    reference_base = base_problem.direct_solve()
    basis_base = base_problem.cavity_coarse_basis()
    # Local patch systems use the patch's own local node order, so they are
    # unaffected by a global free-DOF row/column permutation.
    local_operators = {
        patch: base_problem.local_operator(patch).copy()
        for patch in permuted.patches
    }
    return ProblemView(
        A=permuted.A,
        b=permuted.b,
        patches=permuted.patches,
        kappa=base_problem.kappa,
        dirichlet_value=base_problem.dirichlet_value,
        n_free=permuted.A.shape[0],
        reference=reference_base[permuted.forward],
        local_operators=local_operators,
        coarse_basis=basis_base[permuted.forward, :],
    )
