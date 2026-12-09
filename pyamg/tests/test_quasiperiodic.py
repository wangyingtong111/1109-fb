"""Test quasi-periodic unit-cell solves."""

import numpy as np
from numpy.testing import assert_allclose
import pytest

from pyamg.gallery import poisson
from pyamg.quasiperiodic import (
    QuasiPeriodicConvergenceError,
    QuasiPeriodicReferenceError,
    QuasiPeriodicResult,
    QuasiPeriodicSourceError,
    QuasiPeriodicSolver,
    QuasiPeriodicStatus,
    quasiperiodic_solver,
    solve_quasiperiodic,
)


def _probe_problem(n=56, angle=2.9, mass=1e-5):
    grid = (n,)
    matrix = poisson(grid, dtype=np.complex128, periodic=True,
                     phase=angle, mass=mass)
    index = np.arange(n)
    exact = (
        np.exp(1j * angle * index / n)
        * (1.0 + 0.115 * np.cos(2 * np.pi * index / n))
    )
    return grid, matrix, exact, matrix @ exact


def test_probe_problem_reaches_double_precision_at_the_seam():
    grid, _, exact, source = _probe_problem()
    result = solve_quasiperiodic(
        grid, source, phase=2.9, mass=1e-5, dtype=np.complex128,
        tol=1e-12, maxiter=100,
    )
    assert result.status == QuasiPeriodicStatus.CONVERGED
    assert result.relative_residual < 1e-10
    assert np.linalg.norm(result.x - exact) / np.linalg.norm(exact) < 1e-10
    expected_jump = exact[-1] - exact[0] * np.exp(1j * 2.9)
    assert abs(result.seam_jump[0][0] - expected_jump) < 1e-11
    assert abs(result.seam_flux[0][0] - expected_jump) < 1e-11


def test_near_zero_phase_keeps_seam_values_accurate():
    n = 32
    angle = 1e-12
    mass = 1e-5
    grid = (n,)
    index = np.arange(n)
    exact = (
        np.exp(1j * angle * index / n)
        * (1.0 + 0.1 * np.cos(2 * np.pi * index / n))
    )
    matrix = poisson(grid, dtype=np.complex128, periodic=True,
                     phase=angle, mass=mass)
    result = solve_quasiperiodic(
        grid, matrix @ exact, phase=angle, mass=mass, dtype=np.complex128,
        tol=1e-12, maxiter=100,
    )
    assert result.status == QuasiPeriodicStatus.CONVERGED
    assert result.relative_residual < 1e-10
    expected_jump = exact[-1] - exact[0] * np.exp(1j * angle)
    assert abs(result.seam_jump[0][0] - expected_jump) < 1e-12


def test_real_operator_with_complex_source_and_tiny_mass():
    n = 24
    mass = 1e-9
    grid = (n,)
    matrix = poisson(grid, periodic=True, mass=mass)
    exact = np.exp(0.4j * np.arange(n)) + 0.1j
    result = solve_quasiperiodic(
        matrix, matrix @ exact, periodic=True, mass=mass, grid_shape=grid,
        tol=1e-10, maxiter=100,
    )
    assert result.status == QuasiPeriodicStatus.CONVERGED
    assert result.relative_residual < 1e-11


def test_singular_periodic_problem_reports_missing_reference():
    n = 32
    matrix = poisson((n,), periodic=True)
    source = matrix @ np.sin(0.3 * np.arange(n))
    result = solve_quasiperiodic((n,), source, periodic=True)
    assert result.status == QuasiPeriodicStatus.NO_REFERENCE
    assert result.relative_residual == 1.0


def test_singular_periodic_problem_with_reference_converges():
    n = 32
    matrix = poisson((n,), periodic=True)
    source = matrix @ np.sin(0.3 * np.arange(n))
    result = solve_quasiperiodic((n,), source, periodic=True,
                                 reference='mean')
    assert result.status == QuasiPeriodicStatus.CONVERGED
    assert result.relative_residual < 1e-12
    assert abs(np.mean(result.x)) < 1e-14


def test_reference_value_is_honored():
    n = 20
    matrix = poisson((n,), periodic=True)
    source = matrix @ np.sin(0.3 * np.arange(n))
    result = solve_quasiperiodic((n,), source, periodic=True,
                                 reference=0, reference_value=2.5)
    assert result.status == QuasiPeriodicStatus.CONVERGED
    assert abs(result.x[0] - 2.5) < 1e-13


def test_incompatible_source_is_distinguished():
    n = 16
    result = solve_quasiperiodic((n,), np.ones(n), periodic=True,
                                 reference='mean')
    assert result.status == QuasiPeriodicStatus.INVALID_SOURCE


def test_not_converged_status_is_reported():
    n = 24
    angle = 0.5
    mass = 1e-6
    grid = (n,)
    matrix = poisson(grid, periodic=True, phase=angle, mass=mass)
    source = matrix @ np.exp(0.2j * np.arange(n))
    result = solve_quasiperiodic(
        grid, source, phase=angle, mass=mass, tol=1e-14, maxiter=1,
    )
    assert result.status == QuasiPeriodicStatus.NOT_CONVERGED


def test_failure_reasons_have_distinct_exceptions():
    n = 16
    singular = quasiperiodic_solver(
        poisson((n,), periodic=True), grid=(n,), periodic=True,
    )
    with pytest.raises(QuasiPeriodicReferenceError):
        singular.solve(np.sin(0.2 * np.arange(n)), raise_on_failure=True)

    source = np.ones(n, dtype=complex)
    source[0] = np.nan
    nonsingular = quasiperiodic_solver(
        poisson((n,), periodic=True, phase=0.5, mass=1e-6),
        grid=(n,), phase=0.5, mass=1e-6,
    )
    with pytest.raises(QuasiPeriodicSourceError):
        nonsingular.solve(source, raise_on_failure=True)

    with pytest.raises(QuasiPeriodicConvergenceError):
        nonsingular.solve(
            nonsingular.A @ np.arange(n, dtype=float),
            tol=1e-14, maxiter=1, fallback=False, raise_on_failure=True,
        )


def test_forward_and_reverse_cells_round_trip():
    grid, _, _, source = _probe_problem(n=20, angle=0.8, mass=1e-5)
    result = solve_quasiperiodic(
        grid, source, phase=0.8, mass=1e-5, dtype=np.complex128,
        tol=1e-12,
    )
    forward = result.neighbor(direction=1)
    reverse = result.neighbor(direction=-1)
    assert_allclose(result.connection[0] * reverse, result.x)
    assert_allclose(forward, result.connection[0] * result.x)
    cells = result.global_field(cells=(-1, 0, 1))
    assert_allclose(cells[0], result.neighbor(direction=-1))
    assert_allclose(cells[1], result.x)
    assert_allclose(cells[2], result.neighbor(direction=1))


def test_solver_result_can_be_unpacked_and_keeps_grid_metadata():
    grid, _, _, source = _probe_problem(n=20, angle=0.8, mass=1e-5)
    result = solve_quasiperiodic(
        grid, source, phase=0.8, mass=1e-5, dtype=np.complex128,
        tol=1e-12,
    )
    assert isinstance(result, QuasiPeriodicResult)
    field, residual_norm, flux = result
    assert field.shape == (20,)
    assert residual_norm >= 0
    assert len(flux) == 1
    assert result.grid == (20,)


def test_solver_object_reuses_one_hierarchy():
    grid, matrix, _, source = _probe_problem(n=24, angle=0.9, mass=1e-5)
    solver = quasiperiodic_solver(
        matrix, grid=grid, phase=0.9, mass=1e-5, max_coarse=6,
    )
    assert isinstance(solver, QuasiPeriodicSolver)
    first = solver.solve(source, tol=1e-12, maxiter=50)
    second = solver.solve(source, tol=1e-12, maxiter=50)
    assert first.status == QuasiPeriodicStatus.CONVERGED
    assert second.status == QuasiPeriodicStatus.CONVERGED
    assert first.hierarchy_bytes == second.hierarchy_bytes
