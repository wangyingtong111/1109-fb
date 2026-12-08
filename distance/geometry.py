"""Structured 2-D test geometries for the boundary-distance study.

Two shapes are provided, both discretised on an axis-aligned Cartesian grid:

* :class:`RectangleGeometry` -- a plain rectangle, where every interior point
  sees a single closest boundary side locally.
* :class:`LShapedGeometry` -- a unit square with its upper-right quadrant
  removed.  The re-entrant corner at ``(cx, cy)`` creates an equidistant
  ridge along the interior bisector where two propagation fronts meet.

The geometries deliberately expose enough information (analytic distance,
grid coordinates and probe layouts) for every numerical claim to be
re-checked from geometry alone.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import numpy as np


class DegenerateGeometryError(ValueError):
    """Raised when a requested geometry cannot carry a meaningful distance field."""


@dataclass(frozen=True)
class Probe:
    """A single evaluation point together with its analytic distance."""

    name: str
    point: tuple[float, float]
    exact: float
    kind: str  # "boundary", "single-side" or "equidistant"


def _as_int_cells(value: int, name: str) -> int:
    if not isinstance(value, (int, np.integer)) or isinstance(value, bool):
        raise DegenerateGeometryError(
            f"{name} must be an integer, got {type(value).__name__}"
        )
    value = int(value)
    if value <= 1:
        raise DegenerateGeometryError(f"{name} must be larger than one cell, got {value}")
    return value


def _as_positive(value: float, name: str) -> float:
    value = float(value)
    if not np.isfinite(value) or value <= 0.0:
        raise DegenerateGeometryError(f"{name} must be a finite positive number, got {value!r}")
    return value


@dataclass
class StructuredGeometry2D:
    """Base class carrying shared grid bookkeeping.

    ``nx``/``ny`` count the cells along each Cartesian direction of the
    bounding box.  Concrete subclasses mark cells that fall outside the
    physical domain through :meth:`cell_mask`.
    """

    nx: int
    ny: int
    name: str
    x0: float = 0.0
    y0: float = 0.0
    width: float = 2.0
    height: float = 2.0

    def __post_init__(self) -> None:
        self.nx = _as_int_cells(self.nx, "nx")
        self.ny = _as_int_cells(self.ny, "ny")
        self.width = _as_positive(self.width, "width")
        self.height = _as_positive(self.height, "height")
        if not all(np.isfinite(v) for v in (self.x0, self.y0)):
            raise DegenerateGeometryError("origin offsets must be finite")
        self._dx = self.width / self.nx
        self._dy = self.height / self.ny
        self.x = self.x0 + self._dx * np.arange(self.nx + 1, dtype=np.float64)
        self.y = self.y0 + self._dy * np.arange(self.ny + 1, dtype=np.float64)
        self._validate_shape()

    @property
    def dx(self) -> float:
        return self._dx

    @property
    def dy(self) -> float:
        return self._dy

    def _validate_shape(self) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    def cell_mask(self) -> np.ndarray:
        """Boolean ``(ny, nx)`` mask, ``True`` for cells inside the domain."""
        raise NotImplementedError

    def boundary_vertex_mask(self) -> np.ndarray:
        """Boolean ``(ny+1, nx+1)`` mask of grid vertices on the boundary."""
        cells = self.cell_mask()
        incident = np.zeros((self.ny + 1, self.nx + 1), dtype=np.int32)
        incident[:-1, :-1] += cells
        incident[1:, :-1] += cells
        incident[:-1, 1:] += cells
        incident[1:, 1:] += cells
        active = incident > 0
        mask = np.zeros_like(incident, dtype=bool)
        for j in range(self.ny + 1):
            for i in range(self.nx + 1):
                if not active[j, i]:
                    continue
                # Interior requires all four edge-direction neighbours to be
                # active vertices.  A re-entrant corner has all four edge
                # neighbours but a missing diagonal cell, so it is correctly
                # flagged separately by its reduced incident-cell count.
                left = i > 0 and active[j, i - 1]
                right = i < self.nx and active[j, i + 1]
                down = j > 0 and active[j - 1, i]
                up = j < self.ny and active[j + 1, i]
                mask[j, i] = incident[j, i] < 4 or not (
                    left and right and down and up
                )
        return mask

    def exact_distance(self, points: np.ndarray) -> np.ndarray:
        """Exact Euclidean distance to the physical boundary."""
        raise NotImplementedError

    def probes(self) -> list[Probe]:
        """Geometrically reviewable probe points (local coordinates)."""
        raise NotImplementedError

    def translated(self, shift_x: float, shift_y: float) -> "StructuredGeometry2D":
        """Return a copy shifted by ``(shift_x, shift_y)``; probes keep relative coords."""
        clone = self.__class__(self.nx, self.ny)
        clone.__dict__.update(self.__dict__)
        clone.x0 = self.x0 + float(shift_x)
        clone.y0 = self.y0 + float(shift_y)
        clone.x = self.x + float(shift_x)
        clone.y = self.y + float(shift_y)
        return clone


@dataclass
class RectangleGeometry(StructuredGeometry2D):
    """``width x height`` rectangle, defaulting to a 2-by-2 box."""

    name: str = field(default="rectangle", init=False)

    def _validate_shape(self) -> None:
        return None

    def cell_mask(self) -> np.ndarray:
        return np.ones((self.ny, self.nx), dtype=bool)

    def exact_distance(self, points: np.ndarray) -> np.ndarray:
        points = np.asarray(points, dtype=np.float64)
        x = points[..., 0] - self.x0
        y = points[..., 1] - self.y0
        return np.minimum.reduce([x, self.width - x, y, self.height - y]).astype(np.float64)

    def probes(self) -> list[Probe]:
        x0, y0 = self.x0, self.y0
        w, h = self.width, self.height
        return [
            Probe("left-wall", (x0, y0 + 0.5 * h), 0.0, "boundary"),
            Probe("bottom-corner", (x0, y0), 0.0, "boundary"),
            Probe("near-left", (x0 + 0.25 * w, y0 + 0.5 * h), 0.25 * w, "single-side"),
            Probe("near-bottom", (x0 + 0.5 * w, y0 + 0.25 * h), 0.25 * h, "single-side"),
            Probe("centre", (x0 + 0.5 * w, y0 + 0.5 * h), min(w, h) / 2.0, "equidistant"),
        ]


@dataclass
class LShapedGeometry(StructuredGeometry2D):
    """Unit L-shape: ``[0,1]^2`` minus the upper-right quadrant.

    The re-entrant corner is at ``(cx, cy) = (0.5, 0.5)`` in local
    coordinates.  Two notch faces meet there and the equidistant ridge runs
    along ``y = x`` for ``t < cx`` and along the exterior bisector beyond.
    """

    name: str = field(default="l-shape", init=False)
    width: float = field(default=1.0, init=False)
    height: float = field(default=1.0, init=False)
    cx: float = field(default=0.5, init=False)
    cy: float = field(default=0.5, init=False)

    def _validate_shape(self) -> None:
        if self.nx % 2 or self.ny % 2:
            raise DegenerateGeometryError(
                "L-shape grid counts must be even so the re-entrant corner is a grid vertex"
            )

    def cell_mask(self) -> np.ndarray:
        xmid = self.nx // 2
        ymid = self.ny // 2
        mask = np.ones((self.ny, self.nx), dtype=bool)
        mask[ymid:, xmid:] = False
        return mask

    def _local_points(self, points: np.ndarray) -> np.ndarray:
        points = np.asarray(points, dtype=np.float64)
        return points - np.array([self.x0, self.y0], dtype=np.float64)

    def boundary_segments(self) -> tuple[tuple[float, float, float, float], ...]:
        """Physical boundary as closed local-coordinate line segments."""

        c = self.cx
        return (
            (0.0, 0.0, 1.0, 0.0),  # bottom
            (1.0, 0.0, 1.0, c),    # right lower
            (1.0, c, c, c),        # horizontal notch face
            (c, c, c, 1.0),        # vertical notch face
            (c, 1.0, 0.0, 1.0),   # top left
            (0.0, 1.0, 0.0, 0.0),  # left
        )

    def exact_distance(self, points: np.ndarray) -> np.ndarray:
        q = self._local_points(points)
        x, y = q[..., 0], q[..., 1]
        inside = (x <= self.cx) | (y <= self.cy)
        distances = np.full(x.shape, np.inf, dtype=np.float64)
        for ax, ay, bx, by in self.boundary_segments():
            seg_dx, seg_dy = bx - ax, by - ay
            denom = seg_dx * seg_dx + seg_dy * seg_dy
            t = ((x - ax) * seg_dx + (y - ay) * seg_dy) / denom
            t = np.clip(t, 0.0, 1.0)
            closest_x = ax + t * seg_dx
            closest_y = ay + t * seg_dy
            distances = np.minimum(distances, np.hypot(x - closest_x, y - closest_y))
        return np.where(inside, distances, np.nan).astype(np.float64)

    def probes(self) -> list[Probe]:
        x0, y0 = self.x0, self.y0
        c = self.cx
        # Points along the interior bisector y = x, which crosses the ridge
        # generated by the re-entrant corner at (c, c).
        bisector = [(0.10, 0.10), (0.20, 0.20), (0.30, 0.30), (0.40, 0.40), (0.45, 0.45)]
        probes = [
            Probe("outer-left-wall", (x0, y0 + 0.25), 0.0, "boundary"),
            Probe("notch-horizontal", (x0 + 0.75, y0 + self.cy), 0.0, "boundary"),
            Probe("reentrant-corner", (x0 + self.cx, y0 + self.cy), 0.0, "boundary"),
            Probe("near-left", (x0 + 0.10, y0 + 0.25), 0.10, "single-side"),
            Probe("near-bottom", (x0 + 0.25, y0 + 0.10), 0.10, "single-side"),
            Probe("notch-side", (x0 + 0.75, y0 + 0.25), 0.25, "single-side"),
        ]
        for k, (lx, ly) in enumerate(bisector):
            exact = float(
                self.exact_distance(np.array([[self.x0 + lx, self.y0 + ly]]))[0]
            )
            probes.append(
                Probe(f"bisector-{k}", (x0 + lx, y0 + ly), float(exact), "equidistant")
            )
        return probes


def make_geometry(kind: str, nx: int, ny: int | None = None) -> StructuredGeometry2D:
    """Factory used by the serial entry points and tests."""

    ny = nx if ny is None else ny
    kind = kind.lower()
    if kind in ("rectangle", "rect"):
        return RectangleGeometry(nx, ny)
    if kind in ("lshape", "l-shape", "l-shaped", "l_shaped", "l"):
        return LShapedGeometry(nx, ny)
    raise DegenerateGeometryError(f"unknown geometry kind: {kind!r}")
