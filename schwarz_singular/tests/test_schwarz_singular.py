"""Behavioural tests for the singular-patch overlapping Schwarz solver."""

import math
from pathlib import Path

import numpy as np
import pytest

from schwarz_singular import (
    SchwarzSmoother,
    BoundedFactorCache,
    NativeBridge,
    NativeUnavailable,
    solve_local,
)
from schwarz_singular.problem import build_problem
from schwarz_singular.permutation import permute_problem, shuffled_order
from schwarz_singular.wrappers import view_from_base, view_from_permuted


RELERR_GOAL = 1.0e-6


@pytest.fixture(scope="module")
def problem():
    return build_problem()


@pytest.fixture(scope="module")
def reference(problem):
    return problem.direct_solve()


def test_global_system_is_spd(problem):
    eigenvalues = np.linalg.eigvalsh(problem.A)
    assert eigenvalues[0] > 0.0


def test_cavity_patch_is_singular_but_normal_patches_are_spd(problem):
    cavity = problem.local_operator("P0")
    cavity_eigenvalues = np.linalg.eigvalsh(cavity)
    assert cavity_eigenvalues[0] < 1.0e-12

    result = solve_local(cavity, np.array([0.3, 0.1, 0.8]))
    assert result.singular and result.rank == result.size - 1
    # Minimum-norm gauge: no constant (null) component.
    assert abs(float(np.mean(result.correction))) < 1.0e-12

    for patch in problem.patches:
        if patch == "P0":
            continue
        matrix = problem.local_operator(patch)
        assert np.linalg.eigvalsh(matrix)[0] > 1.0e-8


def test_node_zero_only_covered_by_singular_patch(problem):
    covering = [
        patch for patch, nodes in problem.patches.items()
        if 0 in nodes.tolist()
    ]
    assert covering == ["P0"]


def test_near_coincident_patch_pair(problem):
    p1 = set(problem.patches["P1"].tolist())
    p2 = set(problem.patches["P2"].tolist())
    assert p1.symmetric_difference(p2) == {5}


def test_schwarz_converges_below_target(problem, reference):
    smoother = SchwarzSmoother(view_from_base(problem))
    u, report = smoother.run(max_iter=150, rtol=1.0e-11, reference=reference)
    assert report.converged
    assert report.final_relative_error < RELERR_GOAL
    assert "P0" in report.singular_patches


def test_boundary_value_and_flux_preserved(problem, reference):
    smoother = SchwarzSmoother(view_from_base(problem))
    u, _ = smoother.run(max_iter=150, rtol=1.0e-11, reference=reference)
    u_full = problem.expand_with_boundary(u)
    ref_full = problem.expand_with_boundary(reference)
    assert u_full[-1] == problem.dirichlet_value
    assert math.isclose(problem.boundary_flux(u_full),
                        problem.boundary_flux(ref_full), rel_tol=1.0e-9)


@pytest.mark.parametrize("seed", [11, 23, 47])
def test_patch_order_invariance(problem, reference, seed):
    view = view_from_base(problem)
    order = shuffled_order(view, seed)
    smoother = SchwarzSmoother(view)
    u, report = smoother.run(max_iter=150, rtol=1.0e-11,
                             reference=reference, order=order)
    assert report.final_relative_error < RELERR_GOAL


@pytest.mark.parametrize("seed", [5, 9, 17])
def test_row_permutation_invariance(problem, reference, seed):
    permuted = permute_problem(problem, seed)
    view = view_from_permuted(problem, permuted)
    order = shuffled_order(view, seed + 100)
    smoother = SchwarzSmoother(view)
    u_perm, report = smoother.run(max_iter=150, rtol=1.0e-11,
                                  reference=view.reference, order=order)
    u_back = u_perm[permuted.inverse]
    rel_err = np.linalg.norm(u_back - reference) / np.linalg.norm(reference)
    assert rel_err < RELERR_GOAL
    assert report.converged


def test_rejected_patch_does_not_write(problem, reference):
    view = view_from_base(problem)
    smoother = SchwarzSmoother(view)
    initial = np.linspace(0.1, 0.4, view.n_free)
    u = initial.copy()
    order = list(view.patches)

    committed, rejected = [], []
    pre_reject = post_reject = None
    for patch in order:
        nodes = view.patches[patch]
        result = smoother.solve_patch(patch, view.residual(u)[nodes])
        if patch == "P2":
            pre_reject = u.copy()
            staged = None
        else:
            staged, _ = smoother._stage(patch, result)
        if staged is None:
            rejected.append(patch)
            post_reject = u.copy()
            break
        u[nodes] += staged
        committed.append(patch)

    assert rejected == ["P2"]
    assert np.array_equal(pre_reject, post_reject)
    changed = set(np.flatnonzero(~np.isclose(u, initial)).tolist())
    expected = {int(n) for p in committed for n in view.patches[p]}
    assert changed == expected


def test_retry_with_new_initial_guess_recovers(problem, reference):
    for guess in (np.zeros(problem.n_free),
                  np.linspace(-0.2, 0.9, problem.n_free)):
        smoother = SchwarzSmoother(view_from_base(problem))
        _, report = smoother.run(initial_guess=guess, max_iter=150,
                                 rtol=1.0e-11, reference=reference)
        assert report.converged
        assert report.final_relative_error < RELERR_GOAL


def test_cache_peak_is_bounded(problem, reference):
    capacity = 3
    smoother = SchwarzSmoother(view_from_base(problem),
                               max_cache_size=capacity)
    smoother.run(max_iter=40, rtol=1.0e-10, reference=reference)
    stats = smoother.cache.stats()
    assert stats["peak_size"] <= capacity
    assert stats["evictions"] > 0
    assert len(smoother.cache) <= capacity


def test_cache_fingerprint_changes_under_permutation(problem):
    matrix = problem.A[:3, :3]
    permuted = matrix[np.ix_([2, 0, 1], [2, 0, 1])]
    assert BoundedFactorCache.fingerprint(matrix) != \
        BoundedFactorCache.fingerprint(permuted)


def test_native_bridge_matches_python(problem):
    try:
        bridge = NativeBridge()
    except NativeUnavailable:
        pytest.skip("native library not built")
    for patch, nodes in problem.patches.items():
        matrix = problem.local_operator(patch)
        rhs = problem.b[nodes]
        native_correction, _, _, native_rank = bridge.pinv_solve(
            matrix, rhs, 1.0e-8
        )
        python_result = solve_local(matrix, rhs, 1.0e-8)
        scale = max(1.0, np.max(np.abs(python_result.correction)))
        assert np.max(np.abs(native_correction
                             - python_result.correction)) < 1.0e-9 * scale
        assert native_rank == python_result.rank


def test_audit_journal_explains_null_component(problem):
    smoother = SchwarzSmoother(view_from_base(problem))
    smoother.run(max_iter=5, rtol=0.0, reference=problem.direct_solve())
    lines = smoother.audit_lines()
    p0_lines = [line for line in lines if "P0" in line]
    assert p0_lines and any("rank 2/3" in line for line in p0_lines)


def test_results_directory_contains_evidence():
    results = Path(__file__).resolve().parents[1] / "results"
    for name in ("residual_trajectory.csv", "native_asan.txt",
                 "invariance.json", "transaction.json", "cache_bound.json",
                 "normal_region_isolation.json"):
        assert (results / name).is_file()


def test_normal_region_isolation_evidence(problem, reference):
    smoother = SchwarzSmoother(view_from_base(problem))
    u, _ = smoother.run(max_iter=150, rtol=1.0e-11, reference=reference)
    cavity = set(int(node) for node in problem.cavity_nodes)
    normal_nodes = [node for node in range(problem.n_free)
                    if node not in cavity]
    residual_norm = np.linalg.norm(problem.residual(u)[normal_nodes])
    assert residual_norm < 1.0e-9
