"""Shared fixtures and import guards for the boundary-distance tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from distance.geometry import LShapedGeometry, RectangleGeometry, make_geometry  # noqa: E402
from distance.solver import SolverBudgetError, fast_sweeping_distance  # noqa: E402


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "mfem: tests requiring the serial PyMFEM bindings")
    config.addinivalue_line("markers", "native: tests building the C++ ASan mini-app")


@pytest.fixture(scope="session")
def mfem_available() -> bool:
    try:
        import mfem.ser  # noqa: F401
    except Exception:  # pragma: no cover - depends on the guest runtime
        pytest.skip("serial mfem bindings are not available in this environment")
    return True


@pytest.fixture
def coarse_fine_lshape():
    return LShapedGeometry(20, 20), LShapedGeometry(40, 40)


@pytest.fixture
def coarse_fine_rectangle():
    return RectangleGeometry(20, 20), RectangleGeometry(40, 40)


@pytest.fixture
def expected_converged():
    def _run(geometry):
        return fast_sweeping_distance(geometry)

    return _run
