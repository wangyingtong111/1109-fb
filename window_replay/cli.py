"""Command-line interface for demos, kernel checks, and evidence replay."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from .demo import canonical_demo, write_canonical_demo
from .evidence import (
    DEFAULT_REPLAY_COUNT,
    DEFAULT_SEED,
    check_evidence_file,
    generate_evidence_files,
)
from .lean_bridge import LeanKernelVerifier

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ARTIFACTS = PROJECT_ROOT / "artifacts"


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m window_replay.cli",
        description="Position-aware list window replay and Lean continuity audit",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    demo = subparsers.add_parser("demo", help="Run the four-sample canonical demo")
    demo.add_argument(
        "--output",
        default=str(DEFAULT_ARTIFACTS / "window_replay_demo.json"),
        help="Where to write the full small demonstration report",
    )

    verify = subparsers.add_parser(
        "verify-kernel", help="Compile the Lean proof module and write a receipt"
    )
    verify.add_argument("--lean-bin", default=None, help="Path to lean.exe")
    verify.add_argument(
        "--output",
        default=str(DEFAULT_ARTIFACTS / "lean-kernel-receipt.json"),
        help="Where to write the kernel receipt JSON",
    )

    replay = subparsers.add_parser(
        "replay", help="Generate compact deterministic replay evidence"
    )
    replay.add_argument("--count", type=int, default=DEFAULT_REPLAY_COUNT)
    replay.add_argument("--seed", type=int, default=DEFAULT_SEED)
    replay.add_argument(
        "--output",
        default=str(DEFAULT_ARTIFACTS / "window_replay_10000.jsonl"),
        help="JSONL evidence path",
    )
    replay.add_argument(
        "--summary",
        default=str(DEFAULT_ARTIFACTS / "window_replay_evidence_summary.json"),
        help="Summary JSON path",
    )
    replay.add_argument("--lean-bin", default=None, help="Path to lean.exe")
    replay.add_argument(
        "--kernel-receipt",
        default=str(DEFAULT_ARTIFACTS / "lean-kernel-receipt.json"),
        help="Where to write the kernel receipt when verification is enabled",
    )
    replay.add_argument(
        "--verify-kernel",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Run Lean before generating evidence (default: enabled)",
    )

    check = subparsers.add_parser(
        "check-evidence", help="Validate a JSONL evidence file's window metadata"
    )
    check.add_argument("path", help="JSONL evidence file")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "demo":
        output = write_canonical_demo(args.output)
        demo = canonical_demo()
        print(json.dumps(demo, ensure_ascii=False, indent=2))
        print(f"\nWrote canonical demo to {output}", file=sys.stderr)
        return 0 if demo["correct_continuation"]["verification"]["ok"] else 1

    if args.command == "verify-kernel":
        receipt = LeanKernelVerifier(lean_bin=args.lean_bin).verify(force=True)
        output = Path(args.output)
        _write_json(output, receipt.to_dict())
        print(json.dumps(receipt.to_dict(), ensure_ascii=False, indent=2))
        print(f"\nWrote kernel receipt to {output}", file=sys.stderr)
        return 0 if receipt.confirmed else 1

    if args.command == "replay":
        kernel_receipt = None
        if args.verify_kernel:
            kernel_receipt = LeanKernelVerifier(lean_bin=args.lean_bin).verify(
                force=True
            )
            _write_json(Path(args.kernel_receipt), kernel_receipt.to_dict())
            if not kernel_receipt.confirmed:
                print(
                    "Lean kernel verification failed: "
                    f"{kernel_receipt.error or kernel_receipt.output_excerpt}",
                    file=sys.stderr,
                )

        summary = generate_evidence_files(
            count=args.count,
            output_path=args.output,
            summary_path=args.summary,
            seed=args.seed,
            kernel_receipt=kernel_receipt,
        )
        print(json.dumps(summary.to_dict(), ensure_ascii=False, indent=2))
        kernel_ok = kernel_receipt.confirmed if kernel_receipt is not None else True
        return 0 if summary.all_verifications_ok and kernel_ok else 1

    if args.command == "check-evidence":
        result = check_evidence_file(args.path)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["all_ok"] else 1

    parser = build_parser()
    parser.error(f"unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
