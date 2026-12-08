"""Numerical quality gates for the fast-sweeping distance field."""

from __future__ import annotations

import math

import numpy as np
import pytest

from distance.geometry import LShapedGeometry, RectangleGeometry
from distance.quality import (
    compare_with_reference,
    discrete_eikonal_residual,
    ridge_slope_change,
)
from distance.solver import SolverBudgetError, fast_sweeping_distance


@pytest.mark.parametrize("resolution", [20, 40])
def test_rectangle_matches_analytic_distance(resolution):
    geometry = RectangleGeometry(resolution, resolution)
    result = fast_sweeping_distance(geometry)
    points = np.column_stack(
        [np.broadcast_to(geometry.x[:, None], result.values.shape).ravel(),
         np.broadcast_to(geometry.y[None, :], result.values.shape).ravel()]
    )
    exact = geometry.exact_distance(points).reshape(result.values.shape)
    active = np.isfinite(result.values)
    # First-order Godunov sweeping is exact on axis-aligned fronts and only
    # diffuses along diagonal characteristics; the band is O(cell size).
    assert np.max(np.abs(result.values[active] - exact[active])) <= 0.34 * geometry.dx
    # Boundary-adjacent rows/columns are exact up to rounding.
    np.testing.assert_allclose(result.values[0, :], exact[0, :], atol=1.0e-12)
    np.testing.assert_allclose(result.values[:, 0], exact[:, 0], atol=1.0e-12)


@pytest.mark.parametrize("resolution", [20, 40])
def test_lshape_fronts_meet_on_reference_field(resolution):
    geometry = LShapedGeometry(resolution, resolution)
    result = fast_sweeping_distance(geometry)
    stats = compare_with_reference(geometry, result.values, refinement=4)
    # The two notch fronts must agree with the fine reference within a band
    # that scales with the coarse cell size (first-order Godunov scheme).
    assert stats["worst_abs"] < 0.6 * geometry.dx
    # The coarse field may under-shoot the reference, but the stored distance
    # itself stays non-negative; the signed band is bounded by the cell size.
    assert stats["signed_min"] >= -geometry.dx


def test_fine_grid_worst_error_smaller_than_coarse():
    coarse = LShapedGeometry(20, 20)
    fine = LShapedGeometry(40, 40)
    coarse_err = compare_with_reference(coarse, fast_sweeping_distance(coarse).values)["worst_abs"]
    fine_err = compare_with_reference(fine, fast_sweeping_distance(fine).values)["worst_abs"]
    assert fine_err < coarse_err

    coarse_rect = RectangleGeometry(20, 20)
    fine_rect = RectangleGeometry(40, 40)
    coarse_rect_err = compare_with_reference(
        coarse_rect, fast_sweeping_distance(coarse_rect).values
    )["worst_abs"]
    fine_rect_err = compare_with_reference(
        fine_rect, fast_sweeping_distance(fine_rect).values
    )["worst_abs"]
    assert fine_rect_err < coarse_rect_err


@pytest.mark.parametrize("geometry_cls", [RectangleGeometry, LShapedGeometry])
def test_analytic_worst_error_decreases_with_resolution(geometry_cls):
    def analytic_worst(geometry):
        values = fast_sweeping_distance(geometry).values
        xx, yy = np.meshgrid(geometry.x, geometry.y)
        exact = geometry.exact_distance(
            np.column_stack([xx.ravel(), yy.ravel()])
        ).reshape(values.shape)
        valid = np.isfinite(values) & np.isfinite(exact)
        return float(np.max(np.abs(values[valid] - exact[valid])))

    coarse = analytic_worst(geometry_cls(20, 20))
    fine = analytic_worst(geometry_cls(40, 40))
    assert fine < coarse


@pytest.mark.parametrize("geometry", [RectangleGeometry(24, 24), LShapedGeometry(24, 24)])
def test_boundary_values_and_nonnegativity(geometry):
    result = fast_sweeping_distance(geometry)
    active = np.isfinite(result.values)
    boundary = geometry.boundary_vertex_mask() & active
    interior = active & ~boundary
    np.testing.assert_array_equal(result.values[boundary], 0.0)
    assert np.min(result.values[interior]) >= 0.0


@pytest.mark.parametrize("geometry", [RectangleGeometry(30, 30), LShapedGeometry(30, 30)])
def test_discrete_eikonal_residual_is_bounded(geometry):
    result = fast_sweeping_distance(geometry)
    residual = discrete_eikonal_residual(result.values, geometry.dx, geometry.dy)
    assert residual < 0.55


def test_reentrant_corner_ridge_kink_at_expected_arc():
    geometry = LShapedGeometry(40, 40)
    values = fast_sweeping_distance(geometry).values
    ridge = ridge_slope_change(geometry, values)
    assert ridge.kink_detected
    assert abs(ridge.kink_arc - ridge.expected_arc) <= ridge.tolerance
    # Positive unit-distance slope while approaching the corner (the
    # first-order scheme diffuses the diagonal branch slightly), then a sharp
    # negative slope into the zero-distance corner.
    assert ridge.incoming_slope > 0.6
    assert ridge.corner_slope < -0.5


def test_budget_exhaustion_is_reported_not_silently_accepted():
    geometry = LShapedGeometry(30, 30)
    with pytest.raises(SolverBudgetError, match="budget"):
        # Convergence needs two sweep groups; one group is provably insufficient.
        fast_sweeping_distance(geometry, max_iterations=1, tol=1.0e-13)


def test_invalid_budget_is_rejected():
    geometry = RectangleGeometry(10, 10)
    with pytest.raises(SolverBudgetError):
        fast_sweeping_distance(geometry, max_iterations=0)


def test_translation_preserves_relative_distance_and_ridge():
    base = LShapedGeometry(40, 40)
    shifted = base.translated(3.25, -1.75)
    base_values = fast_sweeping_distance(base).values
    shifted_values = fast_sweeping_distance(shifted).values
    np.testing.assert_allclose(base_values, shifted_values, equal_nan=True, atol=1.0e-12)

    ridge_base = ridge_slope_change(base, base_values)
    ridge_shifted = ridge_slope_change(shifted, shifted_values)
    assert ridge_base.kink_detected and ridge_shifted.kink_detected
    assert ridge_base.incoming_slope == pytest.approx(ridge_shifted.incoming_slope, abs=1.0e-12)
    assert ridge_base.corner_slope == pytest.approx(ridge_shifted.corner_slope, abs=1.0e-12)
    assert abs(ridge_shifted.kink_arc - ridge_shifted.expected_arc) <= ridge_shifted.tolerance
    assert ridge_base.kink_arc == pytest.approx(ridge_shifted.kink_arc, abs=1.0e-12)
