"""Fast-sweeping solver for the boundary-distance (eikonal) equation.

The discretised equation is the Godunov upwind scheme

    sqrt(((u - u_xmin)/dx)_+^2 + ((u - u_ymin)/dy)_+^2) = 1

on a Cartesian grid, with zero distance imposed on boundary vertices.
Four alternating sweep directions propagate information along all
characteristic families; on a re-entrant (concave) corner the two fronts
travelling along the notch faces meet on the interior bisector, which is
exactly the ridge a single global error norm can hide.

The implementation works on plain NumPy arrays so that:

* it is usable as a platform-independent reference implementation, and
* the native C++ mini-app under ``distance/native`` mirrors the same
  local update and can be exercised under AddressSanitizer.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import numpy as np

from .geometry import StructuredGeometry2D


class SolverBudgetError(RuntimeError):
    """Raised when the sweep/iteration budget is exhausted before convergence."""


@dataclass
class SweepResult:
    """Diagnostics returned by :func:`fast_sweeping_distance`."""

    values: np.ndarray          # (ny+1, nx+1) vertex distances, NaN outside
    iterations: int             # full sweep groups actually performed
    max_change: float           # largest update of the final sweep
    converged: bool
    budget: int

    def summary(self) -> str:
        return (
            f"iterations={self.iterations}/{self.budget} "
            f"max_change={self.max_change:.3e} converged={self.converged}"
        )


def _godunov_update(target: float, ax: float, ay: float, dx: float, dy: float) -> float:
    """One local Godunov solve for ``u`` given the smaller neighbours.

    ``ax``/``ay`` are the smallest available upwind values along each axis
    (``+inf`` when no upwind neighbour exists).  The quadratic
    ``(u-ax)^2/dx^2 + (u-ay)^2/dy^2 = 1`` is solved branch-free.
    """

    have_x = math.isfinite(ax)
    have_y = math.isfinite(ay)
    if not have_x and not have_y:
        return target
    if have_x and not have_y:
        return min(target, ax + dx)
    if have_y and not have_x:
        return min(target, ay + dy)
    # Both axes contribute: solve the quadratic and keep the admissible root.
    inv_dx2 = 1.0 / (dx * dx)
    inv_dy2 = 1.0 / (dy * dy)
    a = inv_dx2 + inv_dy2
    b = -2.0 * (ax * inv_dx2 + ay * inv_dy2)
    c = ax * ax * inv_dx2 + ay * ay * inv_dy2 - 1.0
    discriminant = b * b - 4.0 * a * c
    if discriminant < 0.0:  # numerical guard; fall back to the linear branch
        return min(target, min(ax + dx, ay + dy))
    root = (-b + math.sqrt(discriminant)) / (2.0 * a)
    candidate = max(root, ax, ay)
    return min(target, candidate)


def _sweep(
    values: np.ndarray,
    active: np.ndarray,
    boundary: np.ndarray,
    dx: float,
    dy: float,
    irange: np.ndarray,
    jrange: np.ndarray,
) -> float:
    """Perform one ordered sweep, returning the largest absolute change."""

    max_change = 0.0
    ny, nx = active.shape
    for j in jrange:
        for i in irange:
            if not active[j, i] or boundary[j, i]:
                continue
            if i > 0 and active[j, i - 1]:
                left = values[j, i - 1]
            else:
                left = math.inf
            if i < nx - 1 and active[j, i + 1]:
                right = values[j, i + 1]
            else:
                right = math.inf
            if j > 0 and active[j - 1, i]:
                down = values[j - 1, i]
            else:
                down = math.inf
            if j < ny - 1 and active[j + 1, i]:
                up = values[j + 1, i]
            else:
                up = math.inf
            ax = min(left, right)
            ay = min(down, up)
            current = values[j, i]
            updated = _godunov_update(current, ax, ay, dx, dy)
            change = abs(updated - current)
            if change > max_change:
                max_change = change
            values[j, i] = updated
    return max_change


def fast_sweeping_distance(
    geometry: StructuredGeometry2D,
    *,
    max_iterations: int = 100,
    tol: float = 1.0e-12,
) -> SweepResult:
    """Compute vertex distances on the geometry grid.

    Parameters
    ----------
    geometry:
        A structured 2-D geometry (rectangle or L-shape).
    max_iterations:
        Budget of full sweep *groups*.  Each group contains the four
        alternating directions.  A :class:`SolverBudgetError` is raised when
        the budget is exhausted before ``tol`` is reached, so callers always
        know when the current iteration budget is no longer sufficient.
    tol:
        Convergence threshold on the largest absolute vertex change within a
        complete sweep group.
    """

    if not isinstance(max_iterations, (int, np.integer)) or max_iterations < 1:
        raise SolverBudgetError(f"max_iterations must be >= 1, got {max_iterations!r}")

    cell_in = geometry.cell_mask()
    active = np.zeros((geometry.ny + 1, geometry.nx + 1), dtype=bool)
    active[:-1, :-1] |= cell_in
    active[1:, :-1] |= cell_in
    active[:-1, 1:] |= cell_in
    active[1:, 1:] |= cell_in
    boundary = geometry.boundary_vertex_mask() & active

    values = np.full(active.shape, np.nan, dtype=np.float64)
    values[active] = math.inf
    values[boundary] = 0.0

    ni, nj = geometry.nx + 1, geometry.ny + 1
    directions = (
        (np.arange(ni), np.arange(nj)),       # bottom-left -> top-right
        (np.arange(ni - 1, -1, -1), np.arange(nj)),
        (np.arange(ni), np.arange(nj - 1, -1, -1)),
        (np.arange(ni - 1, -1, -1), np.arange(nj - 1, -1, -1)),
    )

    converged = False
    group_change = math.inf
    iteration = 0
    for iteration in range(1, int(max_iterations) + 1):
        group_change = 0.0
        for irange, jrange in directions:
            group_change = max(
                group_change,
                _sweep(values, active, boundary, geometry.dx, geometry.dy, irange, jrange),
            )
        if group_change <= tol:
            converged = True
            break

    if not converged:
        raise SolverBudgetError(
            f"iteration budget exhausted: fast sweeping did not converge within "
            f"{max_iterations} sweep groups; "
            f"last max change {group_change:.3e} exceeds tol {tol:.3e}"
        )

    # Enforce the two structural guarantees explicitly: boundary values stay
    # at zero up to rounding, and no interior distance is negative.
    values[boundary] = 0.0
    interior = active & ~boundary
    if np.any(values[interior] < 0.0):
        raise RuntimeError("negative interior distance produced by the sweep")

    return SweepResult(
        values=values,
        iterations=iteration,
        max_change=float(group_change),
        converged=True,
        budget=int(max_iterations),
    )
