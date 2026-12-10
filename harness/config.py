"""Configuration for the LeanInteract calibration harness.

Points LeanInteract at the prebuilt local REPL and the local Lean project so
that everything runs fully offline (no network access required).
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

# Make the vendored LeanInteract package importable.
sys.path.insert(0, str(REPO_ROOT / "src"))

# Prebuilt local REPL distribution (contains .lake/build/bin/repl).
LOCAL_REPL = Path(r"E:\GSB\lowlevel-formal-20261209\tools\lean-interact-repl")

# The Lean project holding the formalization and proofs.
LEAN_PROJECT = REPO_ROOT / "calibration"

# Exercise performance/evidence requirements.
BATCH_SIZE = 200
TIME_BUDGET_SECONDS = 15.0
EVIDENCE_LIMIT_BYTES = 16 * 1024 * 1024  # 16 MiB


def make_config(verbose: bool = False):
    """Build a LeanREPLConfig bound to the local project and prebuilt REPL."""
    from lean_interact import LeanREPLConfig, LocalProject

    project = LocalProject(
        directory=LEAN_PROJECT,
        lake_path="lake",
        auto_build=False,
    )
    return LeanREPLConfig(
        project=project,
        local_repl_path=LOCAL_REPL,
        lake_path="lake",
        build_repl=False,
        verbose=verbose,
    )
