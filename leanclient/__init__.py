import logging

from .base_client import LSPProtocolError
from .utils import DocumentContentChange, SemanticTokenProcessor
from .single_file_client import SingleFileClient
from .client import LeanLSPClient
from .pool import LeanClientPool
from .file_manager import DiagnosticsResult
from .pairing import (
    PairingConclusion,
    PairingKernel,
    PairingReport,
    batch_pairing,
    boundary_aligned_at,
    boundaries_aligned,
    build_report,
    compare_readings,
    dropped_in_segment,
    first_mismatch_segment,
    prefix_length,
    segment_pairing,
)

__all__ = [
    "DiagnosticsResult",
    "DocumentContentChange",
    "PairingConclusion",
    "PairingKernel",
    "PairingReport",
    "SemanticTokenProcessor",
    "SingleFileClient",
    "LeanLSPClient",
    "LeanClientPool",
    "LSPProtocolError",
    "batch_pairing",
    "boundary_aligned_at",
    "boundaries_aligned",
    "build_report",
    "compare_readings",
    "dropped_in_segment",
    "first_mismatch_segment",
    "prefix_length",
    "segment_pairing",
]

# Configure default logging (users can override)
logging.getLogger(__name__).addHandler(logging.NullHandler())
