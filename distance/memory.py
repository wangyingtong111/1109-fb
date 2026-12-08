"""Memory discipline across the Python/SWIG and MFEM C++ boundary.

The distance solver allocates sizeable native vectors for every resolution.
Repeating two resolutions back-to-back must not leave the previous large
vectors resident.  Three independent observations are combined:

1. weak references to the tracked native holders must die after
   :meth:`DistanceSolver.release`;
2. :mod:`tracemalloc` must show no Python-side growth between repeat runs;
3. process RSS must return to (within tolerance) the pre-run level.
"""

from __future__ import annotations

from dataclasses import dataclass
import gc
import os
import tracemalloc

try:
    import psutil
except ImportError:  # minimal guest runtimes may only expose /proc
    psutil = None


@dataclass
class MemoryObservation:
    label: str
    rss_bytes: int
    python_current: int
    python_peak: int
    live_holders: int


def process_rss_bytes() -> int:
    if psutil is not None:
        return int(psutil.Process(os.getpid()).memory_info().rss)
    # Linux fallback: VmRSS is reported in kilobytes.
    with open("/proc/self/status", encoding="ascii") as handle:
        for line in handle:
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
    raise RuntimeError("cannot determine process RSS without psutil or /proc")


class MemoryGuard:
    """Context manager collecting repeat-run memory evidence."""

    def __init__(self, solver, rss_tolerance_bytes: int = 8 * 1024 * 1024):
        self.solver = solver
        self.rss_tolerance_bytes = int(rss_tolerance_bytes)
        self.observations: list[MemoryObservation] = []
        self._started_here = False

    def __enter__(self) -> "MemoryGuard":
        gc.collect()
        if not tracemalloc.is_tracing():
            tracemalloc.start()
            self._started_here = True
        tracemalloc.reset_peak()
        return self

    def __exit__(self, *exc) -> None:
        self.solver.release()
        gc.collect()
        if self._started_here:
            tracemalloc.stop()

    def record(self, label: str) -> MemoryObservation:
        gc.collect()
        current, peak = tracemalloc.get_traced_memory()
        observation = MemoryObservation(
            label=label,
            rss_bytes=process_rss_bytes(),
            python_current=int(current),
            python_peak=int(peak),
            live_holders=self.solver.live_native_holders(),
        )
        self.observations.append(observation)
        return observation

    def verify_repeat_runs(self) -> dict:
        """Assert the second resolution leaves no residue of the first.

        Observations recorded while a solve is live naturally hold native
        objects; the binding requirement is that every post-release
        observation shows zero tracked holders and the footprint does not grow.
        """

        if len(self.observations) < 2:
            raise RuntimeError("record at least two runs before verifying")
        first, second = self.observations[0], self.observations[-1]
        rss_growth = second.rss_bytes - first.rss_bytes
        python_growth = second.python_current - first.python_current
        released_observations = [
            obs for obs in self.observations if "release" in obs.label
        ]
        holders_ok = bool(released_observations) and all(
            obs.live_holders == 0 for obs in released_observations
        )
        rss_ok = rss_growth <= self.rss_tolerance_bytes
        # tracemalloc only sees Python allocations; allow a small allocator slack.
        python_ok = python_growth <= 2 * 1024 * 1024
        return {
            "rss_growth_bytes": int(rss_growth),
            "python_growth_bytes": int(python_growth),
            "holders_released": holders_ok,
            "rss_within_tolerance": rss_ok,
            "python_within_tolerance": python_ok,
            "passed": bool(holders_ok and rss_ok and python_ok),
            "observations": [obs.__dict__ for obs in self.observations],
        }
