"""Observable trial / accepted-solution tracking for PyMFEM time stepping.

The thermal entry point uses this module to keep the *trial* state and the
*accepted* trajectory strictly separate.  A trial step is computed from the
last accepted state on a private candidate vector.  Its result is recorded as
a ``trial`` event and only promoted into the formal trajectory when the
acceptance gate passes.  A rejected trial is kept in the event log (so the
failed visit to a time point is observable) but is never appended to
:attr:`TrialTrace.trajectory` and never mutates the accepted time/state.

The module is intentionally independent of MFEM so that the bookkeeping can
be unit tested with plain Python/numpy and reused by any time integrator.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Iterable, Optional, Sequence


class EventKind(str, Enum):
    """Kind of a recorded entry in :attr:`TrialTrace.events`."""

    INITIAL = "initial"
    TRIAL = "trial"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    RETRY = "retry"
    INFO = "info"


class Outcome(str, Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


def _json_default(obj: Any) -> Any:
    """JSON converter that understands numpy scalars/arrays and dataclasses."""
    if hasattr(obj, "tolist"):
        try:
            return obj.tolist()
        except Exception:
            pass
    if hasattr(obj, "__float__"):
        try:
            return float(obj)
        except Exception:
            pass
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, Path):
        return str(obj)
    return str(obj)


@dataclass
class CandidateMetrics:
    """Scalar diagnostics that describe one candidate (or accepted) state.

    ``heat`` is the heat content ``Q = integral T dOmega`` computed from the
    exact same vector as the temperature profile, so temperature and heat at a
    recorded time always correspond.
    """

    t: float
    dt: float
    n_dofs: int = 0
    t_min: float = float("nan")
    t_max: float = float("nan")
    heat: float = float("nan")
    heat_drift_rel: float = float("nan")
    boundary_max_abs: float = float("nan")
    coefficient_jump: float = float("nan")
    finite: bool = True
    solver_iterations: int = 0
    solver_converged: bool = True
    active_states: int = 0
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "t": self.t,
            "dt": self.dt,
            "n_dofs": self.n_dofs,
            "t_min": self.t_min,
            "t_max": self.t_max,
            "heat": self.heat,
            "heat_drift_rel": self.heat_drift_rel,
            "boundary_max_abs": self.boundary_max_abs,
            "coefficient_jump": self.coefficient_jump,
            "finite": self.finite,
            "solver_iterations": self.solver_iterations,
            "solver_converged": self.solver_converged,
            "active_states": self.active_states,
            "extra": self.extra,
        }


@dataclass
class StepEvent:
    """One observable happenstance: an initial point, a trial verdict, ..."""

    seq: int
    run_id: str
    kind: str
    attempt: int
    t_start: float
    dt: float
    t_end: float
    outcome: str = Outcome.PENDING.value
    reason: Optional[str] = None
    metrics: Optional[dict[str, Any]] = None
    solve_calls: int = 0
    wall_seconds: float = 0.0
    recorded_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": self.seq,
            "run_id": self.run_id,
            "kind": self.kind,
            "attempt": self.attempt,
            "t_start": self.t_start,
            "dt": self.dt,
            "t_end": self.t_end,
            "outcome": self.outcome,
            "reason": self.reason,
            "metrics": self.metrics,
            "solve_calls": self.solve_calls,
            "wall_seconds": self.wall_seconds,
        }


@dataclass
class TrajectoryPoint:
    """An accepted formal-trajectory sample at time ``t``.

    Only accepted trials produce points.  ``profile`` is the full temperature
    vector (when retained); ``heat`` and the extrema are computed from that
    same vector.
    """

    index: int
    run_id: str
    t: float
    dt: float
    attempt: int
    heat: float
    t_min: float
    t_max: float
    profile: Optional[list[float]] = None
    profile_key: Optional[str] = None
    event_seq: Optional[int] = None
    metrics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self, include_profile: bool = False) -> dict[str, Any]:
        data = {
            "index": self.index,
            "run_id": self.run_id,
            "t": self.t,
            "dt": self.dt,
            "attempt": self.attempt,
            "heat": self.heat,
            "t_min": self.t_min,
            "t_max": self.t_max,
            "profile_key": self.profile_key,
            "event_seq": self.event_seq,
            "metrics": self.metrics,
        }
        if include_profile and self.profile is not None:
            data["profile"] = self.profile
        return data


class TrialHandle:
    """Handle for one in-flight trial.

    The driver runs the solver on a private candidate vector while the handle
    is open, attaches :class:`CandidateMetrics`, and then calls either
    :meth:`accept` or :meth:`reject`.  The context manager guarantees the
    active-trial gauge is released exactly once.
    """

    def __init__(self, trace: "TrialTrace", t_start: float, dt: float,
                 attempt: int, target_t: Optional[float] = None):
        self._trace = trace
        self.t_start = float(t_start)
        self.dt = float(dt)
        self.t_end = float(target_t if target_t is not None else t_start + dt)
        self.attempt = int(attempt)
        self.metrics: Optional[CandidateMetrics] = None
        self.solve_calls = 0
        self._start_wall = time.perf_counter()
        self._finished = False
        self._event_seq: Optional[int] = None
        trace._enter_trial()

    def set_metrics(self, metrics: CandidateMetrics) -> None:
        self.metrics = metrics

    def add_solve_call(self, count: int = 1) -> None:
        self.solve_calls += int(count)
        self._trace.solve_calls += int(count)

    @property
    def wall_seconds(self) -> float:
        return time.perf_counter() - self._start_wall

    def accept(self, profile: Optional[Sequence[float]] = None,
               retain_profile: bool = True,
               profile_key: Optional[str] = None) -> TrajectoryPoint:
        if self._finished:
            raise RuntimeError("trial already finalized")
        self._finished = True
        trace = self._trace
        metrics = self.metrics or CandidateMetrics(t=self.t_end, dt=self.dt)
        metrics.t = self.t_end
        point = trace._append_accepted(self, metrics, profile, retain_profile,
                                       profile_key)
        trace._finish_trial()
        return point

    def reject(self, reason: str,
               metrics: Optional[CandidateMetrics] = None) -> StepEvent:
        if self._finished:
            raise RuntimeError("trial already finalized")
        self._finished = True
        trace = self._trace
        if metrics is not None:
            self.metrics = metrics
        metrics = self.metrics or CandidateMetrics(t=self.t_end, dt=self.dt)
        metrics.t = self.t_end
        event = trace._append_rejected(self, reason, metrics)
        trace._finish_trial()
        return event

    def __enter__(self) -> "TrialHandle":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if not self._finished:
            # A solver exception or a forgotten verdict must not leave the
            # active-state gauge elevated; record the failure as rejected.
            reason = f"trial did not reach a verdict: {exc_type.__name__ if exc_type else 'unknown'}"
            try:
                self.reject(reason)
            except Exception:
                self._trace._finish_trial()
        if exc is not None:
            # Do not swallow solver errors; the caller decides what to do.
            return None
        return None


class TrialTrace:
    """Event log + formal trajectory for one run of a time-dependent entry."""

    def __init__(self, run_id: str = "run",
                 retain_profiles: bool = True,
                 profile_stride: int = 1):
        self.run_id = run_id
        self.retain_profiles = retain_profiles
        self.profile_stride = max(1, int(profile_stride))
        self.events: list[StepEvent] = []
        self.trajectory: list[TrajectoryPoint] = []
        self.solve_calls = 0
        self.trial_count = 0
        self.accepted_count = 0
        self.rejected_count = 0
        self.peak_active_trials = 0
        self.active_trials = 0
        self.reject_reasons: dict[str, int] = {}
        self._seq = 0
        self._initial_heat: Optional[float] = None

    # -- construction -----------------------------------------------------

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def record_initial(self, t: float, heat: float,
                       profile: Optional[Sequence[float]] = None,
                       t_min: Optional[float] = None,
                       t_max: Optional[float] = None,
                       metrics: Optional[CandidateMetrics] = None) -> TrajectoryPoint:
        """Record the accepted initial state (always part of the trajectory)."""
        self._initial_heat = float(heat)
        if metrics is None:
            metrics = CandidateMetrics(t=float(t), dt=0.0, heat=float(heat),
                                      t_min=float("nan") if t_min is None else float(t_min),
                                      t_max=float("nan") if t_max is None else float(t_max),
                                      finite=True)
        else:
            metrics.t = float(t)
            metrics.heat = float(heat)
        prof = None
        key = None
        if profile is not None and self.retain_profiles:
            prof = [float(v) for v in profile]
            key = "profile_0000"
        event_seq = self._next_seq()
        point = TrajectoryPoint(
            index=0, run_id=self.run_id, t=float(t), dt=0.0, attempt=0,
            heat=float(heat),
            t_min=metrics.t_min, t_max=metrics.t_max,
            profile=prof, profile_key=key, event_seq=event_seq,
            metrics=metrics.to_dict())
        self.trajectory.append(point)
        self.events.append(StepEvent(
            seq=event_seq, run_id=self.run_id, kind=EventKind.INITIAL.value,
            attempt=0, t_start=float(t), dt=0.0, t_end=float(t),
            outcome=Outcome.ACCEPTED.value, metrics=metrics.to_dict(),
            solve_calls=0))
        return point

    @property
    def initial_heat(self) -> Optional[float]:
        """Heat content of the accepted initial state."""
        return self._initial_heat

    def info(self, message: str, **details: Any) -> StepEvent:
        event = StepEvent(
            seq=self._next_seq(), run_id=self.run_id, kind=EventKind.INFO.value,
            attempt=0, t_start=float(details.get("t", 0.0)),
            dt=float(details.get("dt", 0.0)),
            t_end=float(details.get("t_end", details.get("t", 0.0))),
            outcome=Outcome.PENDING.value, reason=message,
            metrics={k: _json_safe(v) for k, v in details.items()})
        self.events.append(event)
        return event

    def retry(self, t_start: float, old_dt: float, new_dt: float,
              attempt: int, reason: str) -> StepEvent:
        event = StepEvent(
            seq=self._next_seq(), run_id=self.run_id, kind=EventKind.RETRY.value,
            attempt=int(attempt), t_start=float(t_start), dt=float(new_dt),
            t_end=float(t_start + new_dt), outcome=Outcome.PENDING.value,
            reason=f"{reason}; shorten dt {old_dt:g} -> {new_dt:g}")
        self.events.append(event)
        return event

    def trial(self, t_start: float, dt: float, attempt: int = 1,
              target_t: Optional[float] = None) -> TrialHandle:
        self.trial_count += 1
        return TrialHandle(self, t_start=t_start, dt=dt, attempt=attempt,
                           target_t=target_t)

    def _enter_trial(self) -> None:
        self.active_trials += 1
        self.peak_active_trials = max(self.peak_active_trials, self.active_trials)

    def _finish_trial(self) -> None:
        self.active_trials = max(0, self.active_trials - 1)

    def _append_accepted(self, handle: TrialHandle,
                          metrics: CandidateMetrics,
                          profile: Optional[Sequence[float]],
                          retain_profile: bool,
                          profile_key: Optional[str]) -> TrajectoryPoint:
        self.accepted_count += 1
        index = len(self.trajectory)
        key = profile_key
        prof = None
        if profile is not None and retain_profile and self.retain_profiles and \
                (index % self.profile_stride == 0):
            prof = [float(v) for v in profile]
            key = key or f"profile_{index:04d}"
        event_seq = self._next_seq()
        point = TrajectoryPoint(
            index=index, run_id=self.run_id, t=handle.t_end, dt=handle.dt,
            attempt=handle.attempt, heat=metrics.heat,
            t_min=metrics.t_min, t_max=metrics.t_max,
            profile=prof, profile_key=key, event_seq=event_seq,
            metrics=metrics.to_dict())
        self.trajectory.append(point)
        self.events.append(StepEvent(
            seq=event_seq, run_id=self.run_id, kind=EventKind.ACCEPTED.value,
            attempt=handle.attempt, t_start=handle.t_start, dt=handle.dt,
            t_end=handle.t_end, outcome=Outcome.ACCEPTED.value,
            metrics=metrics.to_dict(), solve_calls=handle.solve_calls,
            wall_seconds=handle.wall_seconds))
        return point

    def _append_rejected(self, handle: TrialHandle, reason: str,
                         metrics: CandidateMetrics) -> StepEvent:
        self.rejected_count += 1
        self.reject_reasons[reason] = self.reject_reasons.get(reason, 0) + 1
        event = StepEvent(
            seq=self._next_seq(), run_id=self.run_id, kind=EventKind.REJECTED.value,
            attempt=handle.attempt, t_start=handle.t_start, dt=handle.dt,
            t_end=handle.t_end, outcome=Outcome.REJECTED.value, reason=reason,
            metrics=metrics.to_dict(), solve_calls=handle.solve_calls,
            wall_seconds=handle.wall_seconds)
        self.events.append(event)
        return event

    # -- queries ----------------------------------------------------------

    def accepted_times(self) -> list[float]:
        return [p.t for p in self.trajectory]

    def rejected_events(self) -> list[StepEvent]:
        return [e for e in self.events if e.kind == EventKind.REJECTED.value]

    def accepted_events(self) -> list[StepEvent]:
        return [e for e in self.events if e.kind == EventKind.ACCEPTED.value]

    def time_is_monotonic(self) -> bool:
        times = self.accepted_times()
        return all(b > a for a, b in zip(times, times[1:]))

    def duplicate_time_visits(self) -> list[dict[str, Any]]:
        """Times first reached by a rejected trial and later accepted.

        Each entry records the rejected trial event(s) targeting ``t`` and the
        unique accepted trajectory point at ``t``.  This is the observable
        evidence that the failed first visit was kept out of the formal
        trajectory while the shortened retry later reached the same time.
        """
        accepted_at: dict[float, TrajectoryPoint] = {}
        for point in self.trajectory:
            accepted_at[round(float(point.t), 12)] = point
        visits: list[dict[str, Any]] = []
        for event in self.rejected_events():
            key = round(float(event.t_end), 12)
            point = accepted_at.get(key)
            if point is not None:
                visits.append({
                    "t": float(event.t_end),
                    "rejected_seq": event.seq,
                    "rejected_dt": event.dt,
                    "rejected_reason": event.reason,
                    "accepted_index": point.index,
                    "accepted_attempt": point.attempt,
                    "accepted_heat": point.heat,
                })
        return visits

    def trajectory_excludes_rejected(self) -> bool:
        """The formal trajectory must contain no rejected trial.

        Each trajectory point is linked to the event that promoted it
        (initial or accepted).  A rejected trial only creates a rejected
        event and never a trajectory point, so checking the linkage is exact
        even when the same time is revisited by a later accepted grid step or
        when attempt counters restart per interval.
        """
        rejected_seqs = {event.seq for event in self.rejected_events()}
        return all(point.event_seq is not None
                   and point.event_seq not in rejected_seqs
                   for point in self.trajectory)

    def final_point(self) -> TrajectoryPoint:
        return self.trajectory[-1]

    def summary(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "trial_count": self.trial_count,
            "accepted_count": self.accepted_count,
            "rejected_count": self.rejected_count,
            "solve_calls": self.solve_calls,
            "peak_active_trials": self.peak_active_trials,
            "active_trials_now": self.active_trials,
            "reject_reasons": dict(self.reject_reasons),
            "accepted_times": self.accepted_times(),
            "monotonic_times": self.time_is_monotonic(),
            "trajectory_excludes_rejected": self.trajectory_excludes_rejected(),
            "duplicate_time_visits": self.duplicate_time_visits(),
            "initial_heat": self._initial_heat,
            "final_heat": self.final_point().heat if self.trajectory else None,
        }

    def to_dict(self, include_event_metrics: bool = True,
                include_profiles: bool = False) -> dict[str, Any]:
        return {
            "summary": self.summary(),
            "trajectory": [p.to_dict(include_profile=include_profiles)
                          for p in self.trajectory],
            "events": [e.to_dict() for e in self.events]
                      if include_event_metrics else
                      [{"seq": e.seq, "kind": e.kind, "outcome": e.outcome,
                        "t_start": e.t_start, "dt": e.dt, "t_end": e.t_end,
                        "attempt": e.attempt, "reason": e.reason}
                       for e in self.events],
        }

    def write_json(self, path: str | Path, include_profiles: bool = False) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as fh:
            json.dump(self.to_dict(include_profiles=include_profiles), fh,
                      indent=2, default=_json_default)
        return path


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    if hasattr(value, "tolist"):
        try:
            return value.tolist()
        except Exception:
            return float(value)
    if isinstance(value, (int, float, str, bool)) or value is None:
        return value
    return str(value)


def compare_profiles(reference: Sequence[float], candidate: Sequence[float]) -> dict[str, float]:
    """Relative L2 and max-abs differences between two equal-length profiles."""
    import math

    ref = [float(v) for v in reference]
    cand = [float(v) for v in candidate]
    if len(ref) != len(cand):
        raise ValueError(f"profile length mismatch: {len(ref)} != {len(cand)}")
    denom = math.sqrt(sum(v * v for v in ref))
    l2 = math.sqrt(sum((c - r) ** 2 for c, r in zip(cand, ref)))
    max_abs = max(abs(c - r) for c, r in zip(cand, ref)) if ref else 0.0
    return {
        "relative_l2": l2 / denom if denom > 0 else float("inf"),
        "absolute_l2": l2,
        "max_abs": max_abs,
        "relative_max": max_abs / max(abs(v) for v in ref) if ref else float("inf"),
    }
