"""Command-line entry points for the face-flux audit."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from .mesh_factory import VARIANTS, default_output_directory
from .memory_profile import run_memory_profile
from .native_check import run_native_asan_check
from .flux_audit import run_audit


def _print_json(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False))


def _add_audit_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=default_output_directory(),
        help="Directory for JSON/CSV reports and generated meshes.",
    )
    parser.add_argument(
        "--cases",
        nargs="+",
        choices=[name for name in VARIANTS if name != "illegal_repeated"],
        default=["regular", "mixed_reversed", "renumbered"],
        help="Valid mesh controls to solve.",
    )
    parser.add_argument(
        "--modes",
        nargs="+",
        choices=["standard", "hybrid"],
        default=["standard", "hybrid"],
        help="Serial ordinary solve and PyMFEM hybridization path.",
    )
    parser.add_argument("--refine", type=int, default=0, help="Uniform refinement levels.")


def cmd_audit(arguments: argparse.Namespace) -> int:
    result = run_audit(
        arguments.output_dir,
        variants=arguments.cases,
        modes=arguments.modes,
        refine=arguments.refine,
    )
    concise = {
        "status": result["status"],
        "report_path": result["report_path"],
        "csv_path": result["csv_path"],
        "invalid_orientation": result["invalid_orientation"],
        "checks": result["checks"],
        "mode_comparisons": result["mode_comparisons"],
        "variant_comparisons": result["variant_comparisons"],
    }
    _print_json(concise)
    return 0 if result["success"] else 1


def cmd_asan(arguments: argparse.Namespace) -> int:
    summary = run_native_asan_check(arguments.output_dir)
    _print_json(summary)
    return 0 if summary["status"] == "pass" else 1


def cmd_memory(arguments: argparse.Namespace) -> int:
    summary = run_memory_profile(arguments.output_dir)
    _print_json(summary)
    return 0 if summary["status"] == "pass" else 1


def cmd_all(arguments: argparse.Namespace) -> int:
    audit_result = run_audit(
        arguments.output_dir,
        variants=arguments.cases,
        modes=arguments.modes,
        refine=arguments.refine,
    )
    native_result = run_native_asan_check(arguments.output_dir)
    memory_result = run_memory_profile(arguments.output_dir)

    overall_pass = (
        audit_result["success"]
        and native_result.get("status") == "pass"
        and memory_result.get("status") == "pass"
    )
    summary = {
        "schema": "face-flux-audit-all/v1",
        "status": "pass" if overall_pass else "fail",
        "audit": {
            "status": audit_result["status"],
            "report_path": audit_result["report_path"],
            "csv_path": audit_result["csv_path"],
            "checks": audit_result["checks"],
        },
        "native_asan": {
            "status": native_result.get("status"),
            "json_path": str(arguments.output_dir / "asan_lifecycle.json"),
        },
        "memory": {
            "status": memory_result.get("status"),
            "json_path": str(arguments.output_dir / "memory_profile.json"),
            "growth_peak_rss_kib": memory_result.get("growth_peak_rss_kib"),
            "growth_ratio": memory_result.get("growth_ratio"),
        },
    }
    summary_path = arguments.output_dir / "all_summary.json"
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )
    _print_json(summary)
    print(f"Face-flux report: {audit_result['report_path']}", file=sys.stderr)
    print(f"Face-flux CSV: {audit_result['csv_path']}", file=sys.stderr)
    print(f"Combined summary: {summary_path}", file=sys.stderr)
    return 0 if overall_pass else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_face_flux_audit.py",
        description="Audit orientation-aware H(div) face fluxes with serial PyMFEM.",
    )
    subparsers = parser.add_subparsers(dest="command")

    audit_parser = subparsers.add_parser("audit", help="Run the Python/PyMFEM face-flux audit.")
    _add_audit_arguments(audit_parser)
    audit_parser.set_defaults(handler=cmd_audit)

    asan_parser = subparsers.add_parser("asan", help="Build and run the C++ ASan lifecycle check.")
    asan_parser.add_argument("--output-dir", type=Path, default=default_output_directory())
    asan_parser.set_defaults(handler=cmd_asan)

    memory_parser = subparsers.add_parser("memory", help="Measure peak RSS at refinement levels 0 and 1.")
    memory_parser.add_argument("--output-dir", type=Path, default=default_output_directory())
    memory_parser.set_defaults(handler=cmd_memory)

    all_parser = subparsers.add_parser("all", help="Run audit, ASan lifecycle, and memory profile.")
    _add_audit_arguments(all_parser)
    all_parser.set_defaults(handler=cmd_all)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    arguments = parser.parse_args(argv)
    if getattr(arguments, "handler", None) is None:
        arguments = parser.parse_args(["all", *(list(argv) if argv is not None else [])])
    return int(arguments.handler(arguments))
