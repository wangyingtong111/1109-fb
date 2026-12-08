"""PyAMG hierarchy construction, reuse refresh and solving helpers.

The expensive part of a smoothed-aggregation setup is the strength
graph, aggregation and prolongator construction.  For rounds that only
change a small coefficient segment without changing the conduction graph,
the constructed hierarchy structure (``P``/``R`` and the smoother plans)
is reused: only the fine matrix is replaced and every coarse operator is
refreshed by the Galerkin product ``A_c = R A P``.  The cached coarse
direct/pseudoinverse solver is invalidated so it never serves a stale
factorization.

A connectivity change invalidates the reused aggregation: callers run a
capped V-cycle probe to obtain objective convergence evidence and then
build a brand-new hierarchy.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import scipy.sparse as sp

import pyamg


AMG_OPTIONS: dict[str, Any] = {
    "max_levels": 10,
    "max_coarse": 10,
    "coarse_solver": "pinv",
}


@dataclass
class SolveResult:
    x: np.ndarray
    iterations: int
    residuals: list[float] = field(default_factory=list)
    method: str = "amg-cg"
    elapsed_seconds: float = 0.0
    converged: bool = True


def build_fresh_hierarchy(A: sp.csr_matrix, **overrides: Any):
    """Construct a completely new double-precision PyAMG hierarchy."""
    options = dict(AMG_OPTIONS)
    options.update(overrides)
    return pyamg.smoothed_aggregation_solver(A.tocsr(), **options)


def refresh_reused_hierarchy(ml, A_new: sp.csr_matrix) -> float:
    """Refresh ``ml``'s operators for ``A_new`` while keeping P/R structure.

    Returns the elapsed wall time of the refresh (seconds).
    """
    start = time.perf_counter()
    levels = ml.levels
    A_new = A_new.tocsr()
    levels[0].A = A_new
    for level_index in range(len(levels) - 1):
        level = levels[level_index]
        coarse_A = (level.R @ level.A @ level.P).tocsr()
        levels[level_index + 1].A = coarse_A
    # The default 'pinv' coarse solver caches its pseudoinverse on the
    # solver object; drop any cached factorization for the new operators.
    coarse_solver = ml.coarse_solver
    for cached_attr in ("P", "LU", "LU_and_P"):
        if hasattr(coarse_solver, cached_attr):
            try:
                delattr(coarse_solver, cached_attr)
            except AttributeError:
                coarse_solver.__dict__.pop(cached_attr, None)
    return time.perf_counter() - start


def hierarchy_stack_bytes(ml) -> int:
    """Estimate live bytes occupied by one hierarchy's matrices/prolongators."""
    total = 0
    for level in ml.levels:
        for name in ("A", "P", "R"):
            operator = getattr(level, name, None)
            if operator is None:
                continue
            operator = operator.tocsr()
            total += int(operator.data.nbytes)
            total += int(operator.indices.nbytes)
            total += int(operator.indptr.nbytes)
    return total


def probe_reuse(ml, b: np.ndarray, cycles: int = 20) -> dict[str, Any]:
    """Run a capped plain V-cycle probe and return convergence evidence.

    The probe never applies an iterative tolerance stop; it performs
    exactly ``cycles`` V-cycles so different rounds are compared at the
    same budget.  The late-cycle geometric reduction factor measures the
    slow coarse-mode convergence that stale interpolation degrades.
    """
    residual_history: list[float] = []
    start = time.perf_counter()
    _x = ml.solve(
        b,
        x0=np.zeros_like(b),
        tol=0.0,
        maxiter=int(cycles),
        residuals=residual_history,
    )
    elapsed = time.perf_counter() - start
    history = [float(r) for r in residual_history]
    r0 = history[0] if history else float("inf")
    rk = history[-1] if history else float("inf")
    tail_window = min(5, len(history) - 1)
    if tail_window >= 2 and history[-1 - tail_window] > 0.0:
        rho_tail = float((history[-1] / history[-1 - tail_window]) ** (1 / tail_window))
    else:
        rho_tail = float("nan")
    reduction = float(rk / r0) if r0 > 0 else float("inf")
    return {
        "probe_cycles": int(cycles),
        "residual_initial": r0,
        "residual_final": rk,
        "residual_reduction": reduction,
        "rho_tail": rho_tail,
        "elapsed_seconds": elapsed,
        "history": history,
    }


def solve_with_hierarchy(
    ml,
    A: sp.csr_matrix,
    b: np.ndarray,
    x0: np.ndarray | None = None,
    tol: float = 1.0e-13,
    maxiter: int = 300,
) -> SolveResult:
    """Solve ``A x = b`` with the AMG hierarchy as CG preconditioner.

    CG acceleration drives the double-precision residual to a tight
    tolerance, which keeps tiny gate heat fluxes accurate even in the
    near-insulating regime.  Falls back to standalone V-cycles if the
    Krylov path is unavailable.
    """
    if x0 is None:
        x0 = np.zeros_like(b)
    x0 = np.asarray(x0, dtype=np.float64)
    residual_history: list[float] = []
    start = time.perf_counter()
    try:
        x = ml.solve(
            b,
            x0=x0,
            tol=tol,
            maxiter=maxiter,
            accel="cg",
            residuals=residual_history,
        )
        method = "amg-cg"
    except Exception:  # pragma: no cover - defensive fallback
        residual_history = []
        x = ml.solve(
            b,
            x0=x0,
            tol=1.0e-12,
            maxiter=maxiter,
            residuals=residual_history,
        )
        method = "amg-vcycle"
    elapsed = time.perf_counter() - start
    x = np.asarray(x, dtype=np.float64)
    relative_residual = float(
        np.linalg.norm(b - A @ x) / max(np.linalg.norm(b), 1.0e-300)
    )
    iterations = max(0, len(residual_history) - 1)
    return SolveResult(
        x=x,
        iterations=int(iterations),
        residuals=[float(r) for r in residual_history],
        method=method,
        elapsed_seconds=elapsed,
        converged=relative_residual <= max(tol * 10.0, 1.0e-10),
    )


def solve_plain_vcycle(
    ml,
    b: np.ndarray,
    tol: float = 1.0e-11,
    maxiter: int = 500,
) -> SolveResult:
    """Standalone V-cycle solve used for the blind-reuse diagnostic."""
    residual_history: list[float] = []
    start = time.perf_counter()
    x = ml.solve(
        b,
        x0=np.zeros_like(b),
        tol=tol,
        maxiter=maxiter,
        residuals=residual_history,
    )
    elapsed = time.perf_counter() - start
    return SolveResult(
        x=np.asarray(x, dtype=np.float64),
        iterations=max(0, len(residual_history) - 1),
        residuals=[float(r) for r in residual_history],
        method="amg-vcycle",
        elapsed_seconds=elapsed,
    )
