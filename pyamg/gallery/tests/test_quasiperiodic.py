"""Test quasi-periodic unit-cell discretizations."""

import numpy as np
from numpy.testing import assert_allclose, assert_array_equal

from pyamg.gallery import poisson
from pyamg.gallery.quasiperiodic import (
    adjacent_field,
    cell_connection,
    connection_factors,
    normalize_phases,
    phase_factor,
    quasiperiodic_laplacian,
    seam_flux,
    seam_jump,
    seam_pairs,
    shift_operator,
    shift_origin,
)


def test_poisson_quasiperiodic_matches_probe_convention():
    n = 12
    angle = 2.3
    matrix = poisson((n,), periodic=True, phase=angle, dtype=complex)
    expected = poisson((n,), dtype=complex).tolil()
    expected[0, n - 1] = -np.exp(-1j * angle)
    expected[n - 1, 0] = -np.exp(1j * angle)
    assert_allclose(matrix.toarray(), expected.toarray())


def test_poisson_historical_dirichlet_is_unchanged():
    grid = (4, 3)
    assert_array_equal(poisson(grid).toarray(),
                       poisson(grid, periodic=False).toarray())
    assert poisson(grid, periodic=True).dtype == np.dtype(float)


def test_branch_cut_and_reverse_direction_are_consistent():
    angle = 0.7
    shifted = angle + 14 * np.pi
    assert_allclose(phase_factor(shifted), phase_factor(angle), rtol=1e-14)
    assert_allclose(phase_factor(-angle) * phase_factor(angle), 1.0)
    assert_allclose(normalize_phases(shifted, 1)[0],
                    normalize_phases(angle, 1)[0])
    forward = connection_factors(angle, 1)[0]
    reverse = connection_factors(angle, 1, direction=-1)[0]
    assert_allclose(forward * reverse, 1.0)


def test_two_dimensional_seams_follow_each_axis_factor():
    grid = (4, 3)
    phases = (0.2, -0.3)
    matrix = quasiperiodic_laplacian(grid, phase=phases)
    gamma_x, gamma_y = (np.exp(1j * value) for value in phases)
    high_x, low_x = seam_pairs(grid, axis=0)
    high_y, low_y = seam_pairs(grid, axis=1)
    reference = poisson(grid, dtype=complex, periodic=True).tolil()
    reference[high_x, low_x] = -gamma_x
    reference[low_x, high_x] = -1 / gamma_x
    reference[high_y, low_y] = -gamma_y
    reference[low_y, high_y] = -1 / gamma_y
    assert_allclose(matrix.toarray(), reference.toarray())


def test_seam_jump_and_flux_match_the_connection_relation():
    grid = (9,)
    angle = 1.1
    field = np.linspace(0.2, 1.0, grid[0]) + 0.3j
    jump = seam_jump(field, grid, phase=angle)[0]
    flux = seam_flux(field, grid, phase=angle)
    assert_allclose(jump, field[-1] - np.exp(1j * angle) * field[0])
    assert_allclose(flux[0], jump)
    assert_allclose(flux.total(), jump[0])


def test_shift_origin_preserves_the_global_physical_field():
    grid = (7,)
    angle = 0.4
    gamma = np.exp(1j * angle)
    field = np.arange(grid[0]) + 0.5j
    shift = 3
    shifted = shift_origin(field, grid, phase=angle, shift=shift)
    for new_cell in (-2, 0, 2):
        for index in range(grid[0]):
            old_index = (index + shift) % grid[0]
            old_cell = new_cell + (index + shift) // grid[0]
            expected = gamma ** old_cell * field[old_index]
            actual = gamma ** new_cell * shifted[index]
            assert_allclose(actual, expected)


def test_shift_by_one_period_returns_the_adjacent_cell():
    grid = (6,)
    angle = -0.8
    gamma = np.exp(1j * angle)
    field = np.arange(grid[0]) + 1j
    shifted = shift_origin(field, grid, phase=angle, shift=grid[0])
    assert_allclose(shifted, gamma * field)


def test_adjacent_cell_connection_is_reversible():
    angle = -0.6
    field = np.array([1.0 + 2.0j, 3.0 - 1.0j])
    forward = adjacent_field(field, phase=angle, cells=1)
    reverse = adjacent_field(field, phase=angle, cells=-1)
    assert_allclose(cell_connection(angle, cells=1) * cell_connection(angle, cells=-1),
                    1.0)
    assert_allclose(reverse, field / np.exp(1j * angle))


def test_shifted_operator_reproduces_the_same_physical_field():
    grid = (8,)
    angle = 0.35
    shift = 3
    matrix = quasiperiodic_laplacian(grid, phase=angle)
    shifted_matrix = shift_operator(matrix, grid, phase=angle, shift=shift)
    source = matrix @ (np.arange(grid[0]) + 1j)
    shifted_source = shift_origin(source, grid, phase=angle, shift=shift)
    shifted_field = shift_origin(np.arange(grid[0]) + 1j, grid, phase=angle,
                                 shift=shift)
    assert_allclose(shifted_matrix @ shifted_field, shifted_source, atol=1e-13)
    assert_allclose(
        poisson(grid, dtype=complex, periodic=True, phase=angle,
                origin=shift).toarray(),
        shifted_matrix.toarray(),
    )

