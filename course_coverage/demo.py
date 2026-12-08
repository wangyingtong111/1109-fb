"""One-command end-to-end demonstration and self-check of the task scenarios."""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

from .analyzer import analyze_file, analyze_source
from .cache import PrefixCache


REPO_ROOT = Path(__file__).resolve().parent.parent
COURSE_DIR = REPO_ROOT / "course"
BUILD_DIR = REPO_ROOT / "build"


def _target(report: dict, query: str) -> dict:
    for target in report.get("targets", []):
        if target.get("query") == query:
            return target
    raise AssertionError(f"target {query!r} missing from report")


def _match(report: dict, query: str, qualified: str) -> dict:
    target = _target(report, query)
    for match in target.get("matches", []):
        if match.get("qualified_name") == qualified:
            return match
    raise AssertionError(f"qualified {qualified!r} missing under query {query!r}")


def _span(report: dict, name: str) -> dict:
    for span in report["spans"]:
        if span.get("name") == name:
            return span
    raise AssertionError(f"span {name!r} missing")


def run_demo(*, verbose: bool = True, cache_dir: str | Path | None = None) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def record(name: str, ok: bool, detail: str) -> bool:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})
        if verbose:
            print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")
        return ok

    cache_root = Path(cache_dir) if cache_dir else (
        BUILD_DIR / f"demo-cache-{uuid.uuid4().hex[:8]}"
    )
    cache = PrefixCache(cache_dir=cache_root)
    reports: dict[str, dict] = {}

    main_report = analyze_file(
        COURSE_DIR / "bounded_count_course.v",
        targets=[
            "warmup_reflexivity",
            "step_stays_within_bound",
            "exercise_broken_advance",
            "successor_double_zero",
            "successor_identity",
            "successor_add_assoc_small",
            "CourseAlpha.bounded_step",
            "CourseBeta.bounded_step",
        ],
        cache=cache,
    )
    reports["main_course"] = main_report

    record(
        "main.new_lemma_checked",
        _target(main_report, "step_stays_within_bound")["status"] == "checked",
        "step_stays_within_bound is reported checked by this run",
    )
    warm = _span(main_report, "warmup_reflexivity")
    record("main.warmup_checked", warm["status"] == "checked", f"warmup status={warm['status']}")

    computes = [s for s in main_report["spans"] if s["kind"] == "compute"]
    results = [s.get("execution_result") or "" for s in computes]
    record(
        "main.compute_results_recorded",
        any("14" in r for r in results) and any("6" in r for r in results)
        and any("false" in r for r in results),
        f"compute results={results}",
    )

    broken = _span(main_report, "exercise_broken_advance")
    stop = main_report["run"].get("stop") or {}
    record(
        "main.error_stop_attributed",
        broken["status"] == "error" and stop.get("qualified_name") == "exercise_broken_advance",
        f"broken status={broken['status']} stop_line={stop.get('line')} "
        f"message={stop.get('message', '')[:80]}",
    )
    for successor in ("successor_double_zero", "successor_identity", "successor_add_assoc_small"):
        span = _span(main_report, successor)
        record(
            f"main.{successor}_not_accessed",
            span["status"] == "not_accessed" and span.get("coverage_reason") == "after_error_stop",
            f"{successor} status={span['status']} reason={span.get('coverage_reason')}",
        )
    record(
        "main.module_qualified_results",
        _match(main_report, "CourseAlpha.bounded_step", "CourseAlpha.bounded_step")["status"] == "checked"
        and _match(main_report, "CourseBeta.bounded_step", "CourseBeta.bounded_step")["status"] == "checked",
        "CourseAlpha/Beta.bounded_step each checked under qualified names",
    )
    tail_interval = [
        i for i in main_report["intervals"]
        if i["status"] == "not_accessed" and i.get("reason") == "after_error_stop"
    ]
    record("main.unvisited_interval_reported", bool(tail_interval),
           f"intervals={[(i['status'], i['start_line'], i['end_line']) for i in main_report['intervals']]}")

    contrast_report = analyze_file(
        COURSE_DIR / "module_contrast.v",
        targets=["bounded_step", "ModuleA.bounded_step", "ModuleB.bounded_step"],
        cache=cache,
    )
    reports["module_contrast"] = contrast_report
    bare = _target(contrast_report, "bounded_step")
    record(
        "contrast.same_name_two_namespaces_both_checked",
        bare.get("ambiguous") is True
        and {m["qualified_name"]: m["status"] for m in bare["matches"]}
        == {"ModuleA.bounded_step": "checked", "ModuleB.bounded_step": "checked"},
        f"bare bounded_step matches={[(m['qualified_name'], m['status']) for m in bare['matches']]}",
    )

    split_report = analyze_file(
        COURSE_DIR / "module_contrast_split.v",
        targets=["bounded_step", "SplitAlpha.bounded_step", "SplitBeta.bounded_step"],
        cache=cache,
    )
    reports["module_contrast_split"] = split_report
    alpha = _match(split_report, "SplitAlpha.bounded_step", "SplitAlpha.bounded_step")
    beta = _match(split_report, "SplitBeta.bounded_step", "SplitBeta.bounded_step")
    record(
        "split.only_visited_namespace_checked",
        alpha["status"] == "checked" and beta["status"] == "not_accessed",
        f"SplitAlpha={alpha['status']} SplitBeta={beta['status']} "
        f"stop={split_report['run'].get('stop', {}).get('name')}",
    )
    bare_split = _target(split_report, "bounded_step")
    record(
        "split.bare_name_keeps_per_namespace_results",
        {m["qualified_name"]: m["status"] for m in bare_split["matches"]}
        == {"SplitAlpha.bounded_step": "checked", "SplitBeta.bounded_step": "not_accessed"},
        f"bare matches={[(m['qualified_name'], m['status']) for m in bare_split['matches']]}",
    )

    version_reports: dict[str, dict] = {}
    shas: dict[str, str] = {}
    for version in ("span_pass", "span_fail", "span_recover"):
        report = analyze_file(
            COURSE_DIR / "versions" / f"{version}.v",
            targets=["tail_target", "broken_step", "warm_step"],
            cache=cache,
        )
        version_reports[version] = report
        shas[version] = report["source"]["sha256"]
        reports[f"versions.{version}"] = report

    pass_tail = _match(version_reports["span_pass"], "tail_target", "tail_target")
    fail_tail = _match(version_reports["span_fail"], "tail_target", "tail_target")
    recover_tail = _match(version_reports["span_recover"], "tail_target", "tail_target")
    fail_broken = _match(version_reports["span_fail"], "broken_step", "broken_step")
    recover_broken = _match(version_reports["span_recover"], "broken_step", "broken_step")
    record("versions.pass_tail_checked", pass_tail["status"] == "checked",
           f"span_pass tail={pass_tail['status']}")
    record("versions.fail_tail_not_accessed", fail_tail["status"] == "not_accessed",
           f"span_fail tail={fail_tail['status']}")
    record("versions.fail_broken_error", fail_broken["status"] == "error",
           f"span_fail broken={fail_broken['status']}")
    record("versions.recover_tail_checked_fresh", recover_tail["status"] == "checked",
           f"span_recover tail={recover_tail['status']}")
    record("versions.recover_broken_checked", recover_broken["status"] == "checked",
           f"span_recover broken={recover_broken['status']}")
    record(
        "versions.distinct_content_hashes",
        len(set(shas.values())) == 3,
        f"shas={ {k: v[:12] for k, v in shas.items()} }",
    )
    cache_reports = [r["run"]["cache"] for r in version_reports.values()]
    record(
        "versions.no_cache_hit_across_versions",
        all(c.get("hits", 0) == 0 and c.get("lookups", 0) == 1 for c in cache_reports),
        f"per-run cache stats={cache_reports}",
    )

    ok = all(check["ok"] for check in checks)
    result = {"ok": ok, "checks": checks, "reports": reports, "source_shas": shas}
    try:
        BUILD_DIR.mkdir(exist_ok=True)
        (BUILD_DIR / "demo_report.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except OSError:
        pass
    if verbose:
        print("")
        print(f"Demo result: {'ALL CHECKS PASSED' if ok else 'FAILURES PRESENT'} "
              f"({sum(c['ok'] for c in checks)}/{len(checks)})")
    return result
