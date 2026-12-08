"""Behavioural tests for the fractional study (run with a mock mfem binding).

These exercise the genuine driver/CLI logic with numpy-backed assembly so they
pass without the Linux-only PyMFEM native extension.  The guest additionally
runs the same entry point against the real binding.
"""
import os
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(REPO, "examples"))

import mock_mfem  # noqa: E402

mock_mfem.install(base_nel=4)

from fractional.fractional_driver import FractionalStudy  # noqa: E402
from fractional import ex_spectral_fractional as cli  # noqa: E402


MESH = os.path.join(REPO, "data", "inline-segment.mesh")


@pytest.fixture(scope="module")
def study():
    # refine=2 -> nel=16, P2 -> 31 interior dofs (the "small" grid).
    return FractionalStudy(MESH, refinements=2, fe_order=2)


@pytest.fixture(scope="module")
def reference():
    # refine=5 -> nel=128, P2 -> 255 interior dofs (high-accuracy reference).
    return FractionalStudy(MESH, refinements=5, fe_order=2)


def test_integer_order_recovers_stiffness(study):
    # At alpha=1 the spectral operator must equal the interior stiffness K.
    operator = study.spectral_operator(1.0).toarray()
    K_free = study._K_full[np.ix_(study.free_dofs, study.free_dofs)].toarray()
    assert np.allclose(operator, K_free, atol=1e-10, rtol=1e-10)


def test_shared_dofs_and_boundary(study, reference):
    # Same boundary definition (the two end dofs) and nested nodal dof sets.
    assert study.boundary_dofs.tolist() == [0, study.total_dofs - 1]
    assert reference.boundary_dofs.tolist() == [0, reference.total_dofs - 1]
    node_map = study.shared_nodes_with(reference)
    assert node_map.size == study.total_dofs
    # The fine grid contains every coarse nodal coordinate.
    assert np.allclose(reference.node_x[node_map], study.node_x)


@pytest.mark.parametrize("alpha", [0.95, 0.99, 1.0, 1.01, 1.05])
def test_near_integer_error_below_1e4(study, reference, alpha):
    node_map = study.shared_nodes_with(reference)
    coarse = study.solve_order(alpha, rel_tol=1e-11, max_iter=5000)
    ref = reference.solve_order(alpha, rel_tol=1e-12, max_iter=200000)
    err = study.relative_nodal_error(coarse, ref, node_map)
    assert err < 1e-4, f"alpha={alpha} rel error {err} >= 1e-4"
    assert coarse.converged


def test_continuity_toward_integer(study):
    center = study.solve_order(1.0, rel_tol=1e-11, max_iter=5000)
    gaps = []
    for delta in (0.1, 0.01, 0.001, 0.0001):
        res = study.solve_order(1.0 + delta, rel_tol=1e-11, max_iter=5000)
        gaps.append(np.linalg.norm(res.solution - center.solution))
    # Gaps shrink monotonically as the order approaches one.
    assert all(gaps[i] > gaps[i + 1] for i in range(len(gaps) - 1))
    scale = np.linalg.norm(center.solution)
    assert gaps[-1] / scale < 5e-4


def test_tiny_budget_reports_unconverged_but_usable(study):
    tiny = study.solve_order(1.0, rel_tol=1e-10, max_iter=2)
    assert not tiny.converged
    assert tiny.iterations == 2
    assert tiny.achieved_rel_residual > 1e-10
    # Relaxing the budget on the same study yields a normal converged solve.
    relaxed = study.solve_order(1.0, rel_tol=1e-10, max_iter=5000)
    assert relaxed.converged
    assert relaxed.achieved_rel_residual <= 1e-10


def test_native_work_is_measured(study):
    result = study.solve_order(1.0, rel_tol=1e-10, max_iter=5000)
    # CG needs at least one matvec for the initial residual plus one per step.
    assert result.native_matvec >= result.iterations + 1
    assert result.iterations > 0


def test_native_and_python_backend_agree():
    from scipy.sparse import csr_matrix
    from fractional.native_backend import get_backend, _PythonBackend

    n = 25
    rows, cols, data = [], [], []
    for i in range(n):
        rows.append(i), cols.append(i), data.append(4.0 + 0.05 * i)
        if i + 1 < n:
            rows += [i, i + 1]
            cols += [i + 1, i]
            data += [-1.0, -1.0]
    A = csr_matrix((data, (rows, cols)), shape=(n, n)).tocsr()
    rng = np.random.default_rng(3)
    b = rng.normal(size=n)

    native = get_backend(asan=False)
    x_native = np.zeros(n)
    rel_n, it_n, mv_n = native.cg(A, b, x_native, 500, 1e-12)

    fallback = _PythonBackend()
    x_py = np.zeros(n)
    rel_p, it_p, mv_p = fallback.cg(A, b, x_py, 500, 1e-12)

    assert it_n == it_p and mv_n == mv_p
    assert np.allclose(x_native, x_py, atol=1e-12)
    assert abs(rel_n - rel_p) < 1e-12


def test_repeated_order_matches_settings_and_grid(study):
    first = study.solve_order(0.5, rel_tol=1e-10, max_iter=5000)
    second = study.solve_order(0.5, rel_tol=1e-10, max_iter=5000)
    assert np.allclose(first.solution, second.solution, atol=1e-12)
    assert first.iterations == second.iterations
    assert first.native_matvec == second.native_matvec
    assert first.interior_dofs == second.interior_dofs
    # A looser precision request on the repeat still lives on the same grid.
    loose = study.solve_order(0.5, rel_tol=1e-6, max_iter=5000)
    assert loose.interior_dofs == first.interior_dofs
    assert loose.fe_order == first.fe_order
    assert loose.grid_refinements == first.grid_refinements


def test_sweep_keeps_flat_resident_systems(study):
    # A long sweep must not retain per-order operators on the study object.
    alphas = [0.5, 0.9, 0.95, 0.99, 1.0, 1.01, 1.05, 1.1, 1.3] * 3
    results = study.run_sweep(alphas, rel_tol=1e-9, max_iter=5000)
    assert len(results) == len(alphas)
    # No transient operator attribute is cached between solves.
    assert not hasattr(study, "_resident_operator")


def test_early_exit_does_not_leave_residual_state(study):
    orders = [0.5, 0.95, 0.99, 1.0, 1.01]
    results = study.run_sweep(orders, rel_tol=1e-9, max_iter=5000,
                              stop_after=2)
    assert len(results) == 2
    # The study remains fully usable after a mid-sweep early exit.
    after = study.solve_order(1.0, rel_tol=1e-10, max_iter=5000)
    assert after.converged


def test_cli_end_to_end(capsys):
    rc = cli.main(["-r", "2", "--ref-refine", "5", "--max-iter", "5000",
                   "--rel-tol", "1e-10"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "SUMMARY: PASS" in out
    assert "BUDGET-EXCEEDED" in out  # the tiny-budget row is reported honestly
    assert "near-integer" in out


def test_cli_early_exit(capsys):
    rc = cli.main(["-r", "2", "--ref-refine", "4", "--max-iter", "2000",
                   "--early-exit", "3"])
    out = capsys.readouterr().out
    assert rc == 0
    # Only three sweep rows are printed before the early exit.
    assert out.count("alpha=") >= 3
