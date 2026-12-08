"""Degenerate-input handling and geometric invariants."""

from __future__ import annotations

import numpy as np
import pytest

from distance.geometry import (
    DegenerateGeometryError,
    LShapedGeometry,
    RectangleGeometry,
    make_geometry,
)


@pytest.mark.parametrize("nx,ny", [(0, 10), (1, 10), (-4, 10), (10.0, 10)])
def test_degenerate_cell_counts_fail_loudly(nx, ny):
    with pytest.raises(DegenerateGeometryError):
        RectangleGeometry(nx, ny)


@pytest.mark.parametrize("width,height", [(0.0, 1.0), (-1.0, 1.0), (float("nan"), 1.0)])
def test_degenerate_box_dimensions_fail_loudly(width, height):
    with pytest.raises(DegenerateGeometryError):
        RectangleGeometry(8, 8, width=width, height=height)


def test_lshape_requires_even_grid_to_pin_reentrant_corner():
    with pytest.raises(DegenerateGeometryError):
        LShapedGeometry(21, 20)


def test_unknown_shape_is_a_clear_failure():
    with pytest.raises(DegenerateGeometryError):
        make_geometry("hexagon", 10)


def test_valid_geometry_still_builds_after_failed_attempts():
    with pytest.raises(DegenerateGeometryError):
        RectangleGeometry(1, 1)
    geometry = make_geometry("l-shape", 16)
    # 16x16 bounding box minus the 8x8 removed upper-right quadrant.
    assert int(geometry.cell_mask().sum()) == 16 * 16 - 8 * 8


def test_lshape_exact_distance_is_undefined_outside_domain():
    geometry = LShapedGeometry(20, 20)
    outside = np.array([[0.8, 0.8]])
    assert np.isnan(geometry.exact_distance(outside))[0]
    inside = np.array([[0.25, 0.25], [0.75, 0.25], [0.25, 0.75]])
    assert np.all(np.isfinite(geometry.exact_distance(inside)))


def test_lshape_exact_distance_matches_brute_force_segments():
    geometry = LShapedGeometry(20, 20)
    rng = np.random.default_rng(7)
    points = rng.uniform(0.0, 1.0, size=(200, 2))
    points = points[(points[:, 0] <= 0.5) | (points[:, 1] <= 0.5)]

    def segment_distance(px, py, seg):
        ax, ay, bx, by = seg
        dx, dy = bx - ax, by - ay
        t = np.clip(((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy), 0.0, 1.0)
        return np.hypot(px - (ax + t * dx), py - (ay + t * dy))

    expected = np.array(
        [min(segment_distance(x, y, s) for s in geometry.boundary_segments()) for x, y in points]
    )
    np.testing.assert_allclose(geometry.exact_distance(points), expected, atol=1.0e-12)

    # Known hand-computed values on the interior bisector.
    np.testing.assert_allclose(
        geometry.exact_distance(np.array([[0.3, 0.3], [0.4, 0.4]])),
        [np.hypot(0.2, 0.2), np.hypot(0.1, 0.1)],
        atol=1.0e-12,
    )


def test_boundary_vertex_mask_covers_all_physical_boundaries():
    rectangle = RectangleGeometry(6, 4)
    mask = rectangle.boundary_vertex_mask()
    assert mask[0, :].all() and mask[-1, :].all()
    assert mask[:, 0].all() and mask[:, -1].all()
    assert not mask[2, 3]

    lshape = LShapedGeometry(10, 10)
    lmask = lshape.boundary_vertex_mask()
    # The re-entrant corner and both notch rows/columns are boundary vertices.
    assert lmask[5, 5]
    assert lmask[5, 7] and lmask[7, 5]
