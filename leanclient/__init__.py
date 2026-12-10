import logging

from .base_client import LSPProtocolError
from .utils import DocumentContentChange, SemanticTokenProcessor
from .single_file_client import SingleFileClient
from .client import LeanLSPClient
from .pool import LeanClientPool
from .file_manager import DiagnosticsResult
from .grouping_course import (
    BatchReport,
    CourseConclusion,
    DeclarationRegistry,
    GroupingCourse,
    GroupingResult,
    batch_evaluate,
    evaluate_grouping,
    run_course,
)

__all__ = [
    "DiagnosticsResult",
    "DocumentContentChange",
    "SemanticTokenProcessor",
    "SingleFileClient",
    "LeanLSPClient",
    "LeanClientPool",
    "LSPProtocolError",
    "BatchReport",
    "CourseConclusion",
    "DeclarationRegistry",
    "GroupingCourse",
    "GroupingResult",
    "batch_evaluate",
    "evaluate_grouping",
    "run_course",
]

# Configure default logging (users can override)
logging.getLogger(__name__).addHandler(logging.NullHandler())
