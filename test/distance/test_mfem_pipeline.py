"""End-to-end PyMFEM serial pipeline tests (skipped without native bindings)."""

from __future__ import annotations

import numpy as np
import pytest

from distance.geometry import LShapedGeometry, RectangleGeometry
from distance.memory import MemoryGuard
from distance.mfem_wrapper import DistanceSolver


pytestmark = pytest.mark.mfem


def test_mfem_grid_function_is_continuous_and_nonnegative(mfem_available):
    geometry = LShapedGeometry(24, 24)
    solver = DistanceSolver(order=1)
    report = solver.solve(geometry)
    assert report.boundary_max <= 1.0e-12
    assert report.interior_min >= 0.0
    for sample in report.samples:
        assert sample.value >= -1.0e-12
        # Axis-aligned probes are near-exact; equidistant diagonal probes see
        # the first-order Godunov diffusion, bounded by a few cell sizes.
        tolerance = 2.5 * geometry.dx if sample.probe.kind == "equidistant" else geometry.dx
        assert sample.absolute_error <= tolerance
    solver.release()


@pytest.mark.parametrize("order", [1, 2, 3])
def test_order_variations_keep_boundary_and_release_state(mfem_available, order):
    geometry = RectangleGeometry(16, 12)
    solver = DistanceSolver(order=order)
    report = solver.solve(geometry)
    assert report.order == order
    assert report.boundary_max <= 1.0e-12
    assert solver.sample((0.0, 1.0)) == pytest.approx(0.0, abs=1.0e-12)
    assert solver.sample((0.5, 1.0)) == pytest.approx(0.5, abs=2.0e-2)
    solver.release()
    assert solver.live_native_holders() == 0


def test_repeated_resolutions_do_not_keep_large_vectors(mfem_available):
    solver = DistanceSolver(order=2)
    with MemoryGuard(solver) as guard:
        coarse = solver.solve(RectangleGeometry(40, 40))
        guard.record("coarse")
        solver.release()
        guard.record("after-coarse-release")
        fine = solver.solve(RectangleGeometry(80, 80))
        guard.record("fine")
        assert fine.resolution == (80, 80)
        solver.release()
        guard.record("after-fine-release")
    verdict = guard.verify_repeat_runs()
    assert verdict["passed"], verdict


def test_degenerate_geometry_fails_before_native_allocation(mfem_available):
    solver = DistanceSolver()
    with pytest.raises(Exception):
        solver.solve(RectangleGeometry(1, 1))
    assert solver.grid_function is None
    solver.release()


def test_translation_keeps_relative_probes_and_ridge_location(mfem_available):
    base = LShapedGeometry(32, 32)
    shifted = base.translated(2.5, 4.0)
    solver = DistanceSolver(order=1)
    base_report = solver.solve(base)
    base_values = [sample.value for sample in base_report.samples]
    solver.release()

    shifted_report = solver.solve(shifted)
    shifted_values = [sample.value for sample in shifted_report.samples]
    np.testing.assert_allclose(base_values, shifted_values, atol=1.0e-10)
    for base_sample, shifted_sample in zip(base_report.samples, shifted_report.samples):
        assert base_sample.probe.name == shifted_sample.probe.name
        assert base_sample.absolute_error == pytest.approx(
            shifted_sample.absolute_error, abs=1.0e-10
        )
    solver.release()


def test_deeply_exterior_probe_is_rejected(mfem_available):
    solver = DistanceSolver()
    solver.solve(LShapedGeometry(20, 20))
    # Well inside the removed upper-right quadrant, with no active neighbour.
    with pytest.raises(ValueError):
        solver.sample((0.95, 0.95))
    solver.release()
