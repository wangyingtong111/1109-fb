import logging

from .base_client import LSPProtocolError
from .utils import DocumentContentChange, SemanticTokenProcessor
from .single_file_client import SingleFileClient
from .client import LeanLSPClient
from .hints import (
    SIMP_ONLY_RE,
    HintCheck,
    HintOptions,
    HintResult,
    HintSearch,
    HintSearchOutcome,
    MinimalHintResult,
    SearchOutcome,
    bounded_minimal_search,
    dependency_closure,
    extract_current_namespace,
    extract_goal_hypotheses,
    extract_local_declarations,
    extract_local_declarations_with_lines,
    fact_is_allowed,
    find_min_hint,
    find_minimal_facts,
    find_hint,
    minimal_hint,
    minimum_hint,
    parse_simp_facts,
    render_simp_hint,
    search_minimal_hint,
)
from .pool import LeanClientPool
from .file_manager import DiagnosticsResult

__all__ = [
    "DiagnosticsResult",
    "DocumentContentChange",
    "HintCheck",
    "HintOptions",
    "HintResult",
    "HintSearch",
    "HintSearchOutcome",
    "MinimalHintResult",
    "SearchOutcome",
    "SIMP_ONLY_RE",
    "SemanticTokenProcessor",
    "SingleFileClient",
    "LeanLSPClient",
    "LeanClientPool",
    "LSPProtocolError",
    "bounded_minimal_search",
    "dependency_closure",
    "extract_current_namespace",
    "extract_goal_hypotheses",
    "extract_local_declarations",
    "extract_local_declarations_with_lines",
    "fact_is_allowed",
    "find_min_hint",
    "find_minimal_facts",
    "find_hint",
    "minimal_hint",
    "minimum_hint",
    "parse_simp_facts",
    "render_simp_hint",
    "search_minimal_hint",
]

# Configure default logging (users can override)
logging.getLogger(__name__).addHandler(logging.NullHandler())
