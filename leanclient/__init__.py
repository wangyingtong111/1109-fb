import logging

from .base_client import LSPProtocolError
from .utils import DocumentContentChange, SemanticTokenProcessor
from .single_file_client import SingleFileClient
from .client import LeanLSPClient
from .pool import LeanClientPool
from .file_manager import DiagnosticsResult
from .context_feasibility import (
    ConflictCertificate,
    ContextFeasibilityReport,
    IndividualCheck,
    KernelReceipt,
    Premise,
    RemovalRecheck,
    VariableSpec,
    WitnessCertificate,
    canonical_number_bound_report,
    check_context_feasibility,
    check_individual_premises,
    classify_editor_handoff,
    verify_lean_source,
)

__all__ = [
    "DiagnosticsResult",
    "DocumentContentChange",
    "SemanticTokenProcessor",
    "SingleFileClient",
    "LeanLSPClient",
    "LeanClientPool",
    "LSPProtocolError",
    "ContextFeasibilityReport",
    "ConflictCertificate",
    "WitnessCertificate",
    "RemovalRecheck",
    "IndividualCheck",
    "KernelReceipt",
    "Premise",
    "VariableSpec",
    "check_context_feasibility",
    "check_individual_premises",
    "classify_editor_handoff",
    "canonical_number_bound_report",
    "verify_lean_source",
]

# Configure default logging (users can override)
logging.getLogger(__name__).addHandler(logging.NullHandler())
