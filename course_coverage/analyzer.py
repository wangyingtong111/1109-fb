"""Coverage analysis for one Coq document request.

The analyzer parses the whole document cheaply to obtain accurate spans,
but only sends the exact prefix needed for the requested declarations or
line window to coqc.  Coq batch compilation stops at the first error, so
the run's diagnostics plus the scanned spans give an exact, honest
coverage map for *this* request:

* groups before the first error group are ``checked``;
* the error group is ``error``;
* groups after it inside the compiled prefix are ``not_accessed`` with
  reason ``after_error_stop``;
* groups beyond the compiled window are ``not_accessed`` with reason
  ``beyond_query_window``.

No verdict is ever looked up by declaration name from a previous document
version: the only cache stores raw coqc outcomes keyed by exact prefix
bytes and compiler version.
"""

from __future__ import annotations

import hashlib
import platform
import sys
from pathlib import Path
from typing import Any, Optional, Sequence

from .cache import PrefixCache
from .coq_runner import CoqChecker
from .model import (
    CHECKED,
    ERROR,
    NOT_ACCESSED,
    UNKNOWN,
    SCHEMA_VERSION,
    CoverageLimitError,
    Limits,
    CheckOutcome,
)
from .scanner import CommandGroup, Document, scan_document


_builtin_range = range


def parse_range_value(value: Any) -> Optional[tuple[int, int]]:
    """Normalize a line range as ``(start_line, end_line)`` (1-based)."""
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if ":" in text:
            left, right = text.split(":", 1)
        elif "-" in text:
            left, right = text.split("-", 1)
        else:
            line = int(text)
            return line, line
        start, end = int(left), int(right)
    elif isinstance(value, (tuple, list)) and len(value) == 2:
        start, end = int(value[0]), int(value[1])
    elif isinstance(value, dict):
        start, end = int(value["start"]), int(value["end"])
    else:
        raise CoverageLimitError(f"Unsupported range value: {value!r}")
    if start < 1 or end < start:
        raise CoverageLimitError(f"Invalid line range: {start}-{end}")
    return start, end


def _source_sha256(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _resolve_targets(doc: Document, targets: Sequence[str]) -> list[dict]:
    resolved: list[dict] = []
    for query in targets:
        matches = doc.find_declarations(query)
        if not matches:
            resolved.append({"query": query, "status": "not_found", "matches": []})
            continue
        entries = []
        for group in matches:
            entries.append(
                {
                    "query": query,
                    "name": group.name,
                    "qualified_name": group.qualified_name,
                    "module": group.module,
                    "index": group.index,
                    "kind": group.kind,
                    "start_line": group.start_line,
                    "end_line": group.end_line,
                    "status": UNKNOWN,
                    "coverage_reason": None,
                    "execution_result": None,
                    "matches": [],
                }
            )
        resolved.append({"query": query, "matches": entries})
    return resolved


def _plan_window(
    doc: Document,
    targets: Sequence[str],
    line_range: Optional[tuple[int, int]],
) -> tuple[int, set[int], list[dict]]:
    """Return ``(cut_group_index, wanted_indices, resolved_targets)``.

    The cut is the LAST group that must be present in the compiled prefix.
    An explicit target/range window never extends the cut to the end of
    the document, which keeps a small-range request bounded.
    """
    resolved_targets = _resolve_targets(doc, targets)
    wanted: set[int] = set()
    target_cut = -1
    matched_any = False
    for entry in resolved_targets:
        for match in entry.get("matches", []):
            matched_any = True
            wanted.add(match["index"])
            target_cut = max(target_cut, match["index"])

    range_cut = -1
    if line_range is not None:
        start_line, end_line = line_range
        range_indices = {
            g.index
            for g in doc.groups
            if g.start_line <= end_line and g.end_line >= start_line
        }
        wanted.update(range_indices)
        range_cut = max(
            (g.index for g in doc.groups if g.start_line <= end_line),
            default=-1,
        )

    if not targets and line_range is None:
        cut = len(doc.groups) - 1 if doc.groups else -1
    elif targets and not matched_any and line_range is None:
        cut = -1
    else:
        cut = max(target_cut, range_cut)
    return cut, wanted, resolved_targets


def _merge_intervals(spans: list[dict]) -> list[dict]:
    intervals: list[dict] = []
    for span in spans:
        key = (span["status"], span.get("coverage_reason"))
        if intervals and (intervals[-1]["status"], intervals[-1].get("reason")) == key:
            intervals[-1]["end_index"] = span["index"]
            intervals[-1]["end_line"] = span["end_line"]
            if span.get("qualified_name"):
                intervals[-1]["names"].append(span["qualified_name"])
        else:
            intervals.append(
                {
                    "status": span["status"],
                    "reason": span.get("coverage_reason"),
                    "start_index": span["index"],
                    "end_index": span["index"],
                    "start_line": span["start_line"],
                    "end_line": span["end_line"],
                    "names": [span["qualified_name"]] if span.get("qualified_name") else [],
                }
            )
    return intervals


def _extend_cut_to_close_modules(doc: Document, cut: int) -> tuple[int, list[int]]:
    """Extend ``cut`` past any module left open by the prefix boundary.

    Cutting after a declaration inside ``Module M. ... End M.`` but before
    its ``End`` makes coqc reject the truncated prefix with an EOF
    "module M needs to be closed" error.  Extending to the matching
    ``End`` keeps the compiled prefix a well-formed document while still
    compiling only the minimal bounded window.
    """
    close_for: dict[int, int] = {}
    open_stack: list[int] = []
    for group in doc.groups:
        if group.kind == "module":
            open_stack.append(group.index)
        elif group.kind == "module_end" and open_stack:
            close_for[open_stack.pop()] = group.index
    extended: list[int] = []
    changed = True
    while changed:
        changed = False
        for open_index, close_index in close_for.items():
            if open_index <= cut < close_index:
                cut = close_index
                extended.append(close_index)
                changed = True
    return cut, extended


def analyze_source(
    source: str,
    *,
    targets: Optional[Sequence[str]] = None,
    range: Any = None,
    limits: Optional[Limits] = None,
    coqc: Optional[str] = None,
    checker: Optional[Any] = None,
    cache: Optional[PrefixCache] = None,
    use_cache: bool = True,
    source_path: Optional[str] = None,
    run_check: bool = True,
) -> dict[str, Any]:
    """Analyze ``source`` and return a JSON-serializable coverage report."""
    limits = limits or Limits()
    targets = list(targets or [])
    line_range = parse_range_value(range)

    source_bytes = source.encode("utf-8")
    if len(source_bytes) > limits.max_source_bytes:
        raise CoverageLimitError(
            f"Source is {len(source_bytes)} bytes; limit is {limits.max_source_bytes}."
        )

    doc = scan_document(source)
    if len(doc.groups) > limits.max_commands:
        raise CoverageLimitError(
            f"Document has {len(doc.groups)} command groups; limit is {limits.max_commands}."
        )

    cut, wanted, resolved_targets = _plan_window(doc, targets, line_range)
    requested_cut = cut
    cut, module_closures = _extend_cut_to_close_modules(doc, cut)
    window_extended = cut != requested_cut

    report: dict[str, Any] = {
        "schema": SCHEMA_VERSION,
        "tool": "course_coverage",
        "source": {
            "path": source_path,
            "sha256": _source_sha256(source),
            "bytes": len(source_bytes),
            "line_count": source.count("\n") + (0 if source.endswith("\n") or not source else 1),
        },
        "request": {
            "targets": targets,
            "range": list(line_range) if line_range else None,
            "limits": {
                "max_source_bytes": limits.max_source_bytes,
                "max_commands": limits.max_commands,
                "timeout_seconds": limits.timeout_seconds,
                "max_output_bytes": limits.max_output_bytes,
            },
        },
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "coqc_path": None,
            "coqc_version": None,
        },
        "run": {
            "mode": "prefix" if cut >= 0 else "no_check",
            "compiled_groups": cut + 1 if cut >= 0 else 0,
            "compiled_prefix_bytes": (doc.groups[cut].end_offset if cut >= 0 else 0),
            "requested_cut_group": requested_cut if requested_cut >= 0 else None,
            "window_extended_to_module_end": window_extended,
            "module_closure_groups": module_closures,
            "coqc_invocations": 0,
            "returncode": None,
            "timed_out": False,
            "truncated_output": False,
            "duration_seconds": 0.0,
            "cache": {"enabled": bool(cache is not None) or use_cache, "lookups": 0,
                      "hits": 0, "misses": 0},
            "stop": None,
            "checker_error": None,
        },
        "spans": [],
        "intervals": [],
        "targets": [],
        "summary": {},
        "verdict": None,
        "warnings": [],
    }

    statuses = [UNKNOWN] * len(doc.groups)
    reasons: list[Optional[str]] = [None] * len(doc.groups)
    group_diagnostics: dict[int, list[dict]] = {g.index: [] for g in doc.groups}
    compute_by_group: dict[int, str] = {}
    outcome: Optional[CheckOutcome] = None
    cache_used: Optional[PrefixCache] = cache

    if run_check and cut >= 0:
        prefix = source[: doc.groups[cut].end_offset]
        try:
            active_checker = checker or CoqChecker(
                coqc=coqc,
                timeout_seconds=limits.timeout_seconds,
                max_output_bytes=limits.max_output_bytes,
            )
            coqc_version = active_checker.version()
            report["environment"]["coqc_path"] = getattr(active_checker, "coqc_path", coqc or "coqc")
            report["environment"]["coqc_version"] = coqc_version

            if cache_used is None and use_cache:
                cache_used = PrefixCache()
            cache_before = cache_used.stats() if cache_used is not None else None
            cached = cache_used.get(coqc_version, prefix) if cache_used is not None else None
            cache_after = cache_used.stats() if cache_used is not None else None
            if cache_before is not None and cache_after is not None:
                report["run"]["cache"] = {
                    "enabled": True,
                    "lookups": cache_after["lookups"] - cache_before["lookups"],
                    "hits": cache_after["hits"] - cache_before["hits"],
                    "misses": cache_after["misses"] - cache_before["misses"],
                }
            if cached is not None:
                outcome = CheckOutcome.from_dict(cached)
            else:
                outcome = active_checker.check_prefix(prefix)
                report["run"]["coqc_invocations"] = 1
                if cache_used is not None:
                    cache_used.put(coqc_version, prefix, outcome)
        except Exception as exc:  # checker missing / timeout infrastructure
            report["run"]["checker_error"] = f"{type(exc).__name__}: {exc}"
            report["warnings"].append(
                "Coq checker could not run; coverage is reported as unknown."
            )
            for index in _builtin_range(len(doc.groups)):
                statuses[index] = UNKNOWN
                reasons[index] = "checker_unavailable"

    if outcome is not None:
        report["environment"]["coqc_path"] = outcome.coqc_path or report["environment"]["coqc_path"]
        report["environment"]["coqc_version"] = outcome.coqc_version or report["environment"]["coqc_version"]
        report["run"].update(
            {
                "returncode": outcome.returncode,
                "timed_out": outcome.timed_out,
                "truncated_output": outcome.truncated,
                "duration_seconds": outcome.duration_seconds,
            }
        )
        for diag in outcome.diagnostics:
            if diag.line is not None:
                group = doc.group_for_line(diag.line)
                if group is not None:
                    group_diagnostics.setdefault(group.index, []).append(diag.to_dict())

        error_diags = [d for d in outcome.diagnostics if d.level == "error" and d.line is not None]
        if outcome.timed_out:
            report["run"]["stop"] = {"kind": "timeout"}
            for index in _builtin_range(cut + 1):
                statuses[index] = UNKNOWN
                reasons[index] = "checker_timeout"
        elif outcome.returncode == 0 and not error_diags:
            for index in _builtin_range(cut + 1):
                statuses[index] = CHECKED
            for index in _builtin_range(cut + 1, len(doc.groups)):
                statuses[index] = NOT_ACCESSED
                reasons[index] = "beyond_query_window"
        else:
            stop_diag = error_diags[0] if error_diags else next(
                (d for d in outcome.diagnostics if d.level == "error"), None
            )
            err_group = doc.group_for_line(stop_diag.line) if stop_diag and stop_diag.line else None
            if err_group is None:
                report["run"]["stop"] = {
                    "kind": "unlocated_error",
                    "message": (stop_diag.message if stop_diag else outcome.stderr[-500:]),
                }
                for index in _builtin_range(cut + 1):
                    statuses[index] = UNKNOWN
                    reasons[index] = "unlocated_checker_failure"
            else:
                report["run"]["stop"] = {
                    "kind": "error",
                    "group_index": err_group.index,
                    "name": err_group.name,
                    "qualified_name": err_group.qualified_name,
                    "start_line": err_group.start_line,
                    "end_line": err_group.end_line,
                    "line": stop_diag.line if stop_diag else err_group.start_line,
                    "column_start": stop_diag.col_start if stop_diag else None,
                    "column_end": stop_diag.col_end if stop_diag else None,
                    "message": stop_diag.message if stop_diag else "",
                }
                for index in _builtin_range(cut + 1):
                    if index < err_group.index:
                        statuses[index] = CHECKED
                    elif index == err_group.index:
                        statuses[index] = ERROR
                    else:
                        statuses[index] = NOT_ACCESSED
                        reasons[index] = "after_error_stop"
                for index in _builtin_range(cut + 1, len(doc.groups)):
                    statuses[index] = NOT_ACCESSED
                    reasons[index] = "beyond_query_window"

        # Attach computation results to checked compute groups in order.
        compute_groups = [
            g.index for g in doc.groups
            if g.kind == "compute" and statuses[g.index] == CHECKED
        ]
        results = outcome.compute_results
        if len(results) != len(compute_groups):
            report["warnings"].append(
                f"Parsed {len(results)} computation result(s) for "
                f"{len(compute_groups)} checked Compute/Eval command(s); "
                "results are aligned in source order best-effort."
            )
        for group_index, result in zip(compute_groups, results):
            compute_by_group[group_index] = result.text

    elif not report["run"]["checker_error"] and cut < 0:
        for index in _builtin_range(len(doc.groups)):
            statuses[index] = UNKNOWN
            reasons[index] = "no_matching_target"

    spans: list[dict] = []
    for group in doc.groups:
        span = group.to_dict()
        span["status"] = statuses[group.index]
        span["coverage_reason"] = reasons[group.index]
        span["execution_result"] = compute_by_group.get(group.index)
        span["diagnostics"] = group_diagnostics.get(group.index, [])
        spans.append(span)
    report["spans"] = spans
    report["intervals"] = _merge_intervals(spans)

    # Fill target results with the classified statuses.
    target_output: list[dict] = []
    for resolved in resolved_targets:
        if resolved.get("status") == "not_found":
            target_output.append(
                {"query": resolved["query"], "status": "not_found", "matches": []}
            )
            continue
        match_views = []
        for match in resolved["matches"]:
            index = match["index"]
            view = dict(match)
            view["status"] = statuses[index]
            view["coverage_reason"] = reasons[index]
            view["execution_result"] = compute_by_group.get(index)
            view["locatable"] = True
            match_views.append(view)
        target_output.append(
            {
                "query": resolved["query"],
                "ambiguous": len(match_views) > 1,
                "status": _aggregate_target_status(match_views),
                "matches": match_views,
            }
        )
    report["targets"] = target_output

    counts = {CHECKED: 0, ERROR: 0, NOT_ACCESSED: 0, UNKNOWN: 0}
    for status in statuses:
        counts[status] = counts.get(status, 0) + 1
    report["summary"] = {
        "groups": len(doc.groups),
        "requested_targets": len(targets),
        "checked": counts[CHECKED],
        "error": counts[ERROR],
        "not_accessed": counts[NOT_ACCESSED],
        "unknown": counts[UNKNOWN],
        "requested_indices": sorted(wanted),
    }
    report["verdict"] = _verdict(target_output, report["run"]["stop"], report)
    return report


def _aggregate_target_status(matches: list[dict]) -> str:
    statuses = [m["status"] for m in matches]
    if any(s == ERROR for s in statuses):
        return ERROR
    if all(s == CHECKED for s in statuses):
        return CHECKED
    if any(s == CHECKED for s in statuses):
        return "partially_checked"
    if any(s == NOT_ACCESSED for s in statuses):
        return NOT_ACCESSED
    return UNKNOWN


def _verdict(target_output: list[dict], stop: Optional[dict], report: dict) -> str:
    if report["run"]["checker_error"]:
        return "checker_unavailable"
    if not target_output:
        if stop and stop.get("kind") == "error":
            return "stopped_at_error"
        if report["run"]["returncode"] == 0:
            return "document_checked"
        return "run_failed"
    statuses = [t["status"] for t in target_output]
    if any(s == "not_found" for s in statuses):
        return "target_not_found"
    if any(s == ERROR for s in statuses):
        return "stopped_at_error"
    if any(s in (NOT_ACCESSED, "partially_checked") for s in statuses):
        return "target_not_checked"
    if all(s == CHECKED for s in statuses):
        return "requested_declarations_checked"
    return "coverage_unknown"


def analyze_file(
    path: str | Path,
    *,
    encoding: str = "utf-8-sig",
    **kwargs: Any,
) -> dict[str, Any]:
    """Read a Coq file and run :func:`analyze_source`."""
    file_path = Path(path)
    limits = kwargs.get("limits") or Limits()
    raw = file_path.read_bytes()
    if len(raw) > limits.max_source_bytes:
        raise CoverageLimitError(
            f"File {file_path} is {len(raw)} bytes; limit is {limits.max_source_bytes}."
        )
    source = raw.decode(encoding)
    return analyze_source(source, source_path=str(file_path), **kwargs)


def write_report(report: dict[str, Any], output: str | Path) -> Path:
    import json

    output_path = Path(output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    return output_path
