"""Command-line entry point for calibration-table diagnostics.

Examples
--------
List static candidates (image-only evidence)::

    python -m calibdiag.cli catalog demo.elf

Resolve one run from an access-trace file::

    python -m calibdiag.cli report demo.elf --run run-7 --trace run7.log
"""

from __future__ import annotations

import argparse
import sys

from elftools.elf.elffile import ELFFile

from .identity import read_image_identity
from .report import build_run_report, serialize_pretty
from .static import catalog_candidates


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="calibdiag")
    sub = parser.add_subparsers(dest="command", required=True)

    cat = sub.add_parser("catalog", help="list static table candidates")
    cat.add_argument("elf")

    rep = sub.add_parser("report", help="resolve one run against an ELF")
    rep.add_argument("elf")
    rep.add_argument("--run", required=True)
    rep.add_argument("--trace", required=True)
    rep.add_argument("--out")

    args = parser.parse_args(argv)
    if args.command == "catalog":
        return _catalog(args.elf)
    return _report(args.elf, args.run, args.trace, args.out)


def _catalog(path: str) -> int:
    with open(path, "rb") as stream:
        elffile = ELFFile(stream)
        identity = read_image_identity(path, elffile)
        candidates = catalog_candidates(elffile, identity.sha256)
    print(f"image: {path}")
    print(f"sha256: {identity.sha256}")
    print(f"build_id: {identity.build_id}")
    print(f"static candidates (evidence=image-only): {len(candidates)}")
    for cand in candidates:
        print(
            f"  {cand.table_id} {cand.symbol} vaddr={hex(cand.vaddr)} "
            f"size={cand.size} check={cand.check_value_hex}"
        )
    return 0


def _report(path: str, run_id: str, trace_path: str, out: str | None) -> int:
    with open(trace_path, "r", encoding="utf-8") as handle:
        trace_text = handle.read()
    report = build_run_report(path, run_id, trace_text)
    text = serialize_pretty(report)
    if out:
        with open(out, "w", encoding="utf-8") as handle:
            handle.write(text)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
