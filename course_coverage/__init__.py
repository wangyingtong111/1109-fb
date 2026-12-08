"""Course coverage annotation for Coq documents.

Public entry points:

* :func:`analyze_source` / :func:`analyze_file` produce the coverage report;
* :class:`Limits` caps requests, parsing and subprocess resources;
* :class:`AnnotationService` / :func:`create_server` expose a bounded HTTP API;
* ``python -m course_coverage demo`` runs the full self-checking scenario.
"""

from __future__ import annotations

from .analyzer import analyze_file, analyze_source, write_report
from .cache import PrefixCache, prefix_key
from .coq_runner import CoqChecker, find_coqc, parse_compute_results, parse_diagnostics
from .model import (
    CHECKED,
    ERROR,
    NOT_ACCESSED,
    UNKNOWN,
    SCHEMA_VERSION,
    CoverageLimitError,
    CoverageError,
    CoqCheckerUnavailable,
    Limits,
    CheckOutcome,
)
from .scanner import Document, scan_document
from .service import AnnotationService, create_server, serve

__version__ = "1.0.0"

__all__ = [
    "__version__",
    "analyze_source",
    "analyze_file",
    "write_report",
    "scan_document",
    "Document",
    "PrefixCache",
    "prefix_key",
    "CoqChecker",
    "find_coqc",
    "parse_diagnostics",
    "parse_compute_results",
    "AnnotationService",
    "create_server",
    "serve",
    "Limits",
    "CheckOutcome",
    "CoverageError",
    "CoverageLimitError",
    "CoqCheckerUnavailable",
    "CHECKED",
    "ERROR",
    "NOT_ACCESSED",
    "UNKNOWN",
    "SCHEMA_VERSION",
]
