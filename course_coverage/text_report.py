"""Human-readable rendering of a coverage report (CLI ``--format text``)."""

from __future__ import annotations

from .model import CHECKED, ERROR, NOT_ACCESSED, UNKNOWN


_GLYPH = {
    CHECKED: "[OK]     ",
    ERROR: "[ERROR]  ",
    NOT_ACCESSED: "[UNVIS]  ",
    UNKNOWN: "[????]   ",
}


def format_text_report(report: dict) -> str:
    lines: list[str] = []
    source = report.get("source", {})
    lines.append(f"Course coverage report  schema={report.get('schema')}")
    lines.append(
        f"Source: {source.get('path') or '<text>'}  "
        f"sha256={source.get('sha256', '')[:16]}…  bytes={source.get('bytes')}"
    )
    env = report.get("environment", {})
    if env.get("coqc_version"):
        lines.append(f"Coq: {env['coqc_version'].splitlines()[0]}")

    run = report.get("run", {})
    if run.get("checker_error"):
        lines.append(f"Checker error: {run['checker_error']}")
    lines.append(
        f"Run: returncode={run.get('returncode')} "
        f"coqc_invocations={run.get('coqc_invocations')} "
        f"duration={run.get('duration_seconds')}s "
        f"cache={run.get('cache')}"
    )
    stop = run.get("stop")
    if stop and stop.get("kind") == "error":
        lines.append(
            f"Stop at {stop.get('qualified_name') or stop.get('name')} "
            f"(line {stop.get('line')}): {stop.get('message')}"
        )
    elif stop:
        lines.append(f"Stop: {stop}")

    lines.append("")
    lines.append("Declarations / commands (this run):")
    for span in report.get("spans", []):
        glyph = _GLYPH.get(span["status"], "[????]   ")
        label = span.get("qualified_name") or span.get("name") or span.get("kind")
        location = f"L{span['start_line']}-{span['end_line']}"
        detail = ""
        if span["status"] == ERROR:
            diags = span.get("diagnostics") or []
            detail = f"  <- {diags[0]['message'] if diags else ''}"
        elif span.get("execution_result"):
            detail = f"  => {span['execution_result']}"
        elif span.get("coverage_reason"):
            detail = f"  ({span['coverage_reason']})"
        lines.append(f"  {glyph} {location:>9}  {span['kind']:<10} {label}{detail}")

    if report.get("targets"):
        lines.append("")
        lines.append("Requested targets:")
        for target in report["targets"]:
            if target.get("status") == "not_found":
                lines.append(f"  - {target['query']}: NOT FOUND")
                continue
            for match in target.get("matches", []):
                glyph = _GLYPH.get(match["status"], "[????]   ")
                result = f"  result={match['execution_result']}" if match.get("execution_result") else ""
                lines.append(
                    f"  - {target['query']} -> {match.get('qualified_name')} "
                    f"{glyph.strip()} L{match['start_line']}{result}"
                )

    lines.append("")
    lines.append("Coverage intervals:")
    for interval in report.get("intervals", []):
        names = ", ".join(interval.get("names") or []) or interval["status"]
        reason = f" [{interval['reason']}]" if interval.get("reason") else ""
        lines.append(
            f"  {_GLYPH.get(interval['status'], '[????]   ').strip():<11} "
            f"L{interval['start_line']}-{interval['end_line']}{reason}  {names}"
        )

    summary = report.get("summary", {})
    lines.append("")
    lines.append(
        f"Summary: checked={summary.get('checked')} error={summary.get('error')} "
        f"not_accessed={summary.get('not_accessed')} unknown={summary.get('unknown')} "
        f"verdict={report.get('verdict')}"
    )
    for warning in report.get("warnings", []):
        lines.append(f"Warning: {warning}")
    return "\n".join(lines) + "\n"
