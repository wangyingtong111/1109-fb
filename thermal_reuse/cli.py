"""Command line interface for the thermal reuse evidence pipeline.

Usage examples:

    python run_thermal_demo.py all            # full scenario + timing + stress + ASan
    python run_thermal_demo.py scenario      # canonical seven-round sequence only
    python run_thermal_demo.py timing         # construction-time comparison
    python run_thermal_demo.py stress         # 120-round memory/lifecycle stress
    python run_thermal_demo.py asan           # native ASan lifecycle probe
    python run_thermal_demo.py recheck-all   # re-verify every archived round
    python run_thermal_demo.py recheck R04   # re-check one round from its archive
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .native_probe import run_asan_evidence
from .workflow import (
    DEFAULT_RESULTS_DIR,
    ThermalReuseWorkflow,
    run_all,
    run_memory_stress,
    run_timing_benchmark,
)


def _print_json(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def cmd_scenario(args: argparse.Namespace) -> int:
    workflow = ThermalReuseWorkflow(results_dir=args.results_dir)
    outcome = workflow.run_canonical_sequence()
    recheck = workflow.recheck_all()
    print(outcome.table_text)
    print("=== gate summary (scenario + recheck) ===")
    summary = outcome.report["summary"]
    for key in (
        "max_q_relative_error",
        "accuracy_gate_1e6",
        "r01_decision",
        "r02_decision",
        "r03_rejected",
        "r02_queryable_after_rejection",
        "r04_decision",
        "stale_vcycle_iterations",
        "fresh_vcycle_iterations",
        "stale_vs_fresh_iteration_ratio",
        "r05_decision",
        "dual_fingerprint_match",
        "dual_solution_rel_diff",
    ):
        print(f"  {key}: {summary.get(key)}")
    print(f"  recheck_all_passed: {recheck['all_passed']}")
    print(f"  artifacts: {Path(args.results_dir) / 'scenario_table.txt'}")
    return 0 if summary["accuracy_gate_1e6"] and recheck["all_passed"] else 1


def cmd_timing(args: argparse.Namespace) -> int:
    payload = run_timing_benchmark(
        results_dir=args.results_dir, nx=args.nx, ny=args.ny,
        micro_steps=args.micro_steps, repeats=args.repeats,
    )
    _print_json(payload)
    saving = payload["construction_saving_fraction"]
    print(f"construction saving: {saving:.1%} "
          f"(gate >= 30%: {payload['saves_at_least_30pct']})")
    return 0 if payload["saves_at_least_30pct"] else 1


def cmd_stress(args: argparse.Namespace) -> int:
    payload = run_memory_stress(
        results_dir=args.results_dir, n_rounds=args.rounds,
        nx=args.nx, ny=args.ny,
    )
    _print_json(payload)
    return 0 if payload["ok"] else 1


def cmd_asan(args: argparse.Namespace) -> int:
    evidence = run_asan_evidence(args.results_dir, rounds=args.rounds)
    _print_json(evidence.to_json())
    return 0 if evidence.ok else 1


def cmd_recheck(args: argparse.Namespace) -> int:
    workflow = ThermalReuseWorkflow(results_dir=args.results_dir)
    if args.round_id == "all":
        payload = workflow.recheck_all()
    else:
        payload = {"rounds": {args.round_id: workflow.recheck_round(args.round_id)}}
        payload["all_passed"] = payload["rounds"][args.round_id]["passed"]
    _print_json(payload)
    return 0 if payload["all_passed"] else 1


def cmd_all(args: argparse.Namespace) -> int:
    report = run_all(args.results_dir, skip_asan=args.skip_asan)
    print("=" * 78)
    print("THERMAL REUSE EVIDENCE PIPELINE - GATE REPORT")
    print("=" * 78)
    for gate in report["gates"]:
        mark = "PASS" if gate["pass"] else "FAIL"
        print(f"[{mark}] {gate['gate']}")
        metric = gate["metric"]
        for key, value in metric.items():
            rendered = json.dumps(value, ensure_ascii=False)
            if len(rendered) > 220:
                rendered = rendered[:217] + "..."
            print(f"        - {key}: {rendered}")
    print("=" * 78)
    print(f"ALL GATES PASSED: {report['all_gates_passed']}")
    print(f"full report: {Path(args.results_dir) / 'thermal_report.json'}")
    return 0 if report["all_gates_passed"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", default=str(DEFAULT_RESULTS_DIR))
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("all", help="run every evidence stage")
    sub.add_parser("scenario", help="run the canonical seven-round sequence")

    timing = sub.add_parser("timing", help="construction-time reuse comparison")
    timing.add_argument("--nx", type=int, default=180)
    timing.add_argument("--ny", type=int, default=120)
    timing.add_argument("--micro-steps", type=int, default=4)
    timing.add_argument("--repeats", type=int, default=5)

    stress = sub.add_parser("stress", help="120-round memory/lifecycle stress")
    stress.add_argument("--rounds", type=int, default=120)
    stress.add_argument("--nx", type=int, default=72)
    stress.add_argument("--ny", type=int, default=54)

    asan = sub.add_parser("asan", help="build and run the native ASan probe")
    asan.add_argument("--rounds", type=int, default=120)

    recheck = sub.add_parser("recheck", help="re-check archived round data")
    recheck.add_argument("round_id", help="round id or 'all'")

    all_cmd = sub.choices["all"]
    all_cmd.add_argument("--skip-asan", action="store_true",
                        help="skip the native ASan stage")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    handlers = {
        "all": cmd_all,
        "scenario": cmd_scenario,
        "timing": cmd_timing,
        "stress": cmd_stress,
        "asan": cmd_asan,
        "recheck": cmd_recheck,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
