"""Shared constants and data types for the course coverage annotator.

The coverage vocabulary is intentionally small and maps directly to what
the Coq kernel run actually did during *this* annotation request:

* ``CHECKED``       -- the command/declaration was reached and Coq accepted it;
* ``ERROR``          -- the command was reached and Coq reported an error at it;
* ``NOT_ACCESSED``   -- the interval was never sent to the kernel in this run
                        (either because batch checking stopped at an earlier
                        error, or because the query window ended earlier);
* ``UNKNOWN``        -- the checker itself failed in a way that prevents
                        attributing coverage (for example coqc is missing).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


SCHEMA_VERSION = "course-coverage/1"
PACKAGE_NAME = "course_coverage"

CHECKED = "checked"
ERROR = "error"
NOT_ACCESSED = "not_accessed"
UNKNOWN = "unknown"

STATUS_VALUES = (CHECKED, ERROR, NOT_ACCESSED, UNKNOWN)


class CoverageError(RuntimeError):
    """Base class for annotation failures."""


class CoverageLimitError(CoverageError):
    """A request exceeded one of the bounded-service resource limits."""


class CoqCheckerUnavailable(CoverageError):
    """No usable ``coqc`` executable could be located."""


@dataclass(frozen=True)
class Limits:
    """Resource bounds for one annotation request.

    The defaults are deliberately small for the short course documents this
    tool targets.  Every bound is enforced while parsing the request, while
    running the subprocess, or while collecting its output.
    """

    max_source_bytes: int = 2_000_000
    max_commands: int = 5_000
    timeout_seconds: float = 30.0
    max_output_bytes: int = 262_144
    max_request_bytes: int = 1_000_000

    def clamped_for_service(self, request_limits: Optional[dict[str, Any]]) -> "Limits":
        """Build a request's limits, never letting a request raise a bound."""
        if not request_limits:
            return self
        values = dict(
            max_source_bytes=self.max_source_bytes,
            max_commands=self.max_commands,
            timeout_seconds=self.timeout_seconds,
            max_output_bytes=self.max_output_bytes,
            max_request_bytes=self.max_request_bytes,
        )
        for key in values:
            if key in request_limits and request_limits[key] is not None:
                try:
                    requested = float(request_limits[key]) if key.endswith("seconds") else int(request_limits[key])
                except (TypeError, ValueError):
                    continue
                if requested > 0:
                    values[key] = min(values[key], requested)
        return Limits(**values)


@dataclass
class Diagnostic:
    """One parsed Coq diagnostic (error or warning)."""

    level: str
    message: str
    line: Optional[int] = None
    col_start: Optional[int] = None
    col_end: Optional[int] = None
    file: Optional[str] = None
    raw: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "line": self.line,
            "column_start": self.col_start,
            "column_end": self.col_end,
            "file": self.file,
            "message": self.message,
        }


@dataclass
class ComputeResult:
    """A parsed ``Compute``/``Eval`` result from coqc stdout."""

    value: str
    type: Optional[str]
    text: str

    def to_dict(self) -> dict[str, Any]:
        return {"value": self.value, "type": self.type, "result": self.text}


@dataclass
class CheckOutcome:
    """Everything the bounded coqc run produced for one prefix."""

    returncode: Optional[int]
    stdout: str
    stderr: str
    timed_out: bool = False
    truncated: bool = False
    duration_seconds: float = 0.0
    coqc_path: str = ""
    coqc_version: Optional[str] = None
    diagnostics: list[Diagnostic] = field(default_factory=list)
    compute_results: list[ComputeResult] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "returncode": self.returncode,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "timed_out": self.timed_out,
            "truncated": self.truncated,
            "duration_seconds": self.duration_seconds,
            "coqc_path": self.coqc_path,
            "coqc_version": self.coqc_version,
            "diagnostics": [d.to_dict() for d in self.diagnostics],
            "compute_results": [c.to_dict() for c in self.compute_results],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CheckOutcome":
        return cls(
            returncode=data.get("returncode"),
            stdout=data.get("stdout", ""),
            stderr=data.get("stderr", ""),
            timed_out=bool(data.get("timed_out", False)),
            truncated=bool(data.get("truncated", False)),
            duration_seconds=float(data.get("duration_seconds", 0.0)),
            coqc_path=data.get("coqc_path", ""),
            coqc_version=data.get("coqc_version"),
            diagnostics=[
                Diagnostic(
                    level=d.get("level", "error"),
                    message=d.get("message", ""),
                    line=d.get("line"),
                    col_start=d.get("column_start"),
                    col_end=d.get("column_end"),
                    file=d.get("file"),
                    raw=d.get("raw", ""),
                )
                for d in data.get("diagnostics", [])
            ],
            compute_results=[
                ComputeResult(
                    value=c.get("value", ""),
                    type=c.get("type"),
                    text=c.get("result", c.get("text", "")),
                )
                for c in data.get("compute_results", [])
            ],
        )
