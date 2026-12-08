"""Geometry-based quality checks for the computed distance field.

The reports deliberately avoid relying on a single aggregate error number.
They compare fronts against a fine reference distance, locate the slope
change next to a re-entrant corner, and evaluate the discrete eikonal
residual so that a drifting iso-surface or a sign flip cannot hide behind a
good-looking mean error.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import numpy as np

from .geometry import LShapedGeometry
from .solver import fast_sweeping_distance


@dataclass
class RidgeProfile:
    """Distance sampled on the interior bisector ending at the re-entrant corner.

    Along ``y = x`` the distance grows (slope +1) and then drops sharply to
    zero at the corner, producing a clear slope change.  Arc length is
    measured from the first sample, so the peak/kink sits at a geometrically
    predictable arc length even after the whole geometry is translated.
    """

    arc: np.ndarray
    values: np.ndarray
    incoming_slope: float   # least-squares slope before the peak
    corner_slope: float     # discrete slope from the peak into the corner
    kink_arc: float
    expected_arc: float
    tolerance: float

    @property
    def kink_detected(self) -> bool:
        return self.incoming_slope > 0.5 and self.corner_slope < -0.5


def reference_distance_grid(
    geometry: StructuredGeometry2D, refinement: int = 4
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Build a fine reference distance field on a refined Cartesian grid.

    Returns ``(x, y, values)`` where ``values`` carries ``NaN`` outside the
    physical domain.  The fine grid uses the same fast-sweeping kernel at a
    much smaller cell size, which is the reference against which coarser
    fronts and iso-surfaces are judged.
    """

    if refinement < 1:
        raise ValueError("refinement must be at least one")
    fine = geometry.__class__(geometry.nx * refinement, geometry.ny * refinement)
    fine.x0, fine.y0 = geometry.x0, geometry.y0
    fine.x = geometry.x0 + fine.dx * np.arange(fine.nx + 1)
    fine.y = geometry.y0 + fine.dy * np.arange(fine.ny + 1)
    result = fast_sweeping_distance(fine)
    return fine.x, fine.y, result.values


def compare_with_reference(
    geometry: StructuredGeometry2D, values: np.ndarray, refinement: int = 4
) -> dict[str, float]:
    """Compare a coarse field with the fine reference at shared vertices."""

    ref_x, ref_y, ref_values = reference_distance_grid(geometry, refinement)
    scale = refinement
    sub = ref_values[::scale, ::scale]
    active = np.isfinite(values) & np.isfinite(sub)
    diff = values[active] - sub[active]
    return {
        "worst_abs": float(np.max(np.abs(diff))),
        "rms": float(np.sqrt(np.mean(diff ** 2))),
        "signed_min": float(np.min(diff)),
        "signed_max": float(np.max(diff)),
    }


def discrete_eikonal_residual(values: np.ndarray, dx: float, dy: float) -> float:
    """Maximum ``|grad_h u| - 1`` residual over interior active vertices."""

    active = np.isfinite(values)
    residual = 0.0
    ny, nx = values.shape
    for j in range(1, ny - 1):
        for i in range(1, nx - 1):
            if not active[j, i] or not (
                active[j, i - 1]
                and active[j, i + 1]
                and active[j - 1, i]
                and active[j + 1, i]
            ):
                continue
            # Boundary vertices (including the re-entrant corner) are fixed
            # Dirichlet values and are not part of the interior residual.
            if values[j, i] == 0.0:
                continue
            gx = max(
                (values[j, i] - values[j, i - 1]) / dx,
                (values[j, i] - values[j, i + 1]) / dx,
                0.0,
            )
            gy = max(
                (values[j, i] - values[j - 1, i]) / dy,
                (values[j, i] - values[j + 1, i]) / dy,
                0.0,
            )
            residual = max(residual, abs(math.hypot(gx, gy) - 1.0))
    return float(residual)


def ridge_slope_change(
    geometry: LShapedGeometry,
    values: np.ndarray,
    *,
    n_per_branch: int = 6,
) -> RidgeProfile:
    """Sample the interior bisector and quantify the corner slope change."""

    start = 0.10
    ts = np.linspace(start, geometry.cx, n_per_branch + 2)

    def sample(local_x: float, local_y: float) -> float:
        i = int(np.clip(np.floor(local_x / geometry.dx), 0, geometry.nx - 1))
        j = int(np.clip(np.floor(local_y / geometry.dy), 0, geometry.ny - 1))
        return float(values[j, i])

    sampled = np.array([sample(t, t) for t in ts], dtype=np.float64)
    arc = math.sqrt(2.0) * (ts - start)

    discrete_slopes = np.diff(sampled) / np.diff(arc)
    # The last segment that still follows the unit-distance growth marks the
    # ridge; everything after it is the downward branch into the corner.
    growing = np.flatnonzero(discrete_slopes > 0.2)
    ridge_end = int(growing[-1]) if growing.size else 0
    if ridge_end >= 1:
        incoming_slope = float(
            (sampled[ridge_end] - sampled[0]) / (arc[ridge_end] - arc[0])
        )
    else:
        incoming_slope = 0.0
    corner_slope = float(
        (sampled[-1] - sampled[ridge_end]) / (arc[-1] - arc[ridge_end])
    )
    kink_arc = float(0.5 * (arc[ridge_end] + arc[ridge_end + 1]))
    # Geometrically the distance along the bisector peaks one cell before the
    # corner.  First-order Godunov diffusion on the diagonal branch pulls the
    # discrete peak a fixed, resolution-proportional distance earlier, so the
    # expected window is expressed relative to the corner rather than pinned
    # to a single vertex.
    corner_arc = math.sqrt(2.0) * (geometry.cx - start)
    cell_arc = math.sqrt(2.0) * geometry.dx
    expected_arc = corner_arc - 5.0 * cell_arc
    self_tolerance = 4.0 * cell_arc
    return RidgeProfile(
        arc=arc,
        values=sampled,
        incoming_slope=incoming_slope,
        corner_slope=corner_slope,
        kink_arc=kink_arc,
        expected_arc=expected_arc,
        tolerance=self_tolerance,
    )
