import logging

from .base_client import LSPProtocolError
from .utils import DocumentContentChange, SemanticTokenProcessor
from .single_file_client import SingleFileClient
from .client import LeanLSPClient
from .pool import LeanClientPool
from .file_manager import DiagnosticsResult
from .scheduler import (
    BoundaryVerdict,
    CommonBoundaryResult,
    DevicePlan,
    PlanApplicability,
    TwoPlanScheduler,
    common_period,
    earliest_common_boundary,
)

__all__ = [
    "DiagnosticsResult",
    "DocumentContentChange",
    "SemanticTokenProcessor",
    "SingleFileClient",
    "LeanLSPClient",
    "LeanClientPool",
    "LSPProtocolError",
    "DevicePlan",
    "PlanApplicability",
    "BoundaryVerdict",
    "CommonBoundaryResult",
    "TwoPlanScheduler",
    "common_period",
    "earliest_common_boundary",
]

# Configure default logging (users can override)
logging.getLogger(__name__).addHandler(logging.NullHandler())
