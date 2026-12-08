#!/usr/bin/env python3
"""Verify structured CoqPyt progress with real coq-lsp and coqc sessions.

The driver uses CoqPyt's :class:`CoqLspClient` directly.  It opens the small
Coq fixtures in a temporary directory, queries ``proof/goals`` at the sentence
positions that observe each stopping point, freezes the structured reports in
a :class:`ProofProgressTracker`, closes each LSP session, and finally runs
independent ``coqc`` checks.  stdout is one JSON document.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

SAMPLE_DIR = Path(__file__).resolve().parent
REPO_ROOT = SAMPLE_DIR.parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from coqpyt.coq.lsp.client import CoqLspClient  # noqa: E402
from coqpyt.coq.lsp.structs import Position  # noqa: E402
from coqpyt.coq.progress import (  # noqa: E402
    ProofProgressTracker,
    ProgressStatus,
    progress_from_goal_answer,
)
from coqpyt.lsp.structs import (  # noqa: E402
    TextDocumentIdentifier,
    TextDocumentItem,
)


FIXTURES = [
    "exists_progress.v",
    "successor_reference.v",
    "abandon_progress.v",
    "proactive_exit.v",
    "next_short_theorem.v",
]

PROACTIVE_PARTIAL = """Lemma proactive_exit_short : 2 + 2 = 4.
Proof.
  intros.
"""


class Checks:
    def __init__(self) -> None:
        self.results: List[Dict[str, Any]] = []

    def expect(self, name: str, condition: bool, detail: Any = "") -> None:
        self.results.append(
            {"name": name, "passed": bool(condition), "detail": detail}
        )

    @property
    def passed(self) -> bool:
        return all(item["passed"] for item in self.results)


class LspSession:
    def __init__(self, workdir: Path, timeout: int, coq_lsp: str) -> None:
        self.workdir = workdir
        self.client = CoqLspClient(
            str(workdir.resolve().as_uri()),
            timeout=timeout,
            coq_lsp=coq_lsp,
        )
        self.goal_requests = 0
        self._original_goals = self.client.proof_goals

        def counted(text_document: TextDocumentIdentifier, position: Position):
            self.goal_requests += 1
            return self._original_goals(text_document, position)

        self.client.proof_goals = counted

    def open(self, path: Path) -> str:
        uri = path.resolve().as_uri()
        text = path.read_text(encoding="utf-8")
        self.client.didOpen(TextDocumentItem(uri, "coq", 1, text))
        document = self.client.get_document(TextDocumentIdentifier(uri))
        return uri, len(document.spans), document.completed.status

    def goals_report(
        self, uri: str, line: int, character: int, checkpoint_id: str
    ):
        answer = self.client.proof_goals(
            TextDocumentIdentifier(uri), Position(line, character)
        )
        return progress_from_goal_answer(answer, checkpoint_id)

    def diagnostics(self, uri: str) -> List[Dict[str, Any]]:
        return [
            {"severity": diagnostic.severity, "message": diagnostic.message}
            for diagnostic in self.client.lsp_endpoint.diagnostics.get(uri, [])
        ]

    def close(self) -> None:
        self.client.shutdown()
        self.client.exit()
        self.client.lsp_endpoint.join(timeout=3)

    def __enter__(self) -> "LspSession":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()


def normalize(text: str) -> str:
    return " ".join(text.split()).strip().lower()


def completion_is_complete(status: Any) -> bool:
    """Accept coq-lsp completion variants across 0.1.x and 0.2.x serializations."""
    if isinstance(status, (list, tuple)):
        return all(completion_is_complete(item) for item in status) and bool(status)
    if isinstance(status, dict):
        return completion_is_complete(status.get("status"))
    if not isinstance(status, str):
        return bool(status)
    return status.strip().lower() in {"yes", "complete", "completed", "success"}


def indentation(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def anchor_positions(lines: List[str], anchor: str) -> List[tuple[int, int]]:
    needle = normalize(anchor)
    matches = [index for index, line in enumerate(lines) if needle in normalize(line)]
    if not matches:
        raise RuntimeError(f"Anchor not found: {anchor}")
    index = matches[0]
    candidates: List[tuple[int, int]] = []
    for following in range(index + 1, len(lines)):
        if lines[following].strip():
            candidates.append((following, indentation(lines[following])))
            break
    candidates.append((index, indentation(lines[index])))
    if index == len(lines) - 1:
        candidates.append((len(lines), 0))
    unique = []
    for candidate in candidates:
        if candidate not in unique:
            unique.append(candidate)
    return unique


def observe_anchor(
    session: LspSession,
    uri: str,
    path: Path,
    anchor: str,
    checkpoint_id: str,
    predicate: Optional[Callable[[Any], bool]] = None,
) -> Dict[str, Any]:
    lines = path.read_text(encoding="utf-8").splitlines()
    reports = []
    used_position = None
    for line, character in anchor_positions(lines, anchor):
        report = session.goals_report(uri, line, character, checkpoint_id)
        reports.append(report)
        used_position = {"line": line, "character": character}
        if predicate is None or predicate(report):
            return {
                "report": report.to_dict(),
                "position": used_position,
                "anchor": anchor,
                "candidate_count": len(reports),
            }
    return {
        "report": reports[-1].to_dict(),
        "position": used_position,
        "anchor": anchor,
        "candidate_count": len(reports),
    }


def version_command(command: List[str]) -> Optional[str]:
    executable = command[0]
    if shutil.which(executable) is None:
        return None
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=15, check=False
        )
        return (result.stdout or result.stderr).strip().splitlines()[0]
    except (OSError, subprocess.SubprocessError, IndexError):
        return None


def run_coqc(workdir: Path, name: str, coqc: str, timeout: int) -> Dict[str, Any]:
    source = workdir / f"{name}.v"
    command = [coqc, "-Q", str(workdir), "ProofProgress", str(source)]
    started = time.perf_counter()
    try:
        result = subprocess.run(
            command,
            cwd=workdir,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env=os.environ.copy(),
        )
        return {
            "command": " ".join(command),
            "returncode": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "elapsed_ms": round((time.perf_counter() - started) * 1000),
        }
    except subprocess.TimeoutExpired as exc:
        return {
            "command": " ".join(command),
            "returncode": None,
            "stdout": exc.stdout or "",
            "stderr": (exc.stderr or "") + f"\ncoqc timed out after {timeout}s",
            "elapsed_ms": round((time.perf_counter() - started) * 1000),
            "timed_out": True,
        }


def verify_main(workdir: Path, timeout: int, coq_lsp: str, checks: Checks) -> Dict[str, Any]:
    path = workdir / "exists_progress.v"
    tracker = ProofProgressTracker(None)
    replay_deltas: List[int] = []
    with LspSession(workdir, timeout, coq_lsp) as session:
        uri, span_count, completion = session.open(path)
        active = observe_anchor(
            session,
            uri,
            path,
            "exists 1.",
            "main-active",
            lambda report: report.status == ProgressStatus.ACTIVE_GOALS
            and any("0 < 1" in item.goal_type for item in report.obligations),
        )
        shelved = observe_anchor(
            session,
            uri,
            path,
            "- reflexivity.",
            "main-shelved",
            lambda report: report.status == ProgressStatus.SHELVED_OBLIGATIONS
            and len(report.shelved_obligations) == 1
            and report.shelved_obligations[0].goal_type == "0 < 1",
        )
        ready = observe_anchor(
            session,
            uri,
            path,
            "repeat constructor.",
            "main-ready",
            lambda report: report.status == ProgressStatus.READY_TO_CLOSE,
        )
        for checkpoint in (active["report"], shelved["report"], ready["report"]):
            tracker.store(checkpoint["checkpoint_id"], _ReportView(checkpoint))
        requests_before_replays = session.goal_requests
        for _ in range(3):
            tracker.get("main-shelved")
        replay_request_delta = session.goal_requests - requests_before_replays
        goal_requests = session.goal_requests
        diagnostics = session.diagnostics(uri)

    old_after_close = tracker.get("main-shelved").to_dict()
    old_repeated = tracker.get("main-shelved").to_dict()
    checks.expect(
        "main active stop has a foreground 0 < 1 obligation",
        active["report"]["status"] == "active_goals"
        and any("0 < 1" in item["goal_type"] for item in active["report"]["obligations"]),
        active,
    )
    checks.expect(
        "main shelved stop has empty active area and one recoverable obligation",
        shelved["report"]["status"] == "shelved_obligations"
        and shelved["report"]["active_obligations"] == []
        and len(shelved["report"]["shelved_obligations"]) == 1
        and shelved["report"]["shelved_obligations"][0]["goal_type"] == "0 < 1"
        and shelved["report"]["shelved_obligations"][0]["recoverable"] is True,
        shelved,
    )
    checks.expect(
        "main ready stop can close with Qed and has no blockers",
        ready["report"]["status"] == "ready_to_close"
        and ready["report"]["can_close_with_qed"] is True
        and ready["report"]["kernel_blockers"] == [],
        ready,
    )
    checks.expect(
        "main Coq document completed without severity-one diagnostics",
        completion_is_complete(completion)
        and not [item for item in diagnostics if item["severity"] == 1],
        {"span_count": span_count, "completion": completion, "diagnostics": diagnostics},
    )
    checks.expect(
        "repeated checkpoint reads do not issue Coq goal requests",
        replay_request_delta == 0 and goal_requests == 3,
        {
            "goal_requests": goal_requests,
            "replay_request_delta": replay_request_delta,
            "replays": 3,
        },
    )
    checks.expect(
        "each main stop is resolved at its first anchored position",
        active["candidate_count"] == 1
        and shelved["candidate_count"] == 1
        and ready["candidate_count"] == 1,
        {
            "active_candidates": active["candidate_count"],
            "shelved_candidates": shelved["candidate_count"],
            "ready_candidates": ready["candidate_count"],
        },
    )
    checks.expect(
        "old shelved record remains historical after session close",
        old_after_close["status"] == "shelved_obligations"
        and old_after_close["shelved_obligations"][0]["goal_type"] == "0 < 1",
        old_after_close,
    )
    checks.expect("old checkpoint replay is stable", old_after_close == old_repeated)
    return {
        "uri": uri,
        "document_spans": span_count,
        "document_completed": completion,
        "diagnostics": diagnostics,
        "checkpoints": {
            "main-active": active["report"],
            "main-shelved": shelved["report"],
            "main-ready": ready["report"],
        },
        "positions": {
            "main-active": active["position"],
            "main-shelved": shelved["position"],
            "main-ready": ready["position"],
        },
        "goal_requests": goal_requests,
        "checkpoint_replay_rpc_delta": replay_request_delta,
        "old_shelved_record_after_close": old_after_close,
    }


class _ReportView:
    """Minimal object adapter so the tracker can store serialized reports."""

    def __init__(self, data: Dict[str, Any]) -> None:
        self._data = data

    def to_dict(self) -> Dict[str, Any]:
        return self._data


def verify_abandon(workdir: Path, timeout: int, coq_lsp: str, checks: Checks) -> Dict[str, Any]:
    path = workdir / "abandon_progress.v"
    with LspSession(workdir, timeout, coq_lsp) as session:
        uri, span_count, completion = session.open(path)
        observed = observe_anchor(
            session,
            uri,
            path,
            "- reflexivity.",
            "abandon-given-up",
            lambda report: report.status == ProgressStatus.GIVEN_UP_OBLIGATIONS
            and len(report.given_up_obligations) == 1
            and report.given_up_obligations[0].goal_type == "0 < 1",
        )
        diagnostics = session.diagnostics(uri)
        goal_requests = session.goal_requests
    report = observed["report"]
    checks.expect(
        "abandoned checkpoint is a non-recoverable given_up blocker",
        report["status"] == "given_up_obligations"
        and report["can_close_with_qed"] is False
        and len(report["given_up_obligations"]) == 1
        and report["given_up_obligations"][0]["goal_type"] == "0 < 1"
        and report["given_up_obligations"][0]["recoverable"] is False,
        observed,
    )
    checks.expect(
        "abandoned fixture has no fatal LSP diagnostic before Admitted",
        completion_is_complete(completion)
        and not [item for item in diagnostics if item["severity"] == 1],
        diagnostics,
    )
    return {
        "caller_conclusion": "ABANDONED_GIVEN_UP_ONLY_ADMITTED",
        "checkpoint": report,
        "position": observed["position"],
        "document_spans": span_count,
        "document_completed": completion,
        "diagnostics": diagnostics,
        "goal_requests": goal_requests,
    }


def verify_exit_and_next(
    workdir: Path, timeout: int, coq_lsp: str, checks: Checks
) -> Dict[str, Any]:
    partial_path = workdir / "proactive_exit_partial.v"
    partial_path.write_text(PROACTIVE_PARTIAL, encoding="utf-8")
    with LspSession(workdir, timeout, coq_lsp) as exit_session:
        exit_uri, exit_spans, exit_completion = exit_session.open(partial_path)
        exit_observed = observe_anchor(
            exit_session,
            exit_uri,
            partial_path,
            "intros.",
            "proactive-exit-active",
            lambda report: report.status == ProgressStatus.ACTIVE_GOALS
            and any("2 + 2 = 4" in item.goal_type for item in report.active_obligations),
        )
        exit_diagnostics = exit_session.diagnostics(exit_uri)
        exit_requests = exit_session.goal_requests

    exit_report = exit_observed["report"]
    checks.expect(
        "proactive exit returns distinct active-goal conclusion",
        exit_report["status"] == "active_goals"
        and exit_report["can_close_with_qed"] is False
        and any("2 + 2 = 4" in item["goal_type"] for item in exit_report["active_obligations"]),
        exit_observed,
    )

    next_path = workdir / "next_short_theorem.v"
    next_started = time.perf_counter()
    with LspSession(workdir, timeout, coq_lsp) as next_session:
        next_uri, next_spans, next_completion = next_session.open(next_path)
        next_observed = observe_anchor(
            next_session,
            next_uri,
            next_path,
            "exact I.",
            "next-ready",
            lambda report: report.status == ProgressStatus.READY_TO_CLOSE,
        )
        next_diagnostics = next_session.diagnostics(next_uri)
        next_requests = next_session.goal_requests
        next_elapsed_ms = round((time.perf_counter() - next_started) * 1000)

    next_report = next_observed["report"]
    checks.expect(
        "new CoqPyt session starts and verifies next short theorem after close",
        completion_is_complete(next_completion)
        and next_report["status"] == "ready_to_close"
        and not [item for item in next_diagnostics if item["severity"] == 1],
        {
            "report": next_report,
            "diagnostics": next_diagnostics,
            "elapsed_ms": next_elapsed_ms,
        },
    )
    return {
        "exit": {
            "caller_conclusion": "PROACTIVE_SESSION_EXIT_WITH_ACTIVE_GOALS",
            "checkpoint": exit_report,
            "position": exit_observed["position"],
            "document_spans": exit_spans,
            "document_completed": exit_completion,
            "diagnostics": exit_diagnostics,
            "goal_requests": exit_requests,
            "closed": True,
        },
        "next_short_theorem": {
            "checkpoint": next_report,
            "position": next_observed["position"],
            "document_spans": next_spans,
            "document_completed": next_completion,
            "diagnostics": next_diagnostics,
            "goal_requests": next_requests,
            "elapsed_ms": next_elapsed_ms,
            "new_session_after_close": True,
        },
    }


def build_payload(
    workdir: Path,
    timeout: int,
    coq_lsp: str,
    coqc: str,
    coqc_timeout: int,
) -> Dict[str, Any]:
    checks = Checks()
    main_result = verify_main(workdir, timeout, coq_lsp, checks)
    abandon_result = verify_abandon(workdir, timeout, coq_lsp, checks)
    lifecycle_result = verify_exit_and_next(workdir, timeout, coq_lsp, checks)

    coqc_results: Dict[str, Dict[str, Any]] = {}
    for fixture in FIXTURES:
        stem = Path(fixture).stem
        coqc_results[stem] = run_coqc(workdir, stem, coqc, coqc_timeout)

    checks.expect(
        "independent coqc accepts main existence lemma",
        coqc_results["exists_progress"]["returncode"] == 0,
        coqc_results["exists_progress"],
    )
    checks.expect(
        "independent coqc accepts successor referencing main lemma",
        coqc_results["successor_reference"]["returncode"] == 0,
        coqc_results["successor_reference"],
    )
    checks.expect(
        "independent coqc accepts abandoned admitted fixture",
        coqc_results["abandon_progress"]["returncode"] == 0,
        coqc_results["abandon_progress"],
    )
    checks.expect(
        "independent coqc accepts proactive-exit fixture source",
        coqc_results["proactive_exit"]["returncode"] == 0,
        coqc_results["proactive_exit"],
    )
    checks.expect(
        "independent coqc accepts next short theorem",
        coqc_results["next_short_theorem"]["returncode"] == 0,
        coqc_results["next_short_theorem"],
    )

    checkpoints = main_result["checkpoints"]
    conclusions = {
        "main_active_stop": "ACTIVE_GOALS",
        "main_shelved_stop": "SHELVED_OBLIGATIONS_RECOVERABLE",
        "main_ready_stop": "READY_TO_CLOSE_WITH_QED",
        "retrieved_main_proof": "RETRIEVED_SHELF_AND_QED_KERNEL_CHECKED",
        "abandoned_subgoal": abandon_result["caller_conclusion"],
        "proactive_exit": lifecycle_result["exit"]["caller_conclusion"],
        "successor_coqc_reference": "INDEPENDENT_COQC_SUCCESS",
    }
    return {
        "ok": checks.passed,
        "tool": "CoqPyt CoqLspClient + structured proof-progress",
        "environment": {
            "python": sys.version.split()[0],
            "platform": sys.platform,
            "coq_lsp": coq_lsp,
            "coq_lsp_version": version_command([coq_lsp, "--version"]),
            "coqc": coqc,
            "coqc_version": version_command([coqc, "--version"]),
            "sample_dir": str(SAMPLE_DIR),
            "workdir": str(workdir),
        },
        "caller_conclusions": conclusions,
        "three_stops": {
            "active": checkpoints["main-active"],
            "shelved": checkpoints["main-shelved"],
            "ready": checkpoints["main-ready"],
        },
        "main_session": main_result,
        "abandon_session": abandon_result,
        "lifecycle": lifecycle_result,
        "independent_coqc": coqc_results,
        "assertions": checks.results,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--timeout", type=int, default=90)
    parser.add_argument("--coqc-timeout", type=int, default=180)
    parser.add_argument("--coq-lsp", default=os.environ.get("COQ_LSP", "coq-lsp"))
    parser.add_argument("--coqc", default=os.environ.get("COQC", "coqc"))
    parser.add_argument("--keep-workdir", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    temp_dir = tempfile.TemporaryDirectory(prefix="coq-progress-sample-")
    workdir = Path(temp_dir.name)
    try:
        for fixture in FIXTURES:
            shutil.copy2(SAMPLE_DIR / fixture, workdir / fixture)
        payload = build_payload(
            workdir,
            timeout=args.timeout,
            coq_lsp=args.coq_lsp,
            coqc=args.coqc,
            coqc_timeout=args.coqc_timeout,
        )
        text = json.dumps(payload, ensure_ascii=False, indent=2, default=str)
        if args.output is not None:
            args.output.write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0 if payload["ok"] else 1
    finally:
        if args.keep_workdir:
            print(f"Kept workdir: {workdir}", file=sys.stderr)
        else:
            temp_dir.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
