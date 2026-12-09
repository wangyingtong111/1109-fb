"""PyAMG: Algebraic Multigrid Solvers in Python."""

from . import (aggregation, amg_core, classical, gallery, krylov, relaxation, util, vis)
from . import (blackbox, graph, graph_ref, multilevel, quasiperiodic, strength)

from .multilevel import coarse_grid_solver, multilevel_solver, MultilevelSolver
from .classical import ruge_stuben_solver, air_solver
from .aggregation import smoothed_aggregation_solver, rootnode_solver, pairwise_solver
from .gallery import demo
from .blackbox import solve, solver, solver_configuration
from .quasiperiodic import (
    QuasiPeriodicConvergenceError,
    QuasiPeriodicInfo,
    QuasiPeriodicReferenceError,
    QuasiPeriodicResult,
    QuasiPeriodicSourceError,
    QuasiPeriodicSolver,
    QuasiPeriodicStatus,
    quasi_periodic_solve,
    quasi_periodic_solver,
    quasiperiodic_solve,
    quasiperiodic_solver,
    solve_quasi_periodic,
    solve_quasiperiodic,
)

import importlib.metadata
__version__ = importlib.metadata.version(__name__)

__all__ = [
    'MultilevelSolver',
    'QuasiPeriodicConvergenceError',
    'QuasiPeriodicInfo',
    'QuasiPeriodicReferenceError',
    'QuasiPeriodicResult',
    'QuasiPeriodicSolver',
    'QuasiPeriodicSourceError',
    'QuasiPeriodicStatus',
    '__version__',
    'aggregation',
    'air_solver',
    'amg_core',
    'blackbox',
    'classical',
    'coarse_grid_solver',
    'demo',
    'gallery',
    'graph',
    'graph_ref',
    'krylov',
    'multilevel',
    'multilevel_solver',
    'pairwise_solver',
    'quasi_periodic_solve',
    'quasi_periodic_solver',
    'quasiperiodic',
    'quasiperiodic_solve',
    'quasiperiodic_solver',
    'relaxation',
    'rootnode_solver',
    'ruge_stuben_solver',
    'smoothed_aggregation_solver',
    'solve',
    'solve_quasi_periodic',
    'solve_quasiperiodic',
    'solver',
    'solver_configuration',
    'strength',
    'util',
    'vis',
]

__all__ += ['test']

__doc__ += """

Utility tools
-------------
test         Run pyamg unittests (requires pytest)
__version__  pyamg version string
"""

from pyamg._tools._tester import PytestTester  # noqa
test = PytestTester(__name__)
del PytestTester
