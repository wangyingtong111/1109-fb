#!/usr/bin/env python3
"""Thin wrapper: run independent coqc verification of ``course/``.

Usage:
    python scripts/verify_course.py [--json] [-o build/verify.json]

Exits non-zero if any independent compilation expectation fails.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from course_coverage.verify import run_independent_verification, write_verification_report  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = "--json" in argv
    output = None
    if "-o" in argv:
        output = Path(argv[argv.index("-o") + 1])
    elif "--output" in argv:
        output = Path(argv[argv.index("--output") + 1])
    result = run_independent_verification(ROOT / "course")
    if output is not None:
        write_verification_report(result, output)
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for check in result["checks"]:
            print(f"[{'PASS' if check['ok'] else 'FAIL'}] {check['name']}: {check['detail']}")
        print()
        print("INDEPENDENT COQC VERIFICATION:", "ALL PASSED" if result["ok"] else "FAILURES")
        if output is None:
            write_verification_report(result, ROOT / "build" / "verify" / "independent_compile.json")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
