"""calibdiag - calibration-table identity diagnostics.

The package answers one question for a QEMU run against a local ELF image:

*which calibration table did this run actually read, at what runtime
address, and which sample points have been obtained from it?*

It deliberately keeps two kinds of evidence separate:

``static``
    Objects that exist in the ELF image (candidate tables). They are known
    from the file alone and say nothing about whether a run touched them.
``runtime``
    Objects that the run was actually observed reading. Membership here is
    decided by concrete load addresses seen in the access trace, never by
    symbol names or by a shared leading check value.

The public surface is intentionally small:

* :func:`calibdiag.identity.read_image_identity`
* :func:`calibdiag.static.catalog_candidates`
* :func:`calibdiag.resolve.resolve_run`
* :func:`calibdiag.report.serialize_report`
"""

from __future__ import annotations

#: Number of observation points a single run may record. Beyond this, points
#: are dropped and counted as overflow instead of growing the window.
MAX_OBSERVATION_POINTS = 80

#: Upper bound (bytes) for the combined, serialized record of the 80 points.
TOTAL_BUDGET_BYTES = 1 * 1024 * 1024  # 1 MiB

#: Evidence states. A static candidate that is never read never becomes a
#: runtime object.
EVIDENCE_STATIC = "static"
EVIDENCE_RUNTIME = "runtime"

#: Per-point observation states.
POINT_OBSERVED = "observed"
POINT_UNKNOWN = "unknown"

__all__ = [
    "MAX_OBSERVATION_POINTS",
    "TOTAL_BUDGET_BYTES",
    "EVIDENCE_STATIC",
    "EVIDENCE_RUNTIME",
    "POINT_OBSERVED",
    "POINT_UNKNOWN",
]
