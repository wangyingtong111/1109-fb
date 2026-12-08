"""Native ASan three-phase test for the C++ sweep mirror."""

from __future__ import annotations

import shutil

import pytest

from distance.native.run_asan import run_asan


pytestmark = pytest.mark.native


def test_compiler_available():
    assert shutil.which("clang++") or shutil.which("g++") or shutil.which("cmake")


def test_three_phase_solve_readback_release_under_asan():
    records = run_asan(cases=((8, 8, "rect"), (10, 10, "lshape")))
    assert len(records) == 2
    for record in records:
        assert record["returncode"] == 0
        assert record["output_exists"]
        assert "phase 1" in record["stdout"]
        assert "phase 2" in record["stdout"]
        assert "phase 3" in record["stdout"]
        assert "runtime error" not in record["stderr"]
        assert "ERROR: AddressSanitizer" not in record["stderr"]
