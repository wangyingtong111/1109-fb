"""Adaptive coarse-construction reuse for repeated steady-state thermal solves.

This package implements the workflow described in question 74923:

* a time-dependent heat-diffusion model whose material coefficients are
  updated round by round, with a narrow gate segment that crosses from
  conducting to near-insulating through a sharp threshold law;
* an optional reuse path that keeps the constructed PyAMG hierarchy
  (aggregation / prolongation structure) and only refreshes the level
  operators by Galerkin projection;
* an externally visible per-round decision ledger (``reuse_confirmed`` vs
  ``rebuild_after_connectivity_confirmation`` vs ``rejected``);
* round archival and independent re-check from the stored round data;
* a second-initial-value trial on the identical discrete system;
* a bounded 100+ round memory policy and a native AddressSanitizer lifecycle
  probe.

The quantitative acceptance gates are exercised by
``tests/test_thermal_reuse.py`` and produced as evidence by
``run_thermal_demo.py all``.
"""

import os as _os

# Keep BLAS/OpenMP single-threaded so construction timings and residual
# histories are deterministic across machines.  Must be set before numpy
# (and its BLAS backend) is imported.
for _var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
             "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    _os.environ.setdefault(_var, "1")

from .model import (  # noqa: E402
    CONNECTIVITY_K_THRESHOLD,
    InvalidCoefficientError,
    RoundParams,
    ThermalGridModel,
    gate_conductivity,
    key_heat_flux,
    matrix_fingerprint,
)
from .registry import RoundRecord, RoundRegistry  # noqa: E402
from .hierarchy import (  # noqa: E402
    build_fresh_hierarchy,
    probe_reuse,
    refresh_reused_hierarchy,
    solve_with_hierarchy,
)
from .workflow import ThermalReuseWorkflow, canonical_sequence  # noqa: E402

__all__ = [
    "CONNECTIVITY_K_THRESHOLD",
    "InvalidCoefficientError",
    "RoundParams",
    "ThermalGridModel",
    "gate_conductivity",
    "key_heat_flux",
    "matrix_fingerprint",
    "RoundRecord",
    "RoundRegistry",
    "build_fresh_hierarchy",
    "probe_reuse",
    "refresh_reused_hierarchy",
    "solve_with_hierarchy",
    "ThermalReuseWorkflow",
    "canonical_sequence",
]

__version__ = "1.0.0"
