"""Command-line entry points for bounded witness search and ledger replay."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from .certificates import CertificateLedger
from .lean_runner import LeanCertificateRunner, replay_ledger
from .search import search_earliest
from .types import IntInterval, IntervalSet, PredicateQuery, SearchBudget


EXERCISE_DECLARATIONS = '''
def counterFault (n : Nat) : Bool := n % 19 == 18 && (n <= 21 || n >= 253)
def okToCheckpoint (n : Nat) : Bool := !counterFault n
theorem not_small (n : Nat) (h : n < 18) : okToCheckpoint n = true := by
  have b : n < 19 := by omega
  simp [okToCheckpoint, counterFault, Nat.mod_eq_of_lt b]
  omega
'''.lstrip()


def parse_interval(text: str) -> IntInterval:
    if ":" in text:
        start_text, end_text = text.split(":", 1)
    elif "-" in text and not text.startswith("-"):
        start_text, end_text = text.split("-", 1)
    else:
        raise argparse.ArgumentTypeError("interval must be START-END or START:END")
    start = int(start_text)
    end = int(end_text)
    return IntInterval(start, end)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m leanclient.counterexample",
        description="Find and kernel-certify the earliest bounded counterexample.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    demo = subparsers.add_parser(
        "demo", help="Replay the short Lean exercise with failures at 18 and 512."
    )
    demo.add_argument("--start", type=int, default=0)
    demo.add_argument("--end", type=int, default=519)
    demo.add_argument(
        "--segments",
        type=str,
        default=None,
        help="Comma-separated inclusive segments, e.g. 0-21,253-519.",
    )
    demo.add_argument("--chunk-width", type=int, default=16)
    demo.add_argument("--max-interactions", type=int, default=32)
    demo.add_argument("--timeout", type=float, default=45.0)
    demo.add_argument("--ledger", type=Path, default=None)
    demo.add_argument(
        "--lean",
        default=None,
        help="Path to lean executable (defaults to LEAN on PATH).",
    )
    demo.add_argument(
        "--include-descending-scan",
        action="store_true",
        help="Also run the descending #eval scan that observes 512.",
    )

    replay = subparsers.add_parser(
        "replay", help="Replay certificates stored in a JSON ledger."
    )
    replay.add_argument("ledger", type=Path)
    replay.add_argument("--context-key", default=None)
    replay.add_argument("--output-dir", type=Path, default=None)
    replay.add_argument("--lean", default=None)
    replay.add_argument("--timeout", type=float, default=60.0)

    inspect = subparsers.add_parser("inspect", help="Print a persisted ledger summary.")
    inspect.add_argument("ledger", type=Path)
    return parser


def _scope_from_args(args: argparse.Namespace) -> IntervalSet:
    if args.segments:
        segments = [parse_interval(item.strip()) for item in args.segments.split(",") if item.strip()]
        return IntervalSet(segments)
    return IntervalSet((IntInterval(args.start, args.end),))


def run_demo(args: argparse.Namespace) -> int:
    scope = _scope_from_args(args)
    query = PredicateQuery(
        target_name="okToCheckpoint",
        predicate="okToCheckpoint",
        scope=scope,
        context_declarations=EXERCISE_DECLARATIONS,
        premise_text="same short exercise definitions and no changed restrictions",
        predicate_kind="bool",
        chunk_width=args.chunk_width,
    )
    budget = SearchBudget(
        max_interactions=args.max_interactions,
        max_chunk_width=max(args.chunk_width, 1),
        timeout_seconds=args.timeout,
    )

    ledger = CertificateLedger(args.ledger) if args.ledger else None
    with LeanCertificateRunner(
        lean_executable=args.lean,
        timeout_seconds=args.timeout,
    ) as runner:
        ascending = runner.scan_candidates(query, direction="ascending")
        candidates = list(ascending)
        if args.include_descending_scan:
            candidates.extend(runner.scan_candidates(query, direction="descending"))
        result = search_earliest(
            query,
            runner,
            budget=budget,
            candidates=candidates,
            ledger=ledger,
        )

    print(result.to_json())
    return 0 if result.is_earliest_confirmed or result.has_confirmed_no_counterexample else 2


def run_replay(args: argparse.Namespace) -> int:
    reports = replay_ledger(
        args.ledger,
        context_key=args.context_key,
        output_dir=args.output_dir,
        lean_executable=args.lean,
        timeout_seconds=args.timeout,
    )
    print(json.dumps(reports, ensure_ascii=False, indent=2))
    return 0 if all(report["replayed"] for report in reports) else 1


def run_inspect(args: argparse.Namespace) -> int:
    ledger = CertificateLedger(args.ledger)
    summary = {
        "path": str(args.ledger),
        "contexts": [context.to_dict() for context in ledger.contexts.values()],
        "certificate_count": len(ledger.certificates),
        "certificates": [
            {
                "certificate_id": certificate.certificate_id,
                "context_key": certificate.context_key,
                "kind": certificate.kind,
                "value": certificate.value,
                "interval": certificate.interval.to_dict() if certificate.interval else None,
                "runner": certificate.runner,
            }
            for certificate in ledger.certificates.values()
        ],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "demo":
        return run_demo(args)
    if args.command == "replay":
        return run_replay(args)
    if args.command == "inspect":
        return run_inspect(args)
    parser.error(f"unknown command: {args.command}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
