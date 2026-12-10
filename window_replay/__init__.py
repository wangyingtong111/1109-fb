"""Position-aware window replay client and evidence generator.

The canonical mathematical semantics and universal continuity proofs live
in ``formal/WindowReplay.lean``.  This package provides the runnable Python
client, trace verification, Lean kernel bridge, and compact replay evidence.
"""

from .evidence import (
    EvidenceSummary,
    check_evidence_file,
    generate_evidence_files,
    read_evidence,
)
from .lean_bridge import KernelReceipt, LeanKernelVerifier, find_lean_executable
from .model import InvalidReadRequest, ReadRequest, StopReason, WindowReport
from .reader import ProgressSession, WindowReader, read_window, replay_widths
from .verify import TraceVerification, verify_trace

__version__ = "0.1.0"

__all__ = [
    "EvidenceSummary",
    "InvalidReadRequest",
    "KernelReceipt",
    "LeanKernelVerifier",
    "ProgressSession",
    "ReadRequest",
    "StopReason",
    "TraceVerification",
    "WindowReader",
    "WindowReport",
    "check_evidence_file",
    "find_lean_executable",
    "generate_evidence_files",
    "read_evidence",
    "read_window",
    "replay_widths",
    "verify_trace",
]
