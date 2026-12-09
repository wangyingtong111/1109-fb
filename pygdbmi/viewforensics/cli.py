"""Command line interface for read-only view overlap forensics."""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from pygdbmi.viewforensics.analyze import DEFAULT_CHUNK_SIZE
from pygdbmi.viewforensics.bundle import EvidenceBundle, capture_to_bundle
from pygdbmi.viewforensics.comparisons import compare_observations, parse_view_spec
from pygdbmi.viewforensics.model import MissingView, ViewSpec
from pygdbmi.viewforensics.sources import ProcfsSource


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m pygdbmi.viewforensics",
        description=(
            "Read-only forensics for two runtime views: decide whether their "
            "virtual address ranges overlap and which byte interval is shared."
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    capture = subparsers.add_parser(
        "capture", help="capture one observation round from /proc"
    )
    capture.add_argument("--pid", type=int, required=True)
    capture.add_argument("--observation-id", required=True)
    capture.add_argument(
        "--view",
        action="append",
        default=[],
        metavar="NAME:0xSTART:SIZE",
        help="a view descriptor; repeat for each view, or omit to mark missing",
    )
    capture.add_argument(
        "--missing-view",
        action="append",
        default=[],
        metavar="NAME",
        help="name of a view that could not be sampled this round",
    )
    capture.add_argument("--bundle", required=True)
    capture.add_argument(
        "--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE
    )

    replay = subparsers.add_parser(
        "replay", help="replay stored native evidence deterministically"
    )
    replay.add_argument("--bundle", required=True)
    replay.add_argument("--observation-id", required=True)

    compare = subparsers.add_parser(
        "compare", help="compare two observations, handling address reuse"
    )
    compare.add_argument("--bundle", required=True)
    compare.add_argument("--first", required=True)
    compare.add_argument("--second", required=True)

    subparsers.add_parser("list", help="list the observations in a bundle")
    list_parser = subparsers.choices["list"]
    list_parser.add_argument("--bundle", required=True)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    bundle = EvidenceBundle(args.bundle)

    if args.command == "capture":
        specs: List[ViewSpec] = [
            parse_view_spec(value) for value in args.view
        ]
        # A missing view keeps its name so incomplete evidence is distinct
        # from a hard "not overlapping" claim.
        specs.extend(MissingView(name) for name in args.missing_view)
        source = ProcfsSource(args.pid)
        try:
            manifest = capture_to_bundle(
                bundle,
                source,
                args.observation_id,
                specs,
                chunk_size=args.chunk_size,
            )
        finally:
            source.close()
        print(json.dumps(manifest["report"], indent=2, sort_keys=True))
        return 0

    if args.command == "replay":
        result = bundle.replay(args.observation_id)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0

    if args.command == "compare":
        print(
            json.dumps(
                compare_observations(bundle, args.first, args.second),
                indent=2,
                sort_keys=True,
            )
        )
        return 0

    if args.command == "list":
        print(json.dumps(bundle.list_observations(), indent=2))
        return 0

    parser.error("unknown command %r" % args.command)
    return 2


if __name__ == "__main__":
    sys.exit(main())
