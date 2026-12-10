#!/usr/bin/env python
"""Report runtime state that was or was not retained across soft reboots."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_SOURCE_ROOT = Path(__file__).resolve().parents[1]
if (_SOURCE_ROOT / 'elftools').is_dir():
    sys.path.insert(0, str(_SOURCE_ROOT))

from elftools.elf.retained import (  # noqa: E402
    DEFAULT_MAX_RECORD_BYTES,
    BudgetError,
    TraceError,
    analyze_retained_state,
)


def _size(value: str) -> int:
    text = value.strip().lower()
    multipliers = {
        "k": 1000,
        "kb": 1000,
        "kib": 1024,
        "m": 1000 * 1000,
        "mb": 1000 * 1000,
        "mib": 1024 * 1024,
    }
    for suffix in sorted(multipliers, key=len, reverse=True):
        if text.endswith(suffix):
            try:
                return int(text[: -len(suffix)]) * multipliers[suffix]
            except ValueError as error:
                raise argparse.ArgumentTypeError(
                    f"invalid size {value!r}"
                ) from error
    try:
        return int(text, 0)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"invalid size {value!r}") from error


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Diagnose soft-reboot state using a static ELF and a bounded "
            "runtime observation trace."
        )
    )
    parser.add_argument("elf", help="static ELF/firmware image")
    parser.add_argument("trace", help="JSON or JSONL runtime observation trace")
    parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="report format (default: text)",
    )
    parser.add_argument(
        "--max-record-size",
        type=_size,
        default=DEFAULT_MAX_RECORD_BYTES,
        help="maximum bytes in one local record (default: 1MiB, hard cap 1MiB)",
    )
    parser.add_argument(
        "--retained-section",
        action="append",
        default=[],
        help="ELF section explicitly requiring cross-reboot retention",
    )
    parser.add_argument(
        "--low-address-bits",
        type=int,
        default=16,
        help="low address bits to check for collisions (default: 16)",
    )
    parser.add_argument(
        "--allow-over-budget",
        action="store_true",
        help="report, rather than reject, observation overhead over the baseline",
    )
    args = parser.parse_args(argv)

    try:
        report = analyze_retained_state(
            args.elf,
            args.trace,
            max_record_bytes=args.max_record_size,
            retained_sections=args.retained_section,
            elf_name=args.elf,
            low_address_bits=args.low_address_bits,
        )
    except (TraceError, BudgetError, OSError) as error:
        parser.exit(2, f"retained-state: {error}\n")

    if args.format == "json":
        print(json.dumps(report.to_dict(), indent=2, sort_keys=True))
    else:
        print(report.format_text())

    if report.budget.overhead_ok is False and not args.allow_over_budget:
        print(
            "retained-state: observation overhead exceeds the original runtime",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
