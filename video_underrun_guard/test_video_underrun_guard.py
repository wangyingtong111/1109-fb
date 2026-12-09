"""Pytest entry point for the standalone video underrun guard verification."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


HERE = Path(__file__).resolve().parent


def test_full_verification_passes() -> None:
    result = subprocess.run(
        [sys.executable, str(HERE / "run_verification.py")],
        cwd=HERE,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, (
        f"video underrun verification failed\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )
    assert "PASS: video_underrun_guard waveform and statistics checks" in result.stdout
    assert '"latch_cells": 0' in result.stdout
    assert '"memory_cells": 0' in result.stdout

