"""Rank-aware retention of local rigid-body candidates.

Aggregation can leave a small or nearly degenerate aggregate on a narrow
edge.  The restrictions of translation and rotation candidates to that
aggregate may then be linearly dependent or nearly dependent.  This module
reveals the numerical rank of every local candidate block and builds a
compact tentative transfer whose coarse columns are exactly the retained
local basis directions.  Unlike a padded ``N_agg * K`` candidate space, the
compact transfer only allocates coarse degrees of freedom that survive the
rank test.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
from scipy.sparse import coo_matrix, csr_array, issparse

from ..multilevel import MultilevelSolver
from ..relaxation.smoothing import change_smoothers


class RigidCandidateError(ValueError):
    """Raised when a rigid-candidate input cannot be interpreted."""


@dataclass(frozen=True)
class LocalCandidateReport:
    """Rank and reconstruction information for one aggregate.

    Attributes
    ----------
    aggregate : int
        Aggregate column index.
    nodes : tuple[int, ...]
        Fine block/node indices belonging to the aggregate.
    block_size : int
        Number of displacement components per fine node.
    candidate_count : int
        Number of supplied global candidate columns.
    retained_rank : int
        Number of independent local basis directions retained.
    singular_values : tuple[float, ...]
        Non-increasing pivot residual norms from the stable QR rank reveal;
        they approximate the local singular values.
    singular_ratios : tuple[float, ...]
        Singular values divided by the largest singular value.
    rank_tolerance : float
        Relative cutoff used for rank selection.
    reconstruction_relative_error : float
        Local Frobenius reconstruction error after rank truncation.
    status : str
        Machine-readable status.
    explanation : str
        Human-readable interpretation.
    """

    aggregate: int
    nodes: tuple[int, ...]
    block_size: int
    candidate_count: int
    retained_rank: int
    singular_values: tuple[float, ...]
    singular_ratios: tuple[float, ...]
    rank_tolerance: float
    reconstruction_relative_error: float
    status: str
    explanation: str

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-friendly dictionary."""
        return asdict(self)


@dataclass
class ReducedCandidateTransfer:
    """Compact candidate transfer and its per-aggregate diagnostics.

    ``P`` has shape ``(fine_dofs, retained_coarse_dofs)`` and satisfies
    ``B ≈ P @ B_coarse`` for the supplied fine candidates.  Columns of
    ``P`` are orthonormal within each aggregate and the row supports of
    different aggregates are disjoint, so ``P.T @ P`` is the identity.
    """

    P: csr_array
    B_coarse: np.ndarray
    reports: list[LocalCandidateReport]
    coarse_offsets: np.ndarray
    rank_tolerance: float

    @property
    def fine_dofs(self) -> int:
        """Number of fine scalar degrees of freedom."""
        return self.P.shape[0]

    @property
    def retained_coarse_dofs(self) -> int:
        """Number of compact coarse basis columns."""
        return self.P.shape[1]

    def reconstruct(self, B: np.ndarray) -> np.ndarray:
        """Reconstruct fine candidates from the compact coarse candidates."""
        return np.asarray(self.P @ self.B_coarse)

    def reconstruction_errors(self, B: np.ndarray) -> np.ndarray:
        """Return relative Frobenius error for every candidate column."""
        B = np.asarray(B, dtype=np.float64)
        B_hat = self.reconstruct(B)
        errors = np.empty(B.shape[1], dtype=np.float64)
        for column in range(B.shape[1]):
            denominator = max(float(np.linalg.norm(B[:, column])),
                              np.finfo(np.float64).tiny)
            errors[column] = np.linalg.norm(
                B[:, column] - B_hat[:, column]) / denominator
        return errors

    def summary(self) -> dict[str, Any]:
        """Return JSON-friendly storage and rank summary."""
        ranks = [report.retained_rank for report in self.reports]
        return {
            'fine_dofs': int(self.fine_dofs),
            'aggregate_count': len(self.reports),
            'retained_coarse_dofs': int(self.retained_coarse_dofs),
            'retained_ranks': ranks,
            'empty_or_unusable_aggregates': [
                report.aggregate for report in self.reports
                if report.retained_rank == 0
            ],
            'P_nnz': int(self.P.nnz),
            'P_bytes': int(self.P.data.nbytes + self.P.indices.nbytes
                           + self.P.indptr.nbytes),
            'B_coarse_shape': list(self.B_coarse.shape),
            'rank_tolerance': float(self.rank_tolerance),
            'reports': [report.to_dict() for report in self.reports],
        }


def _rank_revealing_qr(matrix: np.ndarray,
                       rank_tol: float) -> tuple[np.ndarray, tuple[float, ...],
                                                  tuple[float, ...], int, float]:
    """Compute a scale-relative column-pivoted MGS basis.

    The small local candidate blocks have at most six columns in two- or
    three-dimensional elasticity.  Avoiding a full LAPACK SVD keeps this
    diagnostic deterministic and lightweight and avoids loading a second
    linear-algebra runtime into native-audit processes.  The returned pivot
    norms are descending residual norms and serve as QR singular-value
    approximations for the rank report.
    """
    work = np.array(matrix, dtype=np.float64, copy=True)
    rows, columns = work.shape
    column_norms = np.sqrt(np.sum(work * work, axis=0)) if columns else np.array([])
    scale = float(column_norms.max()) if column_norms.size else 0.0
    if scale == 0.0:
        empty_basis = np.zeros((rows, 0), dtype=np.float64)
        return empty_basis, (), (), 0, 0.0

    machine_floor = max(rows, columns) * np.finfo(np.float64).eps * scale
    cutoff = max(rank_tol * scale, machine_floor)
    remaining = list(range(columns))
    basis_columns: list[np.ndarray] = []
    pivot_values: list[float] = []

    for _ in range(min(rows, columns)):
        residual_norms = np.sqrt(np.sum(work[:, remaining] ** 2, axis=0))
        if residual_norms.size == 0:
            break
        local_best = int(np.argmax(residual_norms))
        column = remaining[local_best]
        pivot_vector = work[:, column].copy()
        for previous in basis_columns:
            for _ in range(2):
                coefficient = np.sum(previous * pivot_vector)
                pivot_vector -= coefficient * previous
        pivot_norm = float(np.sqrt(np.sum(pivot_vector * pivot_vector)))
        if pivot_norm <= cutoff:
            break
        basis_column = pivot_vector / pivot_norm
        basis_columns.append(basis_column)
        pivot_values.append(pivot_norm)
        remaining.pop(local_best)
        if remaining:
            remaining_matrix = work[:, remaining]
            for _ in range(2):
                coefficients = np.sum(
                    basis_column[:, None] * remaining_matrix, axis=0)
                remaining_matrix -= (
                    basis_column[:, None] * coefficients[None, :])

    rank = len(basis_columns)
    if rank == 0:
        empty_basis = np.zeros((rows, 0), dtype=np.float64)
        return empty_basis, (), (), 0, float(np.linalg.norm(matrix))

    basis = np.column_stack(basis_columns)
    coefficients = np.sum(basis[:, :, None] * matrix[:, None, :], axis=0)
    reconstructed = np.sum(basis[:, :, None] * coefficients[None, :, :],
                           axis=1)
    matrix_norm = float(np.linalg.norm(matrix))
    reconstruction_error = float(
        np.linalg.norm(matrix - reconstructed) / max(matrix_norm, np.finfo(float).tiny))
    ratios = tuple(value / pivot_values[0] for value in pivot_values)
    return basis, tuple(pivot_values), ratios, rank, reconstruction_error


def rigid_body_modes(vertices: np.ndarray, dim: int = 2,
                    center: np.ndarray | str | None = None,
                    scale: float = 1.0) -> np.ndarray:
    """Construct translation and rotation candidate columns.

    In two dimensions the columns are ``(e_x, e_y, (-y, x))`` in
    displacement-component order.  In three dimensions they are the three
    translations and the three coordinate-axis rotations.  ``center`` may be
    a coordinate vector or ``'centroid'``; the default is the origin, which
    matches :func:`pyamg.gallery.elasticity.linear_elasticity_p1`.
    """
    coordinates = np.asarray(vertices, dtype=np.float64)
    if coordinates.ndim != 2 or coordinates.shape[1] != dim:
        raise RigidCandidateError(
            f'expected vertices with shape (n_nodes, {dim}), got '
            f'{coordinates.shape}')
    if not np.isfinite(coordinates).all():
        raise RigidCandidateError('vertices contain NaN or infinite values')

    if center is None:
        reference = np.zeros(dim, dtype=np.float64)
    elif isinstance(center, str):
        if center != 'centroid':
            raise RigidCandidateError(f"unsupported center {center!r}")
        reference = coordinates.mean(axis=0)
    else:
        reference = np.asarray(center, dtype=np.float64)
        if reference.shape != (dim,):
            raise RigidCandidateError(f'center must have shape ({dim},)')

    relative = (coordinates - reference) * float(scale)
    node_count = coordinates.shape[0]
    candidate_count = dim * (dim + 1) // 2
    modes = np.zeros((node_count * dim, candidate_count), dtype=np.float64)

    for axis in range(dim):
        modes[axis::dim, axis] = 1.0

    rotation_column = dim
    if dim == 2:
        modes[0::2, rotation_column] = -relative[:, 1]
        modes[1::2, rotation_column] = relative[:, 0]
    elif dim == 3:
        modes[0::3, rotation_column + 0] = -relative[:, 1]
        modes[1::3, rotation_column + 0] = relative[:, 0]
        modes[0::3, rotation_column + 1] = -relative[:, 2]
        modes[2::3, rotation_column + 1] = relative[:, 0]
        modes[1::3, rotation_column + 2] = -relative[:, 2]
        modes[2::3, rotation_column + 2] = relative[:, 1]
    else:
        raise RigidCandidateError(f'unsupported spatial dimension {dim}')

    return modes


def classify_rigid_direction(direction: np.ndarray,
                             vertices: np.ndarray, dim: int = 2,
                             rigid_tol: float = 1e-9) -> dict[str, Any]:
    """Classify one candidate direction against the rigid-body subspace.

    Returns a dictionary with ``status`` set to ``rigid``, ``zero``,
    ``invalid_non_rigid``, or ``invalid_nonfinite``.  The returned residual
    is a scale-independent projection residual.
    """
    vector = np.asarray(direction, dtype=np.float64).reshape(-1)
    modes = rigid_body_modes(vertices, dim=dim)
    expected_size = modes.shape[0]
    result: dict[str, Any] = {
        'status': 'invalid_shape',
        'relative_rigid_residual': None,
        'rigid_coefficients': None,
        'norm': float(np.linalg.norm(vector)),
        'explanation': '',
    }

    if vector.size != expected_size:
        result['explanation'] = (
            f'direction has {vector.size} components but the mesh has '
            f'{expected_size} scalar DOFs')
        return result
    if not np.isfinite(vector).all():
        result['status'] = 'invalid_nonfinite'
        result['norm'] = None
        result['explanation'] = 'candidate contains NaN or infinite values'
        return result
    if result['norm'] == 0.0:
        result['status'] = 'zero'
        result['relative_rigid_residual'] = 0.0
        result['rigid_coefficients'] = np.zeros(modes.shape[1]).tolist()
        result['explanation'] = 'candidate is the zero vector and carries no mode'
        return result

    basis, _, basis_ratios, rigid_rank, _ = _rank_revealing_qr(
        modes, rank_tol=1e-12)
    coefficients = np.sum(basis * vector[:, None], axis=0)
    projection = np.sum(basis * coefficients[None, :], axis=1)
    residual = vector - projection
    relative_residual = float(np.linalg.norm(residual) / result['norm'])
    result['relative_rigid_residual'] = relative_residual
    result['rigid_coefficients'] = [float(value) for value in coefficients]
    result['rigid_basis_rank'] = int(rigid_rank)
    result['rigid_basis_ratios'] = list(basis_ratios)

    if relative_residual <= rigid_tol:
        result['status'] = 'rigid'
        result['explanation'] = (
            'direction lies in the translation/rotation span and can be '
            'reconstructed from retained rigid candidates')
    else:
        result['status'] = 'invalid_non_rigid'
        result['explanation'] = (
            f'direction has relative rigid-subspace residual '
            f'{relative_residual:.3e}; it contains strain or another '
            'non-rigid component and must not be reported as a rigid mode')
    return result


def select_retained_candidates(
        AggOp: csr_array, B: np.ndarray,
        rank_tol: float = 1e-11) -> ReducedCandidateTransfer:
    """Select scale-invariant local candidate bases and compact transfer.

    Parameters
    ----------
    AggOp : csr_array
        Node-to-aggregate matrix with shape ``(n_nodes, n_aggregates)``.
        Each row normally contains one nonzero aggregate identifier.
    B : array
        Fine candidates with shape ``(n_nodes * block_size, n_candidates)``.
    rank_tol : float, default=1e-11
        Relative QR pivot cutoff.  A pivot direction is retained when its
        residual norm is larger than ``rank_tol * largest column norm``
        and the floating-point noise floor.

    Returns
    -------
    ReducedCandidateTransfer
        Compact sparse prolongator, coarse candidate coefficients, and reports.
    """
    if not issparse(AggOp) or AggOp.format != 'csr':
        raise RigidCandidateError('AggOp must be a CSR sparse array')
    if not 0.0 <= rank_tol < 1.0:
        raise RigidCandidateError('rank_tol must lie in [0, 1)')

    aggregation = AggOp.tocsr()
    candidates = np.asarray(B)
    if candidates.ndim != 2:
        raise RigidCandidateError('B must be two-dimensional')
    if np.issubdtype(candidates.dtype, np.complexfloating):
        raise RigidCandidateError('this audit path requires real candidates')
    if not np.issubdtype(candidates.dtype, np.floating):
        candidates = candidates.astype(np.float64)
    else:
        candidates = candidates.astype(np.float64, copy=False)

    n_nodes, n_aggregates = aggregation.shape
    if candidates.shape[0] % n_nodes != 0:
        raise RigidCandidateError(
            f'B has {candidates.shape[0]} rows, incompatible with '
            f'{n_nodes} aggregate rows')
    block_size = candidates.shape[0] // n_nodes
    candidate_count = candidates.shape[1]
    if not np.isfinite(candidates).all():
        raise RigidCandidateError('B contains NaN or infinite candidate values')

    by_aggregate = aggregation.tocsc()
    row_indices: list[np.ndarray] = []
    column_indices: list[np.ndarray] = []
    data_blocks: list[np.ndarray] = []
    coarse_parts: list[np.ndarray] = []
    reports: list[LocalCandidateReport] = []
    coarse_offsets = np.zeros(n_aggregates + 1, dtype=np.int64)
    coarse_offset = 0

    for aggregate in range(n_aggregates):
        start = int(by_aggregate.indptr[aggregate])
        end = int(by_aggregate.indptr[aggregate + 1])
        nodes = by_aggregate.indices[start:end].astype(np.int64, copy=False)
        coarse_offsets[aggregate] = coarse_offset

        if nodes.size == 0:
            coarse_offsets[aggregate + 1] = coarse_offset
            reports.append(LocalCandidateReport(
                aggregate=aggregate, nodes=(), block_size=block_size,
                candidate_count=candidate_count, retained_rank=0,
                singular_values=(), singular_ratios=(),
                rank_tolerance=rank_tol,
                reconstruction_relative_error=0.0,
                status='empty_aggregate',
                explanation='aggregate has no fine nodes; its coarse column '
                            'is omitted without disabling neighbors'))
            continue

        local = candidates.reshape(n_nodes, block_size, candidate_count)[nodes]
        local_matrix = np.ascontiguousarray(local.reshape(-1, candidate_count))
        local_norm = float(np.linalg.norm(local_matrix))
        if local_norm == 0.0:
            reports.append(LocalCandidateReport(
                aggregate=aggregate, nodes=tuple(int(i) for i in nodes),
                block_size=block_size, candidate_count=candidate_count,
                retained_rank=0, singular_values=(), singular_ratios=(),
                rank_tolerance=rank_tol,
                reconstruction_relative_error=0.0,
                status='no_retainable_candidate',
                explanation='all restricted candidate values are zero; this '
                            'aggregate contributes no coarse DOF and adjacent '
                            'aggregates remain active'))
            continue

        basis, singular_values, ratios, rank, local_error = (
            _rank_revealing_qr(local_matrix, rank_tol))

        if rank == 0:
            reports.append(LocalCandidateReport(
                aggregate=aggregate, nodes=tuple(int(i) for i in nodes),
                block_size=block_size, candidate_count=candidate_count,
                retained_rank=0,
                singular_values=tuple(float(v) for v in singular_values),
                singular_ratios=ratios, rank_tolerance=rank_tol,
                reconstruction_relative_error=1.0 if local_norm else 0.0,
                status='no_retainable_candidate',
                explanation='every local singular direction is below the '
                            'scale-relative rank cutoff'))
            continue

        coarse_coefficients = np.sum(
            basis[:, :, None] * local_matrix[:, None, :], axis=0)
        global_dofs = (
            nodes[:, None] * block_size
            + np.arange(block_size, dtype=np.int64)[None, :]
        ).reshape(-1)
        entry_count = global_dofs.size * rank
        row_indices.append(np.repeat(global_dofs, rank))
        column_indices.append(
            coarse_offset
            + np.tile(np.arange(rank, dtype=np.int64), global_dofs.size))
        data_blocks.append(np.ascontiguousarray(basis.ravel()))
        coarse_parts.append(coarse_coefficients)
        coarse_offset += rank
        coarse_offsets[aggregate + 1] = coarse_offset

        maximum_possible_rank = min(local_matrix.shape)
        if rank == maximum_possible_rank and rank >= candidate_count:
            status = 'full_candidate_rank'
            explanation = (
                f'all {candidate_count} supplied candidates are locally '
                'independent')
        elif rank == maximum_possible_rank:
            status = 'dimension_limited'
            explanation = (
                f'the aggregate has only {rank} independent displacement '
                f'directions for {candidate_count} candidates; extra modes '
                'are represented as combinations of the retained basis')
        elif local_error <= rank_tol:
            status = 'near_degenerate_retained'
            smallest_ratio = ratios[rank - 1] if rank else 0.0
            explanation = (
                f'retained rank {rank}; smallest retained singular ratio '
                f'{smallest_ratio:.3e}; truncated directions are below '
                f'{rank_tol:.0e}')
        else:
            status = 'rank_reduced'
            explanation = (
                f'retained rank {rank}; local reconstruction error '
                f'{local_error:.3e}')

        reports.append(LocalCandidateReport(
            aggregate=aggregate, nodes=tuple(int(i) for i in nodes),
            block_size=block_size, candidate_count=candidate_count,
            retained_rank=rank,
            singular_values=tuple(float(v) for v in singular_values),
            singular_ratios=ratios, rank_tolerance=rank_tol,
            reconstruction_relative_error=local_error,
            status=status, explanation=explanation))

    if row_indices:
        rows = np.concatenate(row_indices)
        columns = np.concatenate(column_indices)
        data = np.concatenate(data_blocks)
        P = coo_matrix(
            (data, (rows, columns)),
            shape=(n_nodes * block_size, coarse_offset)).tocsr()
        P.sort_indices()
        P.sum_duplicates()
    else:
        P = csr_array((n_nodes * block_size, 0), dtype=np.float64)

    if coarse_parts:
        B_coarse = np.vstack(coarse_parts).astype(np.float64, copy=False)
    else:
        B_coarse = np.empty((0, candidate_count), dtype=np.float64)

    coarse_offsets[-1] = coarse_offset

    return ReducedCandidateTransfer(
        P=P, B_coarse=B_coarse, reports=reports,
        coarse_offsets=coarse_offsets, rank_tolerance=rank_tol)


def build_reduced_candidate_solver(
        A: Any, transfer: ReducedCandidateTransfer,
        prolongator: csr_array | None = None,
        coarse_solver: str = 'splu',
        presmoother: tuple[str, dict[str, Any]] = (
            'gauss_seidel', {'sweep': 'forward'}),
        postsmoother: tuple[str, dict[str, Any]] = (
            'gauss_seidel', {'sweep': 'backward'})) -> MultilevelSolver:
    """Build a two-level PyAMG solver using a compact candidate transfer."""
    P = transfer.P.tocsr() if prolongator is None else prolongator.tocsr()
    R = P.T.tocsr()
    A_coarse = (R @ A @ P).tocsr()
    A_coarse.sum_duplicates()

    fine_level = MultilevelSolver.Level()
    fine_level.A = A
    fine_level.P = P
    fine_level.R = R
    coarse_level = MultilevelSolver.Level()
    coarse_level.A = A_coarse

    ml = MultilevelSolver([fine_level, coarse_level],
                          coarse_solver=coarse_solver)
    change_smoothers(ml, presmoother=presmoother, postsmoother=postsmoother)
    return ml


def json_safe(value: Any) -> Any:
    """Convert NumPy scalars/arrays and sparse objects to JSON-safe data."""
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, (np.floating, np.integer)):
        return value.item()
    if issparse(value):
        return {'format': value.format, 'shape': list(value.shape),
                'nnz': int(value.nnz)}
    if isinstance(value, (MultilevelSolver, ReducedCandidateTransfer)):
        return repr(value)
    return value
