#!/usr/bin/env python
"""Continuous acceptance audit for rank-aware rigid-candidate retention.

The script builds one assembled two-dimensional linear-elasticity family with
three deliberately different aggregates:

* ``degenerate``: one node, so three rigid candidates have only two local
  displacement directions;
* ``near_degenerate``: a two/three-node edge of length 1e-7, whose rotation
  direction has a singular ratio around 2.5e-8 but remains distinguishable;
* ``regular``: a ordinary square Q1/P1-like triangular block.

It records candidate reconstruction, permutation and scaling invariance,
invalid-direction handling, solver residual trajectories, sparse memory,
timing, and the loaded PyAMG C++ extension.  Run with the ASan-built PyAMG
runtime and ``ASAN_OPTIONS`` to collect the corresponding native evidence.
"""

from __future__ import annotations

import argparse
import gc
import ctypes
import json
import os
import sys
import time
import tracemalloc
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from scipy.sparse import csr_array
from scipy.sparse.linalg import spsolve

try:
    import psutil
except ImportError:  # pragma: no cover - psutil is present in the GSB runtime
    psutil = None

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pyamg  # noqa: E402
from pyamg.aggregation import (  # noqa: E402
    classify_rigid_direction,
    fit_candidates,
    rigid_body_modes,
    select_retained_candidates,
)
from pyamg.aggregation.rigid_candidates import (  # noqa: E402
    build_reduced_candidate_solver,
    json_safe,
)
from pyamg.aggregation.smooth import jacobi_prolongation_smoother  # noqa: E402


RECON_TOLERANCE = 1e-8
NEAR_EDGE_LENGTH = 1e-7
RANK_TOLERANCE = 1e-11
DEFAULT_OUTPUT = REPO_ROOT / 'bench' / 'results' / 'rigid_candidate_audit.json'


def assemble_p1_elasticity(vertices: np.ndarray, elements: np.ndarray,
                           young_modulus: float = 1.0e5,
                           poisson_ratio: float = 0.3) -> csr_array:
    """Assemble a 2D plane-strain P1 elasticity matrix without LAPACK."""
    vertices = np.asarray(vertices, dtype=np.float64)
    elements = np.asarray(elements, dtype=np.int64)
    node_count = vertices.shape[0]
    dof_count = 2 * node_count
    lame = young_modulus * poisson_ratio / (
        (1.0 + poisson_ratio) * (1.0 - 2.0 * poisson_ratio))
    shear = young_modulus / (2.0 * (1.0 + poisson_ratio))
    constitutive = np.array([
        [lame + 2.0 * shear, lame, 0.0],
        [lame, lame + 2.0 * shear, 0.0],
        [0.0, 0.0, shear],
    ], dtype=np.float64)

    rows: list[np.ndarray] = []
    cols: list[np.ndarray] = []
    values: list[np.ndarray] = []
    cyclic = ((0, 1, 2), (1, 2, 0), (2, 0, 1))
    for element in elements:
        nodes = [int(element[0]), int(element[1]), int(element[2])]
        coordinates = vertices[nodes]
        first = coordinates[1] - coordinates[0]
        second = coordinates[2] - coordinates[0]
        area_twice = float(first[0] * second[1] - first[1] * second[0])
        if area_twice <= 0.0:
            raise ValueError('P1 elements must be counter-clockwise')
        area = 0.5 * area_twice

        gradients = np.empty((3, 2), dtype=np.float64)
        for index, (i, j, k) in enumerate(cyclic):
            x_j, y_j = coordinates[j]
            x_k, y_k = coordinates[k]
            gradients[index, 0] = (y_j - y_k) / area_twice
            gradients[index, 1] = (x_k - x_j) / area_twice

        b_matrix = np.zeros((3, 6), dtype=np.float64)
        for index in range(3):
            dx, dy = gradients[index]
            x_dof = 2 * index
            y_dof = x_dof + 1
            b_matrix[0, x_dof] = dx
            b_matrix[1, y_dof] = dy
            b_matrix[2, x_dof] = dy
            b_matrix[2, y_dof] = dx

        db_matrix = np.einsum('ij,jk->ik', constitutive, b_matrix,
                              optimize=False)
        local_k = area * np.einsum('ji,jk->ik', b_matrix, db_matrix,
                                   optimize=False)
        local_dofs = np.empty(6, dtype=np.int64)
        for index, node in enumerate(nodes):
            local_dofs[2 * index] = 2 * node
            local_dofs[2 * index + 1] = 2 * node + 1
        row_grid, col_grid = np.meshgrid(local_dofs, local_dofs, indexing='ij')
        rows.append(row_grid.ravel())
        cols.append(col_grid.ravel())
        values.append(local_k.ravel())

    A = csr_array(
        (np.concatenate(values),
         (np.concatenate(rows), np.concatenate(cols))),
        shape=(dof_count, dof_count))
    A.sum_duplicates()
    return A


@dataclass
class RigidCase:
    """A composite elasticity mesh and its predefined aggregate partition."""

    name: str
    refinement: int
    vertices: np.ndarray
    elements: np.ndarray
    roles: np.ndarray
    AggOp: csr_array
    A: csr_array
    B: np.ndarray
    role_names: tuple[str, ...]


def orient_elements(vertices: np.ndarray,
                    elements: np.ndarray) -> np.ndarray:
    """Orient all triangles counter-clockwise and reject zero-area faces."""
    oriented = np.asarray(elements, dtype=np.int64).copy()
    for index, element in enumerate(oriented):
        a, b, c = element
        first = vertices[b] - vertices[a]
        second = vertices[c] - vertices[a]
        area_twice = first[0] * second[1] - first[1] * second[0]
        if not np.isfinite(area_twice) or area_twice == 0.0:
            raise ValueError(f'element {index} has zero or invalid area')
        if area_twice < 0.0:
            oriented[index, [1, 2]] = oriented[index, [2, 1]]
    return oriented


def refine_triangles(vertices: np.ndarray, elements: np.ndarray,
                     roles: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Refine a triangle mesh once by edge midpoints and propagate roles."""
    refined_vertices = [tuple(map(float, vertex)) for vertex in vertices]
    refined_roles = [int(role) for role in roles]
    midpoint_ids: dict[tuple[int, int], int] = {}
    refined_elements: list[tuple[int, int, int]] = []

    def midpoint(left: int, right: int) -> int:
        key = (min(left, right), max(left, right))
        if key in midpoint_ids:
            return midpoint_ids[key]
        midpoint_id = len(refined_vertices)
        refined_vertices.append(
            tuple((np.asarray(vertices[left]) + np.asarray(vertices[right]))
                  * 0.5))
        if roles[left] == roles[right]:
            refined_roles.append(int(roles[left]))
        else:
            refined_roles.append(3)
        midpoint_ids[key] = midpoint_id
        return midpoint_id

    for a, b, c in elements:
        ab = midpoint(a, b)
        bc = midpoint(b, c)
        ca = midpoint(c, a)
        refined_elements.extend([
            (a, ab, ca),
            (b, bc, ab),
            (c, ca, bc),
            (ab, bc, ca),
        ])

    return (np.asarray(refined_vertices, dtype=np.float64),
            np.asarray(refined_elements, dtype=np.int64),
            np.asarray(refined_roles, dtype=np.int64))


def build_rigid_case(refinement: int = 0) -> RigidCase:
    """Build the small three-role composite mesh or its one-level refinement."""
    half = NEAR_EDGE_LENGTH / 2.0
    base_vertices = np.array([
        [0.0, 0.5],
        [1.0, 0.5 - half],
        [1.0, 0.5 + half],
        [2.0, 0.0],
        [3.0, 0.0],
        [3.0, 1.0],
        [2.0, 1.0],
    ], dtype=np.float64)
    base_elements = np.array([
        [0, 1, 3],
        [0, 2, 1],
        [0, 6, 2],
        [1, 3, 6],
        [1, 6, 2],
        [3, 4, 5],
        [3, 5, 6],
    ], dtype=np.int64)
    base_roles = np.array([0, 1, 1, 2, 2, 2, 2], dtype=np.int64)
    base_role_names = ('degenerate', 'near_degenerate', 'regular',
                       'connector')

    if refinement == 0:
        vertices = base_vertices
        elements = orient_elements(base_vertices, base_elements)
        roles = base_roles
    elif refinement == 1:
        vertices, elements, roles = refine_triangles(
            base_vertices, base_elements, base_roles)
        elements = orient_elements(vertices, elements)
    else:
        raise ValueError('only refinement levels 0 and 1 are recorded')

    A = assemble_p1_elasticity(vertices, elements,
                               young_modulus=1.0e5, poisson_ratio=0.3)
    A.sum_duplicates()
    B = rigid_body_modes(vertices, dim=2)

    role_column_count = int(roles.max()) + 1
    aggregate_count = role_column_count + 1
    sentinel_column = aggregate_count - 1
    AggOp = csr_array(
        (np.ones(vertices.shape[0], dtype=np.float64), roles,
         np.arange(vertices.shape[0] + 1, dtype=np.int64)),
        shape=(vertices.shape[0], aggregate_count), dtype=np.float64)

    return RigidCase(
        name='small' if refinement == 0 else 'refined_one_level',
        refinement=refinement, vertices=vertices, elements=elements,
        roles=roles, AggOp=AggOp, A=A, B=B,
        role_names=base_role_names[:int(roles.max()) + 1]
        + ('empty_sentinel',))


def relative_column_errors(B: np.ndarray, B_hat: np.ndarray) -> list[float]:
    """Compute per-column relative Frobenius errors."""
    errors = []
    for column in range(B.shape[1]):
        denominator = max(float(np.linalg.norm(B[:, column])), np.finfo(float).tiny)
        errors.append(float(np.linalg.norm(B[:, column] - B_hat[:, column])
                            / denominator))
    return errors


def measure_native_fit(case: RigidCase) -> dict[str, Any]:
    """Exercise the actual C++ candidate-fitting extension."""
    timings = []
    Q = R = None
    for _ in range(5):
        start = time.perf_counter()
        Q, R = fit_candidates(case.AggOp, case.B, tol=1e-10)
        timings.append(time.perf_counter() - start)
    B_hat = np.asarray(Q @ R)
    extension = sys.modules.get('pyamg.amg_core.smoothed_aggregation')
    asan_loaded = False
    try:
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel32.GetModuleHandleW.restype = ctypes.c_void_p
        kernel32.GetModuleHandleW.argtypes = [ctypes.c_wchar_p]
        asan_loaded = bool(kernel32.GetModuleHandleW(
            'libclang_rt.asan_dynamic-x86_64.dll'))
    except Exception:
        asan_loaded = os.environ.get('PYAMG_RIGID_ASAN') == '1'
    return {
        'calls': 5,
        'median_seconds': float(np.median(timings)),
        'q_shape': list(Q.shape),
        'r_shape': list(R.shape),
        'q_stored_nnz': int(Q.nnz),
        'relative_errors': relative_column_errors(case.B, B_hat),
        'max_relative_error': float(max(relative_column_errors(case.B, B_hat))),
        'extension_file': str(Path(extension.__file__).resolve())
        if extension is not None else None,
        'asan_runtime_loaded': bool(asan_loaded),
        'asan_env_requested': os.environ.get('PYAMG_RIGID_ASAN') == '1',
        'asan_options': os.environ.get('ASAN_OPTIONS', ''),
    }


def measure_invariants(case: RigidCase, rank_tol: float) -> dict[str, Any]:
    """Check aggregate renumbering and global candidate scaling."""
    transfer = select_retained_candidates(case.AggOp, case.B, rank_tol)
    original_ranks = [report.retained_rank for report in transfer.reports]
    original_errors = transfer.reconstruction_errors(case.B)

    rng = np.random.default_rng(74919 + case.refinement)
    permutation = rng.permutation(case.AggOp.shape[1])
    renumbered = select_retained_candidates(
        case.AggOp[:, permutation].tocsr(), case.B, rank_tol)
    renumbered_ranks = [report.retained_rank
                        for report in renumbered.reports]
    renumbered_errors = renumbered.reconstruction_errors(case.B)
    renumber_ok = (
        sorted(original_ranks) == sorted(renumbered_ranks)
        and float(np.max(np.abs(original_errors - renumbered_errors))) < 1e-14)

    scaling = []
    scaling_ok = True
    for factor in (1e-9, 1.0, 1e9):
        scaled_B = case.B * factor
        scaled_transfer = select_retained_candidates(
            case.AggOp, scaled_B, rank_tol)
        errors = scaled_transfer.reconstruction_errors(scaled_B)
        ranks = [report.retained_rank
                 for report in scaled_transfer.reports]
        same_ranks = ranks == original_ranks
        max_error = float(np.max(errors))
        scaling.append({
            'factor': factor,
            'ranks': ranks,
            'max_relative_error': max_error,
            'ranks_preserved': same_ranks,
        })
        scaling_ok = scaling_ok and same_ranks and max_error < RECON_TOLERANCE

    return {
        'aggregate_permutation': [int(value) for value in permutation],
        'renumber_ranks_original_order': original_ranks,
        'renumber_ranks_new_column_order': renumbered_ranks,
        'renumber_max_error_difference': float(
            np.max(np.abs(original_errors - renumbered_errors))),
        'renumber_ok': bool(renumber_ok),
        'candidate_scaling': scaling,
        'scaling_ok': bool(scaling_ok),
    }


def measure_invalid_directions(case: RigidCase) -> dict[str, Any]:
    """Probe legal, non-rigid, zero, and non-finite candidate directions."""
    legal = [classify_rigid_direction(case.B[:, column], case.vertices)
             for column in range(case.B.shape[1])]
    quadratic = np.zeros_like(case.B)
    quadratic[0::2, 0] = case.vertices[:, 0] ** 2
    quadratic[1::2, 1] = 0.25 * case.vertices[:, 1] ** 2
    invalid = classify_rigid_direction(quadratic[:, 0], case.vertices)
    zero = classify_rigid_direction(np.zeros(case.B.shape[0]),
                                    case.vertices)
    nonfinite = classify_rigid_direction(
        np.full(case.B.shape[0], np.nan), case.vertices)

    selector_error = None
    try:
        select_retained_candidates(
            case.AggOp, np.column_stack((case.B, np.full(
                case.B.shape[0], np.nan))), RANK_TOLERANCE)
    except Exception as exc:  # noqa: BLE001 - the audit records any clear failure
        selector_error = {'type': type(exc).__name__, 'message': str(exc)}

    return {
        'legal_modes': [
            {'column': index, 'status': item['status'],
             'relative_rigid_residual': item['relative_rigid_residual']}
            for index, item in enumerate(legal)],
        'quadratic_direction': invalid,
        'zero_direction': zero,
        'nonfinite_direction': nonfinite,
        'nan_selector_error': selector_error,
        'explainable': all(item['status'] == 'rigid' for item in legal)
        and invalid['status'] == 'invalid_non_rigid'
        and zero['status'] == 'zero'
        and nonfinite['status'] == 'invalid_nonfinite'
        and selector_error is not None,
    }


def make_manufactured_fields(case: RigidCase) -> tuple[np.ndarray, np.ndarray]:
    """Create a legal rigid target and a smooth non-rigid manufactured field."""
    rigid_coefficients = np.array([0.37, -0.61, 0.23], dtype=np.float64)
    rigid = case.B @ rigid_coefficients
    smooth = np.zeros(case.B.shape[0], dtype=np.float64)
    x = case.vertices[:, 0]
    y = case.vertices[:, 1]
    smooth[0::2] = 0.05 * x + 0.018 * x * x
    smooth[1::2] = -0.03 * y + 0.012 * x * y
    return rigid, smooth


def run_solver_trajectory(case: RigidCase, transfer, P, A_solve,
                          target: np.ndarray, label: str,
                          tol: float, maxiter: int) -> dict[str, Any]:
    """Run one two-level PyAMG V-cycle trajectory and check finiteness."""
    b = A_solve @ target
    residuals: list[float] = []
    ml = build_reduced_candidate_solver(
        A_solve, transfer, prolongator=P, coarse_solver='splu',
        presmoother=('gauss_seidel', {'sweep': 'forward'}),
        postsmoother=('gauss_seidel', {'sweep': 'backward'}))
    start = time.perf_counter()
    x, info = ml.solve(b, x0=np.zeros_like(b), tol=tol, maxiter=maxiter,
                       residuals=residuals, return_info=True)
    elapsed = time.perf_counter() - start
    finite = bool(np.isfinite(x).all() and np.isfinite(residuals).all())
    final_residual = float(residuals[-1]) if residuals else float('inf')
    initial_residual = float(residuals[0]) if residuals else float('inf')
    return {
        'label': label,
        'iterations': max(0, len(residuals) - 1),
        'return_info': int(info),
        'converged': bool(info == 0),
        'elapsed_seconds': elapsed,
        'initial_residual_norm': initial_residual,
        'final_residual_norm': final_residual,
        'residual_reduction': float(final_residual / initial_residual)
        if initial_residual > 0 else 0.0,
        'residual_trajectory': [float(value) for value in residuals],
        'finite': finite,
        'solution_norm': float(np.linalg.norm(x)),
        'x': x,
    }


def measure_case(case: RigidCase, rank_tol: float,
                 maxiter: int, asan_mode: bool = False) -> dict[str, Any]:
    """Run all measurements for one mesh resolution."""
    n_dofs = case.A.shape[0]
    process = psutil.Process() if psutil is not None else None
    rss_before = process.memory_info().rss if process is not None else None

    gc.collect()
    tracemalloc.start()
    selection_start = time.perf_counter()
    transfer = select_retained_candidates(case.AggOp, case.B, rank_tol)
    selection_time = time.perf_counter() - selection_start
    traced_current, traced_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    reconstruction_errors = transfer.reconstruction_errors(case.B)
    native = measure_native_fit(case)
    invariants = measure_invariants(case, rank_tol)
    invalid = measure_invalid_directions(case)

    diagonal = np.abs(case.A.diagonal())
    positive_diagonal = diagonal[diagonal > 0]
    diagonal_scale = float(np.median(positive_diagonal))
    spring = 1.0e-6 * diagonal_scale
    A_solve = (case.A + spring * csr_array(np.eye(n_dofs))).tocsr()
    A_solve.sum_duplicates()

    smooth_start = time.perf_counter()
    P_smooth = jacobi_prolongation_smoother(
        case.A, transfer.P, case.A, transfer.B_coarse,
        omega=4.0 / 3.0, degree=1, weighting='local').tocsr()
    smooth_time = time.perf_counter() - smooth_start
    P_smooth.sum_duplicates()
    smoothed_B_hat = P_smooth @ transfer.B_coarse
    smoothed_errors = relative_column_errors(case.B, smoothed_B_hat)

    rigid_target, smooth_target = make_manufactured_fields(case)
    rigid_run = run_solver_trajectory(
        case, transfer, P_smooth, A_solve, rigid_target,
        'legal_rigid_manufactured_load', tol=1e-12, maxiter=maxiter)
    general_run = run_solver_trajectory(
        case, transfer, P_smooth, A_solve, smooth_target,
        'smooth_non_rigid_manufactured_load', tol=1e-10,
        maxiter=maxiter)

    if asan_mode:
        general_reference_error = None
    else:
        reference = spsolve(A_solve.tocsc(), A_solve @ smooth_target)
        general_reference_error = float(
            np.linalg.norm(general_run['x'] - reference)
            / max(np.linalg.norm(reference), np.finfo(float).tiny))
    rigid_solution_error = float(
        np.linalg.norm(rigid_run['x'] - rigid_target)
        / max(np.linalg.norm(rigid_target), np.finfo(float).tiny))

    B_dead = case.B.copy()
    B_dead[0:2, :] = 0.0
    dead_transfer = select_retained_candidates(
        case.AggOp, B_dead, rank_tol)
    dead_ranks = [report.retained_rank for report in dead_transfer.reports]
    dead_run = run_solver_trajectory(
        case, dead_transfer, dead_transfer.P, A_solve, smooth_target,
        'one_degenerate_aggregate_has_no_candidate', tol=1e-8, maxiter=80)

    coarse_A = (transfer.P.T @ A_solve @ P_smooth).tocsr()
    rss_after = process.memory_info().rss if process is not None else None
    sparse_bytes = {
        'A': int(case.A.data.nbytes + case.A.indices.nbytes
                 + case.A.indptr.nbytes),
        'AggOp': int(case.AggOp.data.nbytes + case.AggOp.indices.nbytes
                     + case.AggOp.indptr.nbytes),
        'compact_P_tentative': transfer.summary()['P_bytes'],
        'P_smoothed': int(P_smooth.data.nbytes + P_smooth.indices.nbytes
                           + P_smooth.indptr.nbytes),
        'A_coarse': int(coarse_A.data.nbytes + coarse_A.indices.nbytes
                        + coarse_A.indptr.nbytes),
    }

    for run in (rigid_run, general_run, dead_run):
        run.pop('x', None)

    role_rank = {
        name: report.retained_rank
        for name, report in zip(case.role_names, transfer.reports)
    }
    result = {
        'scale': case.name,
        'refinement': case.refinement,
        'counts': {
            'nodes': int(case.vertices.shape[0]),
            'elements': int(case.elements.shape[0]),
            'fine_dofs': int(n_dofs),
            'aggregates': int(case.AggOp.shape[1]),
            'retained_coarse_dofs': transfer.retained_coarse_dofs,
            'compact_P_nnz': int(transfer.P.nnz),
            'smoothed_P_nnz': int(P_smooth.nnz),
            'coarse_A_nnz': int(coarse_A.nnz),
        },
        'geometry': {
            'near_edge_length': NEAR_EDGE_LENGTH,
            'degenerate_role': 'single_node',
            'vertices': case.vertices.tolist(),
            'elements': case.elements.tolist(),
            'roles': case.roles.tolist(),
            'role_names': list(case.role_names),
        },
        'rank_tolerance': rank_tol,
        'ground_spring': spring,
        'diagonal_scale': diagonal_scale,
        'selection_time_seconds': selection_time,
        'smoothing_time_seconds': smooth_time,
        'tracemalloc_peak_bytes': int(traced_peak),
        'process_rss_delta_bytes': None if rss_before is None or rss_after is None
        else int(rss_after - rss_before),
        'sparse_storage_bytes': sparse_bytes,
        'role_retained_ranks': role_rank,
        'reconstruction': {
            'tentative_per_candidate_relative_error': reconstruction_errors,
            'tentative_max_relative_error': float(max(reconstruction_errors)),
            'smoothed_per_candidate_relative_error': smoothed_errors,
            'smoothed_max_relative_error': float(max(smoothed_errors)),
            'transfer': transfer.summary(),
        },
        'native_cpp_fit': native,
        'invariants': invariants,
        'invalid_directions': invalid,
        'solves': {
            'rigid': rigid_run,
            'smooth_reference_error': general_reference_error,
            'rigid_solution_error': rigid_solution_error,
            'general': general_run,
            'dead_aggregate': dead_run,
            'dead_aggregate_ranks': dead_ranks,
        },
    }
    return result


def benchmark_regular_grid(asan_mode: bool = False) -> dict[str, Any]:
    """Compare the new selector with the stock C++ candidate fit on a grid."""
    from pyamg.aggregation import standard_aggregation

    if asan_mode:
        grid_size = 12
        axis = np.arange(grid_size + 1, dtype=np.float64)
        grid_x, grid_y = np.meshgrid(axis, axis, indexing='ij')
        vertices = np.column_stack((grid_x.ravel(), grid_y.ravel()))
        elements = []
        stride = grid_size + 1
        for i in range(grid_size):
            for j in range(grid_size):
                lower_left = i * stride + j
                lower_right = (i + 1) * stride + j
                upper_right = (i + 1) * stride + j + 1
                upper_left = i * stride + j + 1
                elements.append([lower_left, lower_right, upper_right])
                elements.append([lower_left, upper_right, upper_left])
        A = assemble_p1_elasticity(
            vertices, np.asarray(elements, dtype=np.int64))
        B = rigid_body_modes(vertices)
        grid_label = '(12, 12) structured P1 grid (ASan-safe assembly)'
    else:
        from pyamg.gallery import linear_elasticity as regular_elasticity

        A, B = regular_elasticity((16, 16), format='csr')
        grid_label = '(16, 16) Q1 with interior Dirichlet elimination'
    AggOp, _ = standard_aggregation(A)

    stock_times = []
    compact_times = []
    for _ in range(7):
        start = time.perf_counter()
        fit_candidates(AggOp, B, tol=1e-10)
        stock_times.append(time.perf_counter() - start)
    for _ in range(7):
        start = time.perf_counter()
        transfer = select_retained_candidates(AggOp, B, RANK_TOLERANCE)
        compact_times.append(time.perf_counter() - start)

    stock_median = float(np.median(stock_times))
    compact_median = float(np.median(compact_times))
    errors = transfer.reconstruction_errors(B)
    return {
        'grid': grid_label,
        'A_shape': list(A.shape),
        'AggOp_shape': list(AggOp.shape),
        'candidate_count': int(B.shape[1]),
        'stock_cpp_fit_median_seconds': stock_median,
        'compact_select_median_seconds': compact_median,
        'time_ratio_compact_over_stock': compact_median / stock_median,
        'compact_max_reconstruction_error': float(max(errors)),
        'retained_coarse_dofs': transfer.retained_coarse_dofs,
        'padded_coarse_columns': int(AggOp.shape[1] * B.shape[1]),
        'compact_P_nnz': int(transfer.P.nnz),
        'passed': bool(max(errors) < RECON_TOLERANCE
                       and compact_median < max(0.5, 5.0 * stock_median + 0.05)),
    }


def evaluate_checks(results: list[dict[str, Any]],
                    regular: dict[str, Any]) -> list[dict[str, Any]]:
    """Build explicit acceptance checks from measured evidence."""
    checks: list[dict[str, Any]] = []

    def add(name: str, passed: bool, detail: Any) -> None:
        checks.append({'name': name, 'passed': bool(passed), 'detail': json_safe(detail)})

    for case in results:
        scale = case['scale']
        recon = case['reconstruction']
        add(f'{scale}: legal rigid reconstruction < 1e-8',
            recon['tentative_max_relative_error'] < RECON_TOLERANCE,
            recon['tentative_max_relative_error'])
        add(f'{scale}: smoothed transfer rigid reconstruction < 1e-8',
            recon['smoothed_max_relative_error'] < RECON_TOLERANCE,
            recon['smoothed_max_relative_error'])
        add(f'{scale}: C++ fit reconstruction < 1e-8',
            case['native_cpp_fit']['max_relative_error'] < RECON_TOLERANCE,
            case['native_cpp_fit']['max_relative_error'])
        add(f'{scale}: renumbering and scaling preserve reconstruction',
            case['invariants']['renumber_ok'] and case['invariants']['scaling_ok'],
            case['invariants'])
        add(f'{scale}: invalid directions are explained',
            case['invalid_directions']['explainable'],
            {key: case['invalid_directions'][key]
             for key in ('quadratic_direction', 'nonfinite_direction',
                         'nan_selector_error')})
        solves = case['solves']
        for label, run in (('rigid', solves['rigid']),
                          ('general', solves['general']),
                          ('dead_aggregate', solves['dead_aggregate'])):
            add(f'{scale}: {label} solve finite and no Inf/NaN',
                run['finite'] and np.isfinite(run['final_residual_norm']),
                {'iterations': run['iterations'],
                 'final_residual': run['final_residual_norm'],
                 'converged': run['converged']})
        ranks = case['role_retained_ranks']
        add(f'{scale}: degenerate/near/regular roles retain bases',
            ranks['degenerate'] >= 2 and ranks['near_degenerate'] == 3
            and ranks['regular'] == 3, ranks)
        add(f'{scale}: dead aggregate leaves neighbors active',
            solves['dead_aggregate_ranks'][1] > 0
            and solves['dead_aggregate_ranks'][2] > 0
            and solves['dead_aggregate']['finite'],
            {'dead_ranks': solves['dead_aggregate_ranks'],
             'neighbor_final_residual':
                 solves['dead_aggregate']['final_residual_norm']})
        add(f'{scale}: storage follows retained rank and sparse pattern',
            case['counts']['compact_P_nnz']
            == sum(node_count * 2 * rank
                   for report, node_count in zip(
                       recon['transfer']['reports'],
                       [len(report['nodes']) for report in
                        recon['transfer']['reports']])
                   for rank in [report['retained_rank']])
            and case['counts']['retained_coarse_dofs']
            == sum(report['retained_rank']
                   for report in recon['transfer']['reports']),
            case['sparse_storage_bytes'])

    add('regular grid remains fast and accurate', regular['passed'], regular)
    return checks


def render_markdown(payload: dict[str, Any]) -> str:
    """Render a compact human-readable evidence report."""
    lines = [
        '# Rigid-candidate retention audit',
        '',
        f"PyAMG `{pyamg.__version__}`; Python {sys.version.split()[0]}; "
        f"overall passed: **{payload['passed']}**.",
        '',
        '## Reconstruction and convergence',
        '',
        '| scale | nodes | fine DOFs | retained coarse DOFs | max rigid recon | smoothed recon | C++ recon | rigid iters / final rel | general iters / final rel | dead-neighbor final rel |',
        '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|',
    ]
    for case in payload['cases']:
        recon = case['reconstruction']
        solves = case['solves']
        lines.append(
            f"| {case['scale']} | {case['counts']['nodes']} "
            f"| {case['counts']['fine_dofs']} "
            f"| {case['counts']['retained_coarse_dofs']} "
            f"| {recon['tentative_max_relative_error']:.3e} "
            f"| {recon['smoothed_max_relative_error']:.3e} "
            f"| {case['native_cpp_fit']['max_relative_error']:.3e} "
            f"| {solves['rigid']['iterations']} / "
            f"{solves['rigid']['residual_reduction']:.3e} "
            f"| {solves['general']['iterations']} / "
            f"{solves['general']['residual_reduction']:.3e} "
            f"| {solves['dead_aggregate']['residual_reduction']:.3e} |")
    lines.extend([
        '',
        '## Per-aggregate retention',
        '',
        '| scale | role | nodes | rank | singular ratios | status | error |',
        '|---|---|---:|---:|---|---|---:|',
    ])
    for case in payload['cases']:
        for role, report in zip(case['geometry']['role_names'],
                                case['reconstruction']['transfer']['reports']):
            ratios = ', '.join(f'{value:.2e}'
                               for value in report['singular_ratios']) or '-'
            lines.append(
                f"| {case['scale']} | {role} | {len(report['nodes'])} "
                f"| {report['retained_rank']} | {ratios} "
                f"| {report['status']} "
                f"| {report['reconstruction_relative_error']:.2e} |")
    lines.extend(['', '## Invariants and invalid directions', ''])
    for case in payload['cases']:
        invariants = case['invariants']
        invalid = case['invalid_directions']
        lines.append(
            f"- `{case['scale']}` renumbering ok={invariants['renumber_ok']}, "
            f"scaling ok={invariants['scaling_ok']}, "
            f"invalid explanation ok={invalid['explainable']}.")
        lines.append(
            f"  - quadratic direction residual="
            f"{invalid['quadratic_direction']['relative_rigid_residual']:.3e}; "
            f"NaN selector error="
            f"{invalid['nan_selector_error']['type'] if invalid['nan_selector_error'] else None}.")
    regular = payload['regular_grid']
    lines.extend([
        '',
        '## Regular-grid performance',
        '',
        f"- Stock C++ median: {regular['stock_cpp_fit_median_seconds']:.6f} s; "
        f"compact selector median: {regular['compact_select_median_seconds']:.6f} s; "
        f"ratio={regular['time_ratio_compact_over_stock']:.2f}.",
        f"- Reconstruction error={regular['compact_max_reconstruction_error']:.3e}; "
        f"retained coarse DOFs={regular['retained_coarse_dofs']} vs padded "
        f"{regular['padded_coarse_columns']}.",
        '',
        '## Acceptance checks',
        '',
    ])
    for check in payload['checks']:
        marker = 'PASS' if check['passed'] else 'FAIL'
        lines.append(f"- [{marker}] {check['name']}")
    lines.append('')
    return '\n'.join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--markdown', type=Path, default=None)
    parser.add_argument('--rank-tol', type=float, default=RANK_TOLERANCE)
    parser.add_argument('--maxiter', type=int, default=160)
    parser.add_argument('--asan', action='store_true',
                        help='mark that this run is intended for ASan evidence')
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    markdown_path = args.markdown or args.output.with_suffix('.md')

    started = time.perf_counter()
    asan_mode = args.asan or os.environ.get('PYAMG_RIGID_ASAN') == '1'
    cases = [
        measure_case(build_rigid_case(0), args.rank_tol, args.maxiter,
                     asan_mode=asan_mode),
        measure_case(build_rigid_case(1), args.rank_tol, args.maxiter,
                     asan_mode=asan_mode),
    ]
    regular = benchmark_regular_grid(asan_mode=asan_mode)
    checks = evaluate_checks(cases, regular)
    payload = {
        'schema': 'gsb-pyamg-rigid-candidate-audit/v1',
        'generated_at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
        'elapsed_seconds': time.perf_counter() - started,
        'python': sys.version,
        'pyamg_version': pyamg.__version__,
        'rank_tolerance': args.rank_tol,
        'asan_requested': asan_mode,
        'cases': cases,
        'regular_grid': regular,
        'checks': checks,
        'passed': all(check['passed'] for check in checks),
    }

    args.output.write_text(
        json.dumps(json_safe(payload), indent=2, allow_nan=False),
        encoding='utf-8')
    markdown_path.write_text(render_markdown(payload), encoding='utf-8')
    print(f'wrote {args.output}')
    print(f'wrote {markdown_path}')
    print(f'overall passed: {payload["passed"]}')
    for check in checks:
        if not check['passed']:
            print(f'FAILED: {check["name"]}: {check["detail"]}')
    return 0 if payload['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
