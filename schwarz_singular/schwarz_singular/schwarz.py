"""Multiplicative overlapping Schwarz smoother with singular-patch support.

Write semantics
---------------
Each patch update is a *transaction*: the local correction is computed and
validated in a staging buffer before anything is written to the global
iterate.  A rejected patch (non-finite values or an injected fault) leaves the
iterate byte-for-byte unchanged, while patches committed earlier in the same
sweep stay committed.  Every decision is appended to an audit journal so a
retry can prove whether the previous attempt took partial effect.
"""

from dataclasses import dataclass, field

import numpy as np

from .cache import BoundedFactorCache
from .local_solve import factorize, apply_factorization, RANK_TOL


ACCEPTED = "accepted"
REJECTED = "rejected"


@dataclass
class PatchJournalEntry:
    sweep: int
    order_index: int
    patch: str
    nodes: np.ndarray
    status: str
    singular: bool
    rank: int
    size: int
    null_component_norm: float
    correction_norm: float
    reason: str


@dataclass
class SweepRecord:
    sweep: int
    relative_residual: float
    relative_error: float
    boundary_flux: float
    committed: list
    rejected: list


@dataclass
class SolveReport:
    iterations: int
    converged: bool
    history: list
    journal: list
    singular_patches: list
    cache_stats: dict
    final_relative_error: float
    final_relative_residual: float


class SchwarzSmoother:
    """Multiplicative Schwarz sweep driver over a :class:`DiffusionProblem`."""

    def __init__(self, problem, max_cache_size=None, rank_tol=RANK_TOL,
                 native_bridge=None, value_limit=1.0e12,
                 use_coarse_correction=True):
        self.problem = problem
        self.rank_tol = rank_tol
        self.value_limit = float(value_limit)
        self.use_coarse_correction = use_coarse_correction
        self.cache = BoundedFactorCache(
            max_cache_size if max_cache_size is not None else len(problem.patches)
        )
        self.native_bridge = native_bridge
        self.journal = []
        self.history = []
        self._fault_injection = {}
        self._coarse = self._build_coarse()

    def _build_coarse(self):
        """Project the global operator onto the cavity constant null mode."""
        if not self.use_coarse_correction or not hasattr(
                self.problem, "cavity_coarse_basis"):
            return None
        basis = self.problem.cavity_coarse_basis()
        coarse_matrix = basis.T @ self.problem.A @ basis
        coarse_rhs = basis.T @ self.problem.b
        return {"basis": basis,
                "matrix": float(coarse_matrix[0, 0]),
                "rhs": float(coarse_rhs[0])}

    # -- local solves -----------------------------------------------------

    def local_matrix(self, nodes: np.ndarray) -> np.ndarray:
        for patch, patch_nodes in self.problem.patches.items():
            if np.array_equal(patch_nodes, nodes):
                return self.problem.local_operator(patch)
        raise KeyError(f"no patch matches nodes {nodes}")

    def solve_patch(self, patch: str, local_rhs: np.ndarray):
        """Rank-revealing local solve, cached by patch and matrix content."""
        nodes = self.problem.patches[patch]
        matrix = self.problem.local_operator(patch)
        cached = self.cache.get(patch, matrix)
        if cached is None:
            symmetric, eigenvalues, eigenvectors, rank, null_vectors = factorize(
                matrix, self.rank_tol
            )
            self.cache.put(patch, matrix, {
                "symmetric": symmetric,
                "eigenvalues": eigenvalues,
                "eigenvectors": eigenvectors,
                "rank": rank,
                "null_vectors": null_vectors,
            })
        else:
            symmetric = cached["symmetric"]
            eigenvalues = cached["eigenvalues"]
            eigenvectors = cached["eigenvectors"]
            rank = cached["rank"]
            null_vectors = cached["null_vectors"]
        result = apply_factorization(
            symmetric, local_rhs, eigenvalues, eigenvectors, rank, null_vectors
        )

        if self.native_bridge is not None:
            native_correction, _, native_null, native_rank = (
                self.native_bridge.pinv_solve(matrix, local_rhs, self.rank_tol)
            )
            scale = max(1.0, float(np.max(np.abs(result.correction))))
            discrepancy = float(np.max(np.abs(native_correction - result.correction)))
            if discrepancy > 1.0e-9 * scale:
                raise RuntimeError(
                    f"native/Python local solve mismatch on {patch}: "
                    f"{discrepancy:.3e}"
                )
            if native_rank != result.rank:
                raise RuntimeError(
                    f"native/Python rank mismatch on {patch}: "
                    f"{native_rank} vs {result.rank}"
                )
            result.native_null_component_norm = native_null
        return result

    # -- fault injection for the transactional tests ----------------------

    def inject_fault(self, patch: str, reason: str = "injected non-finite value"):
        """Force the next attempt on ``patch`` to produce an invalid update."""
        self._fault_injection[patch] = reason

    def clear_faults(self):
        self._fault_injection.clear()

    def _stage(self, patch: str, result):
        reason = self._fault_injection.get(patch)
        if reason is not None:
            return None, reason
        if not np.all(np.isfinite(result.correction)):
            return None, "non-finite local correction"
        if np.max(np.abs(result.correction)) > self.value_limit:
            return None, "local correction above safety limit"
        return result.correction.copy(), "ok"

    # -- sweep driver -----------------------------------------------------

    def run(self, initial_guess=None, max_iter=200, rtol=1.0e-10,
            reference=None, order=None, record_every=1):
        """Run multiplicative Schwarz sweeps until convergence or budget."""
        problem = self.problem
        u = np.zeros(problem.n_free) if initial_guess is None \
            else np.asarray(initial_guess, dtype=float).copy()
        if u.shape != (problem.n_free,):
            raise ValueError("initial guess has the wrong shape")

        if reference is None:
            reference = problem.direct_solve()
        order = list(problem.patches) if order is None else list(order)
        b_norm = float(np.linalg.norm(problem.b))

        self.history = []
        self.journal = []
        for sweep in range(1, max_iter + 1):
            committed, rejected = [], []
            for order_index, patch in enumerate(order):
                nodes = problem.patches[patch]
                residual = problem.residual(u)
                result = self.solve_patch(patch, residual[nodes])
                staged, reason = self._stage(patch, result)

                null_norm = float(np.linalg.norm(result.null_component))
                if staged is None:
                    rejected.append(patch)
                    self.journal.append(PatchJournalEntry(
                        sweep=sweep, order_index=order_index, patch=patch,
                        nodes=nodes.copy(), status=REJECTED, singular=result.singular,
                        rank=result.rank, size=result.size,
                        null_component_norm=null_norm,
                        correction_norm=float(np.linalg.norm(result.correction)),
                        reason=reason,
                    ))
                    # Stop the sweep: later patches must not observe a state
                    # that this rejected transaction never produced.
                    break

                # Commit point: only a validated staged correction reaches u.
                u[nodes] += staged
                committed.append(patch)
                self.journal.append(PatchJournalEntry(
                    sweep=sweep, order_index=order_index, patch=patch,
                    nodes=nodes.copy(), status=ACCEPTED, singular=result.singular,
                    rank=result.rank, size=result.size,
                    null_component_norm=null_norm,
                    correction_norm=float(np.linalg.norm(staged)),
                    reason="ok",
                ))

            if not rejected and self._coarse is not None:
                basis = self._coarse["basis"][:, 0]
                coarse_residual = (
                    self._coarse["rhs"]
                    - float(basis @ (problem.A @ u))
                )
                coarse_correction = (
                    coarse_residual / self._coarse["matrix"]
                ) * basis
                if np.all(np.isfinite(coarse_correction)):
                    u += coarse_correction

            rel_res = float(np.linalg.norm(problem.residual(u)) / b_norm)
            rel_err = float(np.linalg.norm(u - reference) / np.linalg.norm(reference))
            u_full = problem.expand_with_boundary(u)
            flux = self._boundary_flux(u_full)
            if sweep % record_every == 0 or sweep == 1:
                self.history.append(SweepRecord(
                    sweep=sweep, relative_residual=rel_res,
                    relative_error=rel_err, boundary_flux=flux,
                    committed=committed.copy(), rejected=rejected.copy(),
                ))
            if rel_res <= rtol:
                return u, SolveReport(
                    iterations=sweep, converged=True, history=self.history,
                    journal=self.journal,
                    singular_patches=self.singular_patch_names(),
                    cache_stats=self.cache.stats(),
                    final_relative_error=rel_err,
                    final_relative_residual=rel_res,
                )

        return u, SolveReport(
            iterations=max_iter, converged=False, history=self.history,
            journal=self.journal, singular_patches=self.singular_patch_names(),
            cache_stats=self.cache.stats(),
            final_relative_error=rel_err, final_relative_residual=rel_res,
        )

    def _boundary_flux(self, u_full) -> float:
        if self.native_bridge is not None:
            return self.native_bridge.boundary_flux(
                float(self.problem.kappa[-1]), float(u_full[-1]), float(u_full[-2])
            )
        return self.problem.boundary_flux(u_full)

    def singular_patch_names(self):
        names = []
        for patch, nodes in self.problem.patches.items():
            matrix = self.local_matrix(nodes)
            eigenvalues = np.linalg.eigvalsh(0.5 * (matrix + matrix.T))
            if eigenvalues[0] <= self.rank_tol * abs(eigenvalues[-1]):
                names.append(patch)
        return names

    # -- audit helpers ----------------------------------------------------

    def audit_lines(self):
        """Human-readable explanation of every accepted/rejected patch."""
        lines = []
        for entry in self.journal:
            tag = "OK " if entry.status == ACCEPTED else "REJ"
            if entry.singular:
                detail = (f"rank {entry.rank}/{entry.size}, unresolvable "
                          f"null component norm {entry.null_component_norm:.6e}")
            else:
                detail = f"full rank {entry.rank}/{entry.size}"
            lines.append(
                f"[sweep {entry.sweep:3d} #{entry.order_index}] {tag} {entry.patch} "
                f"nodes={entry.nodes.tolist()} {detail} reason={entry.reason}"
            )
        return lines
