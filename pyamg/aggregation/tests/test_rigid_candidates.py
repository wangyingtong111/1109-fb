"""Tests for rank-aware rigid-candidate retention."""

import subprocess
import sys
from pathlib import Path
import json

import numpy as np
import pytest
from scipy.sparse import csr_array, eye_array
from numpy.testing import assert_allclose

from pyamg.aggregation import (
    classify_rigid_direction,
    fit_candidates,
    rigid_body_modes,
    select_retained_candidates,
)
from pyamg.aggregation.rigid_candidates import (
    RigidCandidateError,
    build_reduced_candidate_solver,
)


REPO_ROOT = Path(__file__).resolve().parents[3]
BENCH_SCRIPT = REPO_ROOT / 'bench' / 'rigid_candidate_audit.py'


def make_three_role_problem(near_length: float = 1e-7):
    """Create degenerate, near-degenerate, regular, and empty aggregate."""
    half = near_length / 2.0
    vertices = np.array([
        [0.0, 0.5],
        [1.0, 0.5 - half],
        [1.0, 0.5 + half],
        [2.0, 0.0],
        [3.0, 0.0],
        [3.0, 1.0],
        [2.0, 1.0],
    ], dtype=np.float64)
    roles = np.array([0, 1, 1, 2, 2, 2, 2], dtype=np.int64)
    AggOp = csr_array(
        (np.ones(vertices.shape[0]), roles,
         np.arange(vertices.shape[0] + 1)),
        shape=(vertices.shape[0], 4), dtype=np.float64)
    B = rigid_body_modes(vertices, dim=2)
    return vertices, AggOp, B


def test_three_roles_reconstruct_rigid_modes_below_threshold():
    vertices, AggOp, B = make_three_role_problem()
    transfer = select_retained_candidates(AggOp, B, rank_tol=1e-11)

    errors = transfer.reconstruction_errors(B)
    assert max(errors) < 1e-8
    assert_allclose(B, transfer.P @ transfer.B_coarse,
                    atol=1e-10, rtol=1e-10)
    assert [report.retained_rank for report in transfer.reports] == [
        2, 3, 3, 0]
    assert transfer.P.shape == (14, 8)

    expected_nnz = sum(
        len(report.nodes) * 2 * report.retained_rank
        for report in transfer.reports)
    assert transfer.P.nnz == expected_nnz
    assert_allclose((transfer.P.T @ transfer.P).toarray(),
                    eye_array(8).toarray(), atol=1e-9, rtol=1e-9)


def test_aggregate_renumbering_and_candidate_scaling_are_invariant():
    _, AggOp, B = make_three_role_problem()
    original = select_retained_candidates(AggOp, B)
    original_ranks = [report.retained_rank for report in original.reports]

    permutation = np.array([3, 0, 2, 1])
    renumbered = select_retained_candidates(
        AggOp[:, permutation].tocsr(), B)
    assert sorted(report.retained_rank for report in renumbered.reports) == \
        sorted(original_ranks)
    assert max(renumbered.reconstruction_errors(B)) < 1e-8

    for factor in (1e-12, 1.0, 1e12):
        scaled = select_retained_candidates(AggOp, B * factor)
        assert [report.retained_rank for report in scaled.reports] == \
            original_ranks
        assert max(scaled.reconstruction_errors(B * factor)) < 1e-8


def test_invalid_directions_are_explained_or_rejected():
    vertices, AggOp, B = make_three_role_problem()

    for column in range(B.shape[1]):
        result = classify_rigid_direction(B[:, column], vertices)
        assert result['status'] == 'rigid'
        assert result['relative_rigid_residual'] < 1e-9

    quadratic = np.zeros(B.shape[0])
    quadratic[0::2] = vertices[:, 0] ** 2
    invalid = classify_rigid_direction(quadratic, vertices)
    assert invalid['status'] == 'invalid_non_rigid'
    assert invalid['relative_rigid_residual'] > 0.1

    nan_result = classify_rigid_direction(np.full(B.shape[0], np.nan),
                                          vertices)
    assert nan_result['status'] == 'invalid_nonfinite'
    assert nan_result['norm'] is None

    bad_B = np.column_stack((B, np.full(B.shape[0], np.nan)))
    with pytest.raises(RigidCandidateError, match='NaN or infinite'):
        select_retained_candidates(AggOp, bad_B)


def test_dead_aggregate_does_not_disable_neighbors():
    _, AggOp, B = make_three_role_problem()
    B_with_dead_node = B.copy()
    B_with_dead_node[0:2, :] = 0.0

    dead_transfer = select_retained_candidates(
        AggOp, B_with_dead_node, rank_tol=1e-11)
    ranks = [report.retained_rank for report in dead_transfer.reports]
    assert ranks == [0, 3, 3, 0]
    assert dead_transfer.retained_coarse_dofs == 6

    A = eye_array(B.shape[0], format='csr')
    ml = build_reduced_candidate_solver(
        A, dead_transfer, coarse_solver='splu',
        presmoother=('gauss_seidel', {'sweep': 'forward'}),
        postsmoother=('gauss_seidel', {'sweep': 'backward'}))
    b = np.ones(B.shape[0])
    residuals = []
    x, info = ml.solve(b, tol=1e-10, maxiter=30, residuals=residuals,
                       return_info=True)
    assert info == 0
    assert np.isfinite(x).all()
    assert np.isfinite(residuals).all()
    assert residuals[-1] < 1e-8 * residuals[0]


def test_native_cpp_fit_reconstructs_same_roles():
    _, AggOp, B = make_three_role_problem()
    Q, R = fit_candidates(AggOp, B, tol=1e-10)
    reconstructed = np.asarray(Q @ R)
    errors = np.linalg.norm(B - reconstructed, axis=0) / \
        np.linalg.norm(B, axis=0)
    assert max(errors) < 1e-10


def test_benchmark_entry_runs_and_writes_acceptance_json():
    results_dir = REPO_ROOT / 'bench' / 'results'
    results_dir.mkdir(parents=True, exist_ok=True)
    output = results_dir / 'pytest-rigid-audit.json'
    markdown = results_dir / 'pytest-rigid-audit.md'
    try:
        completed = subprocess.run(
            [sys.executable, '-B', str(BENCH_SCRIPT),
             '--output', str(output), '--markdown', str(markdown),
             '--maxiter', '40'],
            cwd=REPO_ROOT, check=False, capture_output=True, text=True,
            timeout=180)
        assert completed.returncode == 0, completed.stderr
        assert output.is_file()
        assert markdown.is_file()
        payload = json.loads(output.read_text(encoding='utf-8'))
        assert payload['passed'] is True
        assert {case['scale'] for case in payload['cases']} == {
            'small', 'refined_one_level'}
    finally:
        output.unlink(missing_ok=True)
        markdown.unlink(missing_ok=True)
