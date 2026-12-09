"""Parsing of bounded memory-access traces.

A trace is a plain, line-oriented text record. Each significant line is::

    <run_id> R <hex_address> <hex_value?>

for example ``run-7 R 0x405004 0x11``. Blank lines and lines starting with
``#`` are ignored. Only read (``R``) accesses matter for calibration-table
attribution; write (``W``) accesses are counted but never resolve a sample.

The parser is deliberately tolerant of late and out-of-order arrivals: it
makes no assumption about ordering and never extends a window on its own.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TraceEvent:
    run_id: str
    op: str
    address: int
    value: int | None
    line_no: int


@dataclass(frozen=True)
class ParseStats:
    lines: int = 0
    parsed: int = 0
    ignored: int = 0
    malformed: int = 0


@dataclass(frozen=True)
class TraceFile:
    events: list[TraceEvent]
    stats: ParseStats


def parse_trace(text: str) -> TraceFile:
    events: list[TraceEvent] = []
    lines = ignored = malformed = 0
    for line_no, raw in enumerate(text.splitlines(), start=1):
        if not raw.strip():
            continue
        lines += 1
        line = raw.split("#", 1)[0].strip()
        if not line:
            ignored += 1
            continue
        event = _parse_line(line, line_no)
        if event is None:
            malformed += 1
            continue
        events.append(event)
    return TraceFile(
        events=events,
        stats=ParseStats(
            lines=lines, parsed=len(events), ignored=ignored, malformed=malformed
        ),
    )


def _parse_line(line: str, line_no: int) -> TraceEvent | None:
    parts = line.split()
    if len(parts) < 3:
        return None
    run_id, op, addr_text = parts[0], parts[1].upper(), parts[2]
    if op not in ("R", "W"):
        return None
    address = _parse_int(addr_text)
    if address is None:
        return None
    value = _parse_int(parts[3]) if len(parts) >= 4 else None
    return TraceEvent(
        run_id=run_id, op=op, address=address, value=value, line_no=line_no
    )


def _parse_int(text: str) -> int | None:
    try:
        return int(text, 16) if text.lower().startswith("0x") else int(text, 0)
    except ValueError:
        return None
