"""Overlapping Schwarz solver for multi-material diffusion with rank-deficient
(insulated-cavity) local patches.

The package keeps every patch, including the singular ones that live entirely
inside an insulated cavity, inside one Python solve.  Singular local systems
are handled with a rank-revealing pseudoinverse; the unresolvable null-space
component is reported explicitly rather than silently filled with noise.
"""

from .problem import DiffusionProblem, build_problem
from .local_solve import LocalSolveResult, solve_local, RANK_TOL
from .cache import BoundedFactorCache
from .schwarz import SchwarzSmoother, SweepRecord, ACCEPTED, REJECTED
from .native_bridge import NativeBridge, NativeUnavailable

__all__ = [
    "DiffusionProblem",
    "build_problem",
    "LocalSolveResult",
    "solve_local",
    "RANK_TOL",
    "BoundedFactorCache",
    "SchwarzSmoother",
    "SweepRecord",
    "ACCEPTED",
    "REJECTED",
    "NativeBridge",
    "NativeUnavailable",
]
