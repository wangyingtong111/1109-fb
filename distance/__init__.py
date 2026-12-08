"""Serial boundary-distance toolkit built on top of PyMFEM.

Public entry points:

* :class:`DistanceSolver` -- serial solver owning the MFEM mesh, finite
  element space and distance :class:`mfem.GridFunction`.
* :func:`make_geometry` -- rectangle / re-entrant-corner geometry factory.
* :class:`DegenerateGeometryError` / :class:`SolverBudgetError` -- explicit
  failure conclusions for bad input or an exhausted iteration budget.
"""

from .geometry import (
    DegenerateGeometryError,
    LShapedGeometry,
    Probe,
    RectangleGeometry,
    StructuredGeometry2D,
    make_geometry,
)
from .mfem_wrapper import DistanceReport, DistanceSolver, ProbeSample
from .quality import reference_distance_grid, ridge_slope_change
from .solver import SolverBudgetError, SweepResult, fast_sweeping_distance

__all__ = [
    "DegenerateGeometryError",
    "DistanceReport",
    "DistanceSolver",
    "LShapedGeometry",
    "Probe",
    "ProbeSample",
    "RectangleGeometry",
    "SolverBudgetError",
    "StructuredGeometry2D",
    "SweepResult",
    "fast_sweeping_distance",
    "make_geometry",
    "reference_distance_grid",
    "ridge_slope_change",
]
