"""Fast smoke checks for the serial MFEM pipeline (used inside the slow guest)."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from distance.geometry import LShapedGeometry, RectangleGeometry  # noqa: E402
from distance.memory import MemoryGuard  # noqa: E402
from distance.mfem_wrapper import DistanceSolver  # noqa: E402


def main() -> int:
    solver = DistanceSolver(order=1)

    report = solver.solve(LShapedGeometry(24, 24))
    assert report.boundary_max <= 1.0e-12
    assert report.interior_min >= 0.0
    for sample in report.samples:
        assert sample.value >= -1.0e-12
        tol = 2.5 * 1.0 / 24 if sample.probe.kind == "equidistant" else 1.0 / 24
        assert sample.absolute_error <= tol, sample
    solver.release()
    assert solver.live_native_holders() == 0

    for order in (1, 2, 3):
        solver.order = order
        rect_report = solver.solve(RectangleGeometry(16, 12))
        assert rect_report.boundary_max <= 1.0e-12
        assert abs(solver.sample((0.0, 1.0))) <= 1.0e-12
        solver.release()
        assert solver.live_native_holders() == 0

    with MemoryGuard(solver) as guard:
        solver.solve(RectangleGeometry(24, 24))
        guard.record("coarse")
        solver.release()
        guard.record("after-coarse-release")
        solver.solve(RectangleGeometry(32, 32))
        guard.record("fine")
        solver.release()
        guard.record("after-fine-release")
    verdict = guard.verify_repeat_runs()
    assert verdict["passed"], verdict

    base = LShapedGeometry(24, 24)
    shifted = base.translated(2.5, 4.0)
    base_report = solver.solve(base)
    solver.release()
    shifted_report = solver.solve(shifted)
    np.testing.assert_allclose(
        [s.value for s in base_report.samples],
        [s.value for s in shifted_report.samples],
        atol=1.0e-10,
    )
    solver.release()
    print("quick MFEM checks passed:", verdict)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
