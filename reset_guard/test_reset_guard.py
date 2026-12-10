"""Pytest entry point for the reset_guard verification campaign.

Runs the standalone runner with a small seed set.  The runner only depends on
the Python standard library and the OSS CAD Suite binaries discovered from
``OSS_CAD_ROOT``, the bundled toolchain mirrors, or ``PATH``.
"""
from __future__ import annotations

import pathlib
import subprocess
import sys

RUNNER = pathlib.Path(__file__).resolve().parent / "run_checks.py"


def test_reset_guard_campaign() -> None:
    proc = subprocess.run(
        [sys.executable, str(RUNNER), "--seeds", "1,2", "--skip-formal"],
        capture_output=True,
        text=True,
        timeout=900,
    )
    print(proc.stdout)
    print(proc.stderr, file=sys.stderr)
    assert proc.returncode == 0, "reset_guard verification campaign failed"
    assert "ALL REQUIRED CHECKS PASSED" in proc.stdout
