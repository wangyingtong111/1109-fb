import logging

from .base_client import LSPProtocolError
from .utils import DocumentContentChange, SemanticTokenProcessor
from .single_file_client import SingleFileClient
from .client import LeanLSPClient
from .pool import LeanClientPool
from .file_manager import DiagnosticsResult
from .practice import (
    DeclarationStatus,
    DiagnosticReport,
    MeasurementKernel,
    PracticeKernel,
    PracticeKernelError,
    PracticePage,
    ResultDict,
    SegmentStatus,
    UnknownBoundReference,
    compare_exact,
    evaluate,
    evaluate_declaration,
    evaluate_document,
    evaluate_group,
    evaluate_segment,
    exact_number,
    run_batch,
    process_queries,
)

__all__ = [
    "DiagnosticsResult",
    "DocumentContentChange",
    "SemanticTokenProcessor",
    "SingleFileClient",
    "LeanLSPClient",
    "LeanClientPool",
    "LSPProtocolError",
    "MeasurementKernel",
    "PracticeKernel",
    "PracticePage",
    "PracticeKernelError",
    "UnknownBoundReference",
    "ResultDict",
    "DiagnosticReport",
    "SegmentStatus",
    "DeclarationStatus",
    "evaluate",
    "evaluate_segment",
    "evaluate_group",
    "evaluate_document",
    "evaluate_declaration",
    "run_batch",
    "exact_number",
    "compare_exact",
    "process_queries",
]

# Configure default logging (users can override)
logging.getLogger(__name__).addHandler(logging.NullHandler())
