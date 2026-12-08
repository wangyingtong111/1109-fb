"""Serial temperature-dependent conduction entry with trial/accept semantics.

This module is the PyMFEM-facing companion to :mod:`mfem.trial_trace`.  It
implements the small serial heat-conduction sample used by
``examples/thermal_hotspot_trial.py`` and by ``test/test_thermal_trial.py``:

* a localized Gaussian hot spot on a Cartesian quadrilateral mesh;
* an adiabatic outer boundary (no essential degrees of freedom, so the natural
  zero-flux condition is the boundary condition);
* a temperature-dependent conductivity with a steep transition at the heating
  front;
* a :class:`TrialStepper` that computes every step on a private candidate
  vector, gates the candidate with physical/front-resolution checks, and
  only promotes accepted candidates into the formal trajectory.

The normal constant-property path performs exactly one ODE solve per interval:
there is no fixed extra round of repeated solves.  Extra solves happen only
when a trial is actually rejected and a shortened retry is required.
"""

from __future__ import annotations

import os
import tempfile
import time
from dataclasses import dataclass, asdict
from typing import Any, Optional, Sequence

import numpy as np

import mfem.ser as mfem

from mfem.trial_trace import (
    CandidateMetrics,
    TrialTrace,
    compare_profiles,
)


# ---------------------------------------------------------------------------
# Configuration and physics
# ---------------------------------------------------------------------------


@dataclass
class ThermalConfig:
    """All knobs for the serial hot-spot / adiabatic-boundary sample."""

    mesh_file: Optional[str] = None
    mesh_nx: int = 16
    mesh_ny: int = 16
    mesh_sx: float = 1.0
    mesh_sy: float = 1.0
    order: int = 2
    t_final: float = 0.04
    dt_safe: float = 0.001
    dt_big: float = 0.02
    adaptive_start_dt: float = 0.04
    dt_min: float = 1.0e-5
    halving: float = 0.5
    max_attempts: int = 10
    ode_solver: str = "sdirk33"

    center_x: float = 0.5
    center_y: float = 0.5
    spot_radius: float = 0.12
    t_ambient: float = 1.0
    t_hot: float = 3.0

    # k(T) = k_lo + (k_hi - k_lo) * sigmoid((T - T_transition) / k_width)
    k_lo: float = 0.25
    k_hi: float = 1.80
    k_transition_t: float = 1.75
    k_width: float = 0.06
    constant_k: Optional[float] = None

    # Acceptance gate (all criteria must hold for a trial to be accepted).
    t_floor: float = 0.0
    peak_overshoot: float = 0.75
    boundary_tol: float = 0.02
    max_coeff_jump: float = 0.85
    max_peak_change: float = 0.40
    gate_enabled: bool = True

    solver_rel_tol: float = 1.0e-10
    solver_abs_tol: float = 1.0e-14
    solver_max_iter: int = 300
    retain_profiles: bool = True
    profile_stride: int = 1

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def with_overrides(self, **overrides: Any) -> "ThermalConfig":
        data = asdict(self)
        data.update(overrides)
        return ThermalConfig(**data)


def conductivity_values(temperature: np.ndarray, cfg: ThermalConfig) -> np.ndarray:
    """Temperature-dependent conductivity at DOF temperatures."""
    temp = np.asarray(temperature, dtype=float)
    if cfg.constant_k is not None:
        return np.full_like(temp, float(cfg.constant_k))
    transition = 1.0 / (1.0 + np.exp(-(temp - cfg.k_transition_t) / cfg.k_width))
    return cfg.k_lo + (cfg.k_hi - cfg.k_lo) * transition


def write_inline_mesh(nx: int, ny: int, sx: float, sy: float,
                      path: Optional[str] = None) -> str:
    """Write a small MFEM inline Cartesian quad mesh and return its path."""
    if path is None:
        fd, path = tempfile.mkstemp(prefix="thermal-hotspot-", suffix=".mesh")
        os.close(fd)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(
            "MFEM INLINE mesh v1.0\n\n"
            "type = quad\n"
            f"nx = {int(nx)}\n"
            f"ny = {int(ny)}\n"
            f"sx = {float(sx)}\n"
            f"sy = {float(sy)}\n"
        )
    return path


class HotSpotCoefficient(mfem.PyCoefficient):
    """Smooth Gaussian hot spot plus the uniform ambient temperature."""

    def __init__(self, cfg: ThermalConfig):
        mfem.PyCoefficient.__init__(self)
        self.cfg = cfg

    def EvalValue(self, x: Any) -> float:
        coord = np.asarray(x, dtype=float)
        radius2 = ((coord[0] - self.cfg.center_x) ** 2
                   + (coord[1] - self.cfg.center_y) ** 2)
        return float(self.cfg.t_ambient
                     + (self.cfg.t_hot - self.cfg.t_ambient)
                     * np.exp(-radius2 / (self.cfg.spot_radius ** 2)))


# ---------------------------------------------------------------------------
# PyMFEM operator (lagged temperature-dependent diffusion, as in ex16)
# ---------------------------------------------------------------------------


class ConductionOperator(mfem.PyTimeDependentOperator):
    """``du/dt = M^{-1} (-K(k(u)) u)`` with the coefficient frozen per step.

    The matrix ``K`` is reassembled by :meth:`assemble_k` from the accepted
    state at the start of every interval (and again after a rejected trial to
    clear the cached implicit matrix).  Temporary ``M + dt K`` operators are
    owned by this object and released when the cache is invalidated; the C++
    lifetime counterpart is covered by ``test/cpp/test_trial_lifetime.cpp``.
    """

    def __init__(self, model: "ThermalModel"):
        mfem.PyTimeDependentOperator.__init__(
            self, model.fespace.GetTrueVSize(), 0.0)
        self.model = model
        self.cfg = model.cfg
        self.ess_tdof = mfem.intArray()

        self.Mmat = mfem.SparseMatrix()
        self.Kmat = mfem.SparseMatrix()
        self.M_solver = mfem.CGSolver()
        self.M_prec = mfem.DSmoother()
        self.T_solver = mfem.CGSolver()
        self.T_prec = mfem.DSmoother()
        self.work = mfem.Vector(self.Height())
        self.Tmat: Optional[mfem.SparseMatrix] = None

        self.M_form = mfem.BilinearForm(model.fespace)
        self.M_form.AddDomainIntegrator(mfem.MassIntegrator())
        self.M_form.Assemble()
        self.M_form.FormSystemMatrix(self.ess_tdof, self.Mmat)

        for solver, prec, matrix in (
            (self.M_solver, self.M_prec, self.Mmat),
            (self.T_solver, self.T_prec, None),
        ):
            solver.iterative_mode = False
            solver.SetRelTol(self.cfg.solver_rel_tol)
            solver.SetAbsTol(self.cfg.solver_abs_tol)
            solver.SetMaxIter(self.cfg.solver_max_iter)
            solver.SetPrintLevel(0)
            solver.SetPreconditioner(prec)
            if matrix is not None:
                solver.SetOperator(matrix)

        self.trial_iterations = 0
        self.trial_converged = True

    def begin_step(self) -> None:
        self.trial_iterations = 0
        self.trial_converged = True

    def assemble_k(self, u_true: mfem.Vector) -> np.ndarray:
        """Rebuild the diffusion matrix from temperature DOFs ``u_true``."""
        u_gf = mfem.GridFunction(self.model.fespace)
        u_gf.SetFromTrueDofs(u_true)
        temperature = np.array(u_gf.GetDataArray(), copy=True)
        k_values = conductivity_values(temperature, self.cfg)

        k_gf = mfem.GridFunction(self.model.fespace)
        k_vector = mfem.Vector(np.ascontiguousarray(k_values))
        k_gf.SetFromTrueDofs(k_vector)

        self.K_form = mfem.BilinearForm(self.model.fespace)
        coefficient = mfem.GridFunctionCoefficient(k_gf)
        self.K_form.AddDomainIntegrator(mfem.DiffusionIntegrator(coefficient))
        self.K_form.Assemble()
        self.K_form.FormSystemMatrix(self.ess_tdof, self.Kmat)

        # Drop the cached M + dt K operator so the next stage/step rebuilds it
        # with the correct dt and the solver re-binds its operator.
        self.Tmat = None
        return k_values

    def _track(self, solver: mfem.CGSolver) -> None:
        self.trial_iterations += int(solver.GetNumIterations())
        if not bool(solver.GetConverged()):
            self.trial_converged = False

    def Mult(self, u: mfem.Vector, u_dt: mfem.Vector) -> None:
        self.Kmat.Mult(u, self.work)
        self.work.Neg()
        self.M_solver.Mult(self.work, u_dt)
        self._track(self.M_solver)

    def ImplicitSolve(self, dt: float, u: mfem.Vector,
                      du_dt: mfem.Vector) -> None:
        if self.Tmat is None:
            self.Tmat = mfem.Add(1.0, self.Mmat, float(dt), self.Kmat)
            self.T_solver.SetOperator(self.Tmat)
        self.Kmat.Mult(u, self.work)
        self.work.Neg()
        self.T_solver.Mult(self.work, du_dt)
        self._track(self.T_solver)


# ---------------------------------------------------------------------------
# Model: mesh, space, initial state, heat accounting, boundary probes
# ---------------------------------------------------------------------------


class ThermalModel:
    """Owns the MFEM objects for one serial thermal configuration."""

    def __init__(self, cfg: ThermalConfig, mesh_file: Optional[str] = None):
        self.cfg = cfg
        self.mesh_path = mesh_file or cfg.mesh_file
        self._owns_mesh_file = False
        if self.mesh_path is None or not os.path.isfile(self.mesh_path):
            self.mesh_path = write_inline_mesh(cfg.mesh_nx, cfg.mesh_ny,
                                                cfg.mesh_sx, cfg.mesh_sy)
            self._owns_mesh_file = True

        self.mesh = mfem.Mesh(self.mesh_path, 1, 1)
        self.dim = self.mesh.Dimension()
        self.fec = mfem.H1_FECollection(int(cfg.order), self.dim)
        self.fespace = mfem.FiniteElementSpace(self.mesh, self.fec)
        self.n_dofs = int(self.fespace.GetTrueVSize())

        self.initial_gf = mfem.GridFunction(self.fespace)
        self.initial_gf.ProjectCoefficient(HotSpotCoefficient(cfg))
        self.u0 = mfem.Vector()
        self.initial_gf.GetTrueDofs(self.u0)
        self.u0_array = np.array(self.u0.GetDataArray(), copy=True)

        # Heat content Q = integral T dOmega, via the fixed mass-weight LF.
        self.heat_lf = mfem.LinearForm(self.fespace)
        self.heat_lf.AddDomainIntegrator(
            mfem.DomainLFIntegrator(mfem.ConstantCoefficient(1.0)))
        self.heat_lf.Assemble()
        self._heat_weights = np.array(self.heat_lf.GetDataArray(), copy=True)
        self.Q0 = float(np.dot(self._heat_weights, self.u0_array))

        # Boundary true DOFs (adiabatic outer boundary: natural Neumann).
        self.boundary_dofs = self._build_boundary_dofs()

        self.operator = ConductionOperator(self)
        self.k0 = self.operator.assemble_k(self.u0)

    def _build_boundary_dofs(self) -> list[int]:
        marker = mfem.intArray([1])
        ess = mfem.intArray()
        try:
            self.fespace.GetEssentialTrueDofs(marker, ess)
            return [int(ess[i]) for i in range(ess.Size())]
        except Exception:
            return []

    def array(self, u: mfem.Vector) -> np.ndarray:
        return np.array(u.GetDataArray(), copy=True)

    def heat(self, u: mfem.Vector) -> float:
        return float(np.dot(self._heat_weights,
                            np.asarray(u.GetDataArray(), dtype=float)))

    def heat_array(self, values: np.ndarray) -> float:
        return float(np.dot(self._heat_weights, np.asarray(values, dtype=float)))

    def boundary_max_abs(self, values: np.ndarray) -> float:
        if not self.boundary_dofs:
            return float("nan")
        return float(np.max(np.abs(values[self.boundary_dofs]
                                   - self.cfg.t_ambient)))

    def coefficient_jump(self, k_previous: np.ndarray,
                         k_candidate: np.ndarray) -> float:
        if self.cfg.constant_k is not None:
            return 0.0
        contrast = max(self.cfg.k_hi - self.cfg.k_lo, 1.0e-12)
        return float(np.max(np.abs(k_candidate - k_previous)) / contrast)

    def diffusion_row_sum(self) -> dict[str, float]:
        """Check K @ 1 ~ 0, the discrete signature of the adiabatic boundary."""
        ones = mfem.Vector(self.n_dofs)
        ones.Assign(1.0)
        result = mfem.Vector(self.n_dofs)
        self.operator.Kmat.Mult(ones, result)
        row_sum = np.array(result.GetDataArray(), copy=True)
        k_data = np.array(self.operator.Kmat.GetDataArray()
                           if hasattr(self.operator.Kmat, "GetDataArray")
                           else [], copy=True)
        scale = float(np.max(np.abs(k_data))) if k_data.size else 1.0
        return {"max_abs_row_sum": float(np.max(np.abs(row_sum))),
                "relative": float(np.max(np.abs(row_sum)) / max(scale, 1e-30))}

    def make_ode_solver(self) -> Any:
        name = self.cfg.ode_solver.lower()
        if name in ("sdirk33", "3"):
            return mfem.SDIRK33Solver()
        if name in ("sdirk23", "2"):
            return mfem.SDIRK23Solver(2)
        if name in ("be", "backward_euler", "1"):
            return mfem.BackwardEulerSolver()
        if name in ("midpoint", "22"):
            return mfem.ImplicitMidpointSolver()
        raise ValueError(f"unknown ODE solver: {self.cfg.ode_solver}")

    def final_gridfunction(self, u: mfem.Vector) -> mfem.GridFunction:
        gf = mfem.GridFunction(self.fespace)
        gf.SetFromTrueDofs(u)
        return gf


# ---------------------------------------------------------------------------
# Acceptance gate
# ---------------------------------------------------------------------------


class AcceptanceGate:
    """Physical + front-resolution criteria for accepting a trial state."""

    def __init__(self, cfg: ThermalConfig):
        self.cfg = cfg

    def evaluate(self, values: np.ndarray, metrics: CandidateMetrics) -> tuple[bool, Optional[str]]:
        cfg = self.cfg
        if not cfg.gate_enabled:
            return True, None
        if not bool(np.all(np.isfinite(values))):
            return False, "candidate contains non-finite values"
        if not metrics.solver_converged:
            return False, "linear solver did not converge for the trial"
        t_min = float(np.min(values))
        t_max = float(np.max(values))
        if t_min < cfg.t_floor - 1.0e-12:
            return False, f"temperature below physical floor {cfg.t_floor:g} (min={t_min:.6g})"
        if t_max > cfg.t_hot + cfg.peak_overshoot + 1.0e-12:
            return False, (f"peak {t_max:.6g} exceeds max-principle envelope "
                           f"{cfg.t_hot + cfg.peak_overshoot:g}")
        if np.isfinite(metrics.boundary_max_abs) and \
                metrics.boundary_max_abs > cfg.boundary_tol:
            return False, (f"adiabatic boundary perturbed by "
                           f"{metrics.boundary_max_abs:.3g} > {cfg.boundary_tol:g}")
        if metrics.coefficient_jump > cfg.max_coeff_jump:
            return False, (f"conductivity front jumps by "
                           f"{metrics.coefficient_jump:.3f} of contrast in one "
                           f"step (> {cfg.max_coeff_jump:g})")
        peak_change = abs(t_max - cfg.t_hot) / max(cfg.t_hot - cfg.t_ambient, 1e-30)
        # The peak reference for the first step is the initial hot peak; for
        # later steps the caller stores the previous peak in metrics.extra.
        previous_peak = metrics.extra.get("previous_peak", cfg.t_hot)
        peak_step_change = abs(t_max - previous_peak) / max(cfg.t_hot - cfg.t_ambient, 1e-30)
        if peak_step_change > cfg.max_peak_change:
            return False, (f"peak changes by {peak_step_change:.3f} of the hot "
                           f"range in one step (> {cfg.max_peak_change:g})")
        return True, None


# ---------------------------------------------------------------------------
# Trial-accepting stepper
# ---------------------------------------------------------------------------


class StepRejected(RuntimeError):
    """Raised when every retry for an interval is rejected."""


class TrialStepper:
    """Run the thermal model with observable trial/accepted bookkeeping."""

    def __init__(self, cfg: ThermalConfig, trace: Optional[TrialTrace] = None,
                 run_id: str = "thermal", model: Optional[ThermalModel] = None,
                 verbose: bool = True):
        self.cfg = cfg
        self.verbose = verbose
        self.trace = trace or TrialTrace(run_id=run_id,
                                         retain_profiles=cfg.retain_profiles,
                                         profile_stride=cfg.profile_stride)
        self.model = model or ThermalModel(cfg)
        self.gate = AcceptanceGate(cfg)
        self.ode = self.model.make_ode_solver()
        self.ode.Init(self.model.operator)

        self.u = self.model.u0
        self.u_array = self.model.u0_array
        self.t = 0.0
        self.k_previous = self.model.k0
        self.Q0 = self.model.Q0
        self.previous_peak = float(self.u_array.max())

        initial_metrics = CandidateMetrics(
            t=0.0, dt=0.0, n_dofs=self.model.n_dofs,
            t_min=float(self.u_array.min()), t_max=float(self.u_array.max()),
            heat=self.Q0, heat_drift_rel=0.0,
            boundary_max_abs=self.model.boundary_max_abs(self.u_array),
            coefficient_jump=0.0, finite=True, solver_iterations=0,
            solver_converged=True, active_states=1)
        self.trace.record_initial(
            0.0, self.Q0, profile=self.u_array,
            t_min=initial_metrics.t_min, t_max=initial_metrics.t_max,
            metrics=initial_metrics)
        self._log(f"[{self.trace.run_id}] init dofs={self.model.n_dofs} "
                  f"Q0={self.Q0:.10f} peak={self.previous_peak:.6f}")

    def _log(self, message: str) -> None:
        if self.verbose:
            print(message, flush=True)

    def _make_metrics(self, values: np.ndarray, t_end: float, dt: float,
                      iterations: int, converged: bool,
                      k_candidate: np.ndarray) -> CandidateMetrics:
        heat = self.model.heat_array(values)
        return CandidateMetrics(
            t=float(t_end), dt=float(dt), n_dofs=self.model.n_dofs,
            t_min=float(values.min()), t_max=float(values.max()),
            heat=heat,
            heat_drift_rel=float((heat - self.Q0) / self.Q0),
            boundary_max_abs=self.model.boundary_max_abs(values),
            coefficient_jump=self.model.coefficient_jump(self.k_previous,
                                                          k_candidate),
            finite=bool(np.all(np.isfinite(values))),
            solver_iterations=int(iterations),
            solver_converged=bool(converged),
            active_states=2,
            extra={"previous_peak": float(self.previous_peak)})

    def run(self, *, t_final: Optional[float] = None,
            dt_safe: Optional[float] = None,
            forced_first_dt: Optional[float] = None,
            coarse_event: Optional[dict[str, float]] = None,
            adaptive: bool = False) -> TrialTrace:
        """March to ``t_final`` with trial/accept semantics.

        ``forced_first_dt`` makes the very first interval a coarse trial (the
        demo uses this to create the rejected visit to a shared time point).
        ``coarse_event={"t": t_warm, "dt": dt_big}`` places one deliberate
        coarse trial at an already-accepted time (used after a short warm-up).
        When ``adaptive`` is true, rejected attempts halve the step until the
        gate passes; otherwise the first retry after a coarse forced trial uses
        ``dt_safe`` so the accepted schedule matches the reference run exactly.
        """
        cfg = self.cfg
        t_final = float(cfg.t_final if t_final is None else t_final)
        safe_dt = float(cfg.dt_safe if dt_safe is None else dt_safe)
        dt = safe_dt
        if coarse_event is not None:
            pending_coarse: Optional[dict[str, float]] = dict(coarse_event)
        elif forced_first_dt is not None:
            pending_coarse = {"t": 0.0, "dt": float(forced_first_dt)}
        else:
            pending_coarse = None

        while self.t < t_final - 1.0e-12:
            forced_this_interval = False
            if pending_coarse is not None and \
                    abs(self.t - float(pending_coarse["t"])) <= 1.0e-9:
                interval_dt = min(float(pending_coarse["dt"]),
                                  t_final - self.t)
                pending_coarse = None
                forced_this_interval = True
            else:
                interval_dt = min(dt, t_final - self.t)

            attempt_dt = interval_dt
            attempt = 0
            accepted = False
            while True:
                attempt += 1
                started = time.perf_counter()
                with self.trace.trial(self.t, attempt_dt, attempt=attempt) as handle:
                    handle.t_end = self.t + attempt_dt
                    self.model.operator.begin_step()
                    candidate = mfem.Vector(self.u)
                    t_returned, _dt_returned = self.ode.Step(
                        candidate, self.t, attempt_dt)
                    handle.add_solve_call(1)
                    values = self.model.array(candidate)
                    k_candidate = conductivity_values(values, cfg)
                    metrics = self._make_metrics(
                        values, float(t_returned), attempt_dt,
                        self.model.operator.trial_iterations,
                        self.model.operator.trial_converged, k_candidate)
                    handle.t_end = float(t_returned)
                    handle.set_metrics(metrics)
                    ok, reason = self.gate.evaluate(values, metrics)
                    if ok:
                        point = handle.accept(profile=values)
                        self.u = candidate
                        self.u_array = values
                        self.t = float(t_returned)
                        self.k_previous = k_candidate
                        self.previous_peak = float(values.max())
                        self.model.operator.assemble_k(self.u)
                        dt = attempt_dt if adaptive else safe_dt
                        accepted = True
                        self._log(
                            f"[{self.trace.run_id}] accept a{attempt} "
                            f"dt={attempt_dt:g} t={self.t:.6f} "
                            f"min={metrics.t_min:.5f} max={metrics.t_max:.5f} "
                            f"Qdrift={metrics.heat_drift_rel:+.2e} "
                            f"kjump={metrics.coefficient_jump:.3f} "
                            f"bnd={metrics.boundary_max_abs:.2e} "
                            f"iter={metrics.solver_iterations} "
                            f"({time.perf_counter()-started:.2f}s)")
                        break
                    rejection = handle.reject(reason, metrics)
                    self._log(
                        f"[{self.trace.run_id}] REJECT a{attempt} "
                        f"dt={attempt_dt:g} -> t_end={handle.t_end:.6f} "
                        f"min={metrics.t_min:.5f} max={metrics.t_max:.5f} "
                        f"kjump={metrics.coefficient_jump:.3f} "
                        f"bnd={metrics.boundary_max_abs:.2e} reason={reason}")
                    del candidate
                    # Roll the model's cached operator/matrix back to the
                    # untouched accepted state before the retry.
                    self.model.operator.assemble_k(self.u)

                    if adaptive:
                        next_dt = attempt_dt * cfg.halving
                    elif attempt == 1 and forced_this_interval:
                        # The deliberately coarse forced trial failed: restart
                        # from the same accepted time with the reference safe
                        # step so the accepted grid matches the reference run.
                        next_dt = min(safe_dt, t_final - self.t)
                    else:
                        next_dt = attempt_dt * cfg.halving
                    if next_dt < cfg.dt_min - 1.0e-15:
                        raise StepRejected(
                            f"retry step {next_dt:g} below dt_min="
                            f"{cfg.dt_min:g} at t={self.t:g}; last reason: {reason}")
                    self.trace.retry(self.t, attempt_dt, next_dt, attempt, reason)
                    attempt_dt = next_dt
                    if attempt >= cfg.max_attempts:
                        raise StepRejected(
                            f"no acceptable step from t={self.t:g} after "
                            f"{attempt} attempts; last reason: {reason}")
            if not accepted:  # pragma: no cover - defensive
                raise StepRejected("interval did not accept a trial")

        self._log(f"[{self.trace.run_id}] finished t={self.t:.6f} "
                  f"accepted={self.trace.accepted_count} "
                  f"rejected={self.trace.rejected_count} "
                  f"solves={self.trace.solve_calls}")
        return self.trace

    def final_profile(self) -> np.ndarray:
        return np.array(self.u_array, copy=True)


# ---------------------------------------------------------------------------
# High-precision reference and profile comparison
# ---------------------------------------------------------------------------


def run_high_precision_reference(cfg: ThermalConfig,
                                 verbose: bool = True
                                 ) -> tuple[TrialTrace, ThermalModel, np.ndarray]:
    """Run a higher-order / smaller-step reference on the same mesh.

    Returns the trace, the HP model (whose final GridFunction lives on a
    higher-order space), and the HP final temperature vector in the HP true
    DOF ordering.  Use :func:`project_profile_to` to compare against a
    production Q2 space on the same mesh.
    """
    hp_cfg = cfg.with_overrides(
        order=max(int(cfg.order) + 1, 3),
        dt_safe=max(cfg.dt_safe / 2.0, 1.0e-5),
        dt_big=None,
        adaptive_start_dt=None,
        retain_profiles=True,
        profile_stride=10 ** 9,
        solver_rel_tol=1.0e-12,
            gate_enabled=False,
    )
    trace = TrialTrace(run_id="high_precision", retain_profiles=False)
    stepper = TrialStepper(hp_cfg, trace=trace, verbose=verbose)
    stepper.run()
    return trace, stepper.model, stepper.final_profile()


def project_profile_to(source_model: ThermalModel, source_u: mfem.Vector,
                       target_model: ThermalModel) -> np.ndarray:
    """Project a source solution (Vector or numpy array) onto target FE space.

    The source and target models share the same mesh; the source is typically a
    higher-order space and the target the production Q2 space.
    """
    if isinstance(source_u, np.ndarray):
        source_vector = mfem.Vector(np.ascontiguousarray(source_u, dtype=float))
    else:
        source_vector = source_u
    source_gf = source_model.final_gridfunction(source_vector)
    target_gf = mfem.GridFunction(target_model.fespace)
    coefficient = mfem.GridFunctionCoefficient(source_gf)
    target_gf.ProjectCoefficient(coefficient)
    target_u = mfem.Vector()
    target_gf.GetTrueDofs(target_u)
    return np.array(target_u.GetDataArray(), copy=True)


def profile_error(reference: Sequence[float], candidate: Sequence[float]) -> dict[str, float]:
    return compare_profiles(reference, candidate)
