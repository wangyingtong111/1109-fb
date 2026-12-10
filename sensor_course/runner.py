"""Run the 200-case Alectryon/Sertop evidence batch and extract results."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Optional

from .corpus import (
    SensorCase,
    generate_cases,
    parse_report_line,
    render_case_chunk,
    write_corpus,
)

ROOT = Path(__file__).resolve().parents[1]
COURSE_DIR = ROOT / "sensor_course"
BUILD_DIR = COURSE_DIR / "build"
CORE_PATH = COURSE_DIR / "SensorAvailability.v"
CORPUS_PATH = BUILD_DIR / "corpus.json"
CHUNKS_PATH = BUILD_DIR / "corpus.chunks.json"
ANNOTATIONS_PATH = BUILD_DIR / "alectryon-annotations.json"
RESULTS_PATH = BUILD_DIR / "results.json"
COURSE_RST_PATH = COURSE_DIR / "course.rst"
COURSE_HTML_PATH = BUILD_DIR / "course.html"

MIB = 1024 * 1024
TIME_LIMIT_SECONDS = 15.0
EVIDENCE_LIMIT_BYTES = 12 * MIB


class RecordingObserver:
    def __init__(self) -> None:
        self.notifications: list[Any] = []
        self.exit_code = 0

    def notify(self, obj: Any, message: str, location: Any, level: int) -> None:
        self.exit_code = max(self.exit_code, level)
        self.notifications.append(
            {"message": message, "level": level, "location": str(location)}
        )


def prepare_rocq_environment() -> None:
    """Use the prepared Rocq library layout with relative library paths.

    The GSB Rocq launcher computes ``COQLIB`` relative to the current checkout.
    Sertop and VsRocq reject the absolute environment value in this prepared
    Windows toolchain with ``Synterp.UnmappedLibrary``.
    """
    toolchain_root: Optional[Path] = None
    environment_path = ROOT / ".gsb-environment.json"
    if environment_path.is_file():
        try:
            metadata = json.loads(environment_path.read_text(encoding="utf-8"))
            toolchain_root = Path(metadata["toolchain_root"])
        except (json.JSONDecodeError, KeyError, OSError):
            toolchain_root = None

    candidates: list[Path] = []
    if os.environ.get("COQLIB"):
        candidates.append(Path(os.environ["COQLIB"]))
    if toolchain_root is not None:
        candidates.append(toolchain_root / "rocq" / "lib" / "coq")
    coqc = shutil.which("coqc")
    if coqc is not None:
        candidates.append(Path(coqc).resolve().parents[1] / "lib" / "coq")

    coq_lib = next((path for path in candidates if (path / "theories").is_dir()), None)
    if coq_lib is None:
        raise RuntimeError("Could not locate the prepared Rocq Coq library")

    coq_core_value = os.environ.get("COQCORELIB")
    coq_core = Path(coq_core_value) if coq_core_value else coq_lib.parent / "coq-core"
    if not coq_core.exists():
        coq_core = coq_lib.parent / "coq-core"

    cwd = Path.cwd()
    os.environ["COQLIB"] = os.path.relpath(coq_lib, cwd)
    os.environ["COQCORELIB"] = os.path.relpath(coq_core, cwd)

    rocq_bin = coq_lib.parent.parent / "bin"
    if rocq_bin.is_dir() and str(rocq_bin) not in os.environ.get("PATH", ""):
        os.environ["PATH"] = f"{rocq_bin}{os.pathsep}{os.environ.get('PATH', '')}"


def run_sertop_chunks(
    chunks: list[str], *, fpath: str = "corpus-batch.v"
) -> tuple[list[list[Any]], RecordingObserver, float]:
    prepare_rocq_environment()

    from alectryon.serapi import SerAPI

    observer = RecordingObserver()
    driver = SerAPI(fpath=BUILD_DIR / fpath)
    driver.observer = observer

    started = time.perf_counter()
    annotated = driver.annotate(chunks)
    elapsed = time.perf_counter() - started
    return annotated, observer, elapsed


def summarize_chunk(fragments: list[Any]) -> dict[str, Any]:
    messages: list[str] = []
    source_parts: list[str] = []
    sentence_count = 0
    goal_count = 0
    admitted_command = False
    error_messages: list[str] = []

    for fragment in fragments:
        type_name = type(fragment).__name__
        if type_name == "Sentence":
            sentence_count += 1
            source_parts.append(fragment.contents)
            if "Admitted." in fragment.contents:
                admitted_command = True
            goal_count += len(fragment.goals)
            for message in fragment.messages:
                messages.append(message.contents)
                if "Error:" in message.contents or "ERROR/" in message.contents:
                    error_messages.append(message.contents)
        elif type_name == "Text":
            source_parts.append(fragment.contents)

    joined_messages = "\n".join(messages)
    report = parse_report_line(joined_messages)
    return {
        "report": report,
        "message_text": joined_messages,
        "source": "\n".join(source_parts),
        "sentence_count": sentence_count,
        "goal_count": goal_count,
        "admitted_command": admitted_command,
        "error_messages": error_messages,
    }


def validate_case(case: SensorCase, summary: dict[str, Any]) -> dict[str, Any]:
    report = summary["report"]
    checks: dict[str, bool] = {}

    checks["report_present"] = report is not None
    if report is not None:
        checks["case_id_matches"] = report.get("case_id") == case.case_id
        checks["status_matches"] = report.get("status") == case.expected_status
        checks["boolean_matches"] = report.get("bool") == ("true" if case.expected_boolean else "false")
        checks["member_count_matches"] = report.get("members") == len(case.positions)
        checks["positions_match"] = report.get("positions") == case.positions
        checks["failure_matches"] = report.get("failure") == case.expected_failure
        checks["pending_matches"] = report.get("pending") == case.pending_position
    else:
        checks.update(
            {
                "case_id_matches": False,
                "status_matches": False,
                "boolean_matches": False,
                "member_count_matches": False,
                "positions_match": False,
                "failure_matches": False,
                "pending_matches": False,
            }
        )

    checks["has_annotated_sentences"] = summary["sentence_count"] > 0
    checks["no_error_message"] = not summary["error_messages"]
    checks["pending_has_open_admission"] = (
        case.expected_status != "PENDING" or summary["admitted_command"]
    )
    checks["confirmed_case_has_no_admission"] = (
        case.expected_status == "PENDING" or not summary["admitted_command"]
    )

    return {
        "case": case.to_dict(),
        "actual_report": report,
        "sentence_count": summary["sentence_count"],
        "goal_count": summary["goal_count"],
        "admitted_command": summary["admitted_command"],
        "checks": checks,
        "ok": all(checks.values()),
    }


def render_course_rst(cases: list[SensorCase]) -> str:
    selected_sequences = [0, 1, 4, 2, 3]
    selected = [next(case for case in cases if case.sequence == sequence) for sequence in selected_sequences]
    core_indented = "\n".join(
        ("   " + line if line else "") for line in CORE_PATH.read_text(encoding="utf-8").splitlines()
    )

    blocks: list[str] = [
        "Sensor Position Availability Evidence",
        "======================================",
        "",
        "The Boolean interface uses `forallb` and therefore returns true for both an",
        "empty list and a non-empty list in which every sensor is ready.  The course",
        "keeps that Boolean reading unchanged, but adds separate kernel-checked",
        "evidence for member presence, a concrete failing position, and an unfinished",
        "claim.",
        "",
        "The shared generic model is loaded once.  Each following block has its own",
        "case identifier, member list, readiness match, report, and certificates;",
        "equal Boolean readings never share a member list or proof premises.",
        "",
        "Generic evidence model",
        "----------------------",
        "",
        ".. coq::",
        "",
        core_indented,
        "",
        "Empty input: the Boolean result remains true, while the report is EMPTY and",
        "the proposition `Observation` is impossible.",
        "",
        ".. coq::",
        "",
        "\n".join("   " + line if line else "" for line in render_case_chunk(selected[0]).splitlines()),
        "",
        "All-ready block A: three existing positions receive reusable observation and",
        "next-stage evidence.",
        "",
        ".. coq:: unfold",
        "",
        "\n".join("   " + line if line else "" for line in render_case_chunk(selected[1]).splitlines()),
        "",
        "All-ready block B: a different member list with the same Boolean true uses its",
        "own membership proofs and next-stage certificate.",
        "",
        ".. coq:: unfold",
        "",
        "\n".join("   " + line if line else "" for line in render_case_chunk(selected[2]).splitlines()),
        "",
        "Invalid input: the report names the actual existing position whose reading",
        "is false and produces a `MissingCondition` certificate.",
        "",
        ".. coq:: unfold",
        "",
        "\n".join("   " + line if line else "" for line in render_case_chunk(selected[3]).splitlines()),
        "",
        "Pending claim: other paragraphs remain fully checked; this member's evidence",
        "declaration is explicitly left admitted and can be reopened independently.",
        "",
        ".. coq:: unfold",
        "",
        "\n".join("   " + line if line else "" for line in render_case_chunk(selected[4]).splitlines()),
        "",
        "The deterministic 200-case batch is reproduced by `python -m sensor_course build`.",
        "Its extracted reports and Alectryon annotations are written under",
        "`sensor_course/build`.",
        "",
    ]
    return "\n".join(blocks)


def build_course_html(timeout: int = 45) -> dict[str, Any]:
    prepare_rocq_environment()
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "alectryon",
        str(COURSE_RST_PATH),
        "--frontend",
        "rst",
        "--backend",
        "webpage",
        "--coq-driver",
        "sertop",
        "--cache-directory",
        str(BUILD_DIR / "cache-course"),
        "--long-line-threshold",
        "0",
        "--output",
        str(COURSE_HTML_PATH),
    ]
    started = time.perf_counter()
    process = subprocess.run(
        command,
        cwd=ROOT,
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    return {
        "command": " ".join(command),
        "returncode": process.returncode,
        "elapsed_seconds": time.perf_counter() - started,
        "stdout": process.stdout[-4000:],
        "stderr": process.stderr[-8000:],
        "html_exists": COURSE_HTML_PATH.is_file(),
        "html_bytes": COURSE_HTML_PATH.stat().st_size if COURSE_HTML_PATH.is_file() else 0,
    }


def build_batch(*, render_course: bool = True, build_html: bool = True) -> dict[str, Any]:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    cases = generate_cases()
    write_corpus(CORPUS_PATH, cases)

    core_source = CORE_PATH.read_text(encoding="utf-8")
    case_chunks = [render_case_chunk(case) for case in cases]
    chunks = [core_source, *case_chunks]
    CHUNKS_PATH.write_text(json.dumps(chunks, ensure_ascii=False, indent=2), encoding="utf-8")
    COURSE_RST_PATH.write_text(render_course_rst(cases), encoding="utf-8")

    total_started = time.perf_counter()
    annotated, observer, annotation_seconds = run_sertop_chunks(chunks)

    from alectryon.json import PlainSerializer

    encoded_annotations = PlainSerializer.encode(annotated)
    ANNOTATIONS_PATH.write_text(
        json.dumps(encoded_annotations, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    results = [
        validate_case(case, summarize_chunk(annotated[index + 1]))
        for index, case in enumerate(cases)
    ]
    total_seconds = time.perf_counter() - total_started

    status_counts: dict[str, int] = {}
    for result in results:
        status = result["case"]["expected_status"]
        status_counts[status] = status_counts.get(status, 0) + 1

    course_report: Optional[dict[str, Any]] = None
    if render_course and build_html:
        course_report = build_course_html()

    observer_errors = [
        notification for notification in observer.notifications if notification["level"] >= 3
    ]
    prover_clean = observer.exit_code < 3 and not observer_errors

    def measure_evidence() -> dict[str, Any]:
        paths = [
            CORPUS_PATH,
            CHUNKS_PATH,
            ANNOTATIONS_PATH,
            RESULTS_PATH,
            COURSE_RST_PATH,
            COURSE_HTML_PATH,
        ]
        paths.extend(path for path in BUILD_DIR.glob("alectryon.*") if path.is_file())
        unique_paths = list(dict.fromkeys(path for path in paths if path.is_file()))
        evidence_bytes = sum(path.stat().st_size for path in unique_paths)
        return {
            "evidence_bytes": evidence_bytes,
            "evidence_limit_bytes": EVIDENCE_LIMIT_BYTES,
            "within_size_limit": evidence_bytes <= EVIDENCE_LIMIT_BYTES,
            "evidence_files": [
                {"path": str(path.relative_to(ROOT)), "bytes": path.stat().st_size}
                for path in unique_paths
            ],
        }

    report = {
        "count": len(cases),
        "seed": 20261211,
        "annotation_seconds": annotation_seconds,
        "total_seconds": total_seconds,
        "time_limit_seconds": TIME_LIMIT_SECONDS,
        "within_time_limit": total_seconds <= TIME_LIMIT_SECONDS,
        "status_counts": status_counts,
        "all_cases_ok": all(result["ok"] for result in results) and prover_clean,
        "observer_exit_code": observer.exit_code,
        "observer_error_count": len(observer_errors),
        "observer_error_samples": observer_errors[:10],
        "course_html": course_report,
        "cases": results,
    }
    RESULTS_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    report.update(measure_evidence())
    RESULTS_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    return report


def reopen_case(case_id: str) -> dict[str, Any]:
    cases = {case.case_id: case for case in generate_cases()}
    if case_id not in cases:
        raise KeyError(f"Unknown case id {case_id!r}; expected one of {sorted(cases)[:5]}...")
    case = cases[case_id]
    chunks = [CORE_PATH.read_text(encoding="utf-8"), render_case_chunk(case)]
    annotated, observer, elapsed = run_sertop_chunks(chunks, fpath=f"reopen-{case_id}.v")
    summary = summarize_chunk(annotated[1])
    result = validate_case(case, summary)
    result["observer_errors"] = [
        notification for notification in observer.notifications if notification["level"] >= 3
    ]
    result["reopen_seconds"] = elapsed
    result["standalone_chunk_count"] = len(chunks)
    result["ok"] = result["ok"] and not result["observer_errors"]
    return result


def main(argv: Optional[list[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Build and verify the sensor evidence course.")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("build", help="Generate corpus, annotate 200 cases, and render course HTML.")
    reopen_parser = subparsers.add_parser("reopen", help="Re-run one confirmed short exercise standalone.")
    reopen_parser.add_argument("case_id")
    verify_parser = subparsers.add_parser("verify", help="Build the batch and assert all acceptance limits.")

    args = parser.parse_args(argv)
    if args.command == "reopen":
        result = reopen_case(args.case_id)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1

    report = build_batch(build_html=(args.command == "build"))
    print(json.dumps({key: value for key, value in report.items() if key != "cases"}, ensure_ascii=False, indent=2))
    if args.command == "verify":
        if not report["all_cases_ok"] or not report["within_time_limit"] or not report["within_size_limit"]:
            return 1
    return 0 if report["all_cases_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
