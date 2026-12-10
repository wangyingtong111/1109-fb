"""Tests for the position-aware window replay specification and client."""

from __future__ import annotations

import json
import random
import sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from window_replay import (  # noqa: E402
    InvalidReadRequest,
    ProgressSession,
    StopReason,
    WindowReader,
    check_evidence_file,
    generate_evidence_files,
    read_evidence,
    read_window,
    replay_widths,
    verify_trace,
)
from window_replay.cli import main as cli_main  # noqa: E402
from window_replay.demo import canonical_demo  # noqa: E402
from window_replay.evidence import build_records, validate_evidence_records  # noqa: E402
from window_replay.lean_bridge import LeanKernelVerifier, find_lean_executable  # noqa: E402


CANONICAL = [1, 2, 2, 3]


def test_canonical_four_list_uses_exact_positions_and_continues() -> None:
    reader = WindowReader(CANONICAL)
    first = reader.read(3, request_id="first")
    second = reader.read(1, request_id="second")
    third = reader.read(2, request_id="tail")

    assert first.requested_range == (0, 3)
    assert first.actual_range == (0, 3)
    assert second.requested_range == (3, 4)
    assert second.actual_range == (3, 4)
    assert third.requested_range == (4, 6)
    assert third.actual_range == (4, 4)

    assert first.items == (1, 2, 2)
    assert second.items == (3,)
    assert third.items == ()
    assert first.reason is StopReason.WINDOW_FILLED
    assert second.reason is StopReason.EXACT_TAIL
    assert third.reason is StopReason.AT_TAIL

    reports = [first, second, third]
    assert [report.actual_start for report in reports[1:]] == [
        reports[0].actual_stop,
        reports[1].actual_stop,
    ]
    assert [item for report in reports for item in report.items] == CANONICAL
    assert reader.cursor == 4
    assert reader.confirmed_items == tuple(CANONICAL)
    assert reader.verify_history().ok


def test_length_only_merge_can_hide_gap_and_duplicate_reread() -> None:
    first = read_window(CANONICAL, 0, 3)
    wrong_resume = read_window(CANONICAL, 1, 1)
    verification = verify_trace(CANONICAL, [first, wrong_resume])
    merged = [*first.items, *wrong_resume.items]

    assert merged == [1, 2, 2, 2]
    assert len(merged) == len(CANONICAL)
    assert Counter(merged) == {1: 1, 2: 3}
    assert Counter(CANONICAL) == {1: 1, 2: 2, 3: 1}
    assert wrong_resume.actual_start == 1
    assert wrong_resume.actual_stop == 2
    assert not verification.ok
    assert not verification.checks["positional_continuity"]
    assert not verification.checks["duplicate_counts_preserved"]
    assert not verification.checks["no_confirmed_position_reread"]


@pytest.mark.parametrize(
    ("start", "width", "expected_reason"),
    [
        (0, 0, StopReason.ZERO_WIDTH),
        (0, 4, StopReason.EXACT_TAIL),
        (2, 3, StopReason.SHORT_TAIL),
        (4, 2, StopReason.AT_TAIL),
        (5, 2, StopReason.BEYOND_TAIL),
    ],
)
def test_edge_states_have_separate_stop_reasons(
    start: int, width: int, expected_reason: StopReason
) -> None:
    report = read_window(CANONICAL, start, width)
    assert report.reason is expected_reason
    assert report.actual_stop == report.actual_start + report.actual_count
    if expected_reason in {
        StopReason.ZERO_WIDTH,
        StopReason.AT_TAIL,
        StopReason.BEYOND_TAIL,
    }:
        assert report.items == ()


def test_two_consecutive_empty_windows_keep_distinct_stop_reasons() -> None:
    reader = WindowReader(CANONICAL)
    reader.read(4)
    at_tail = reader.read(2, request_id="at-tail")
    zero_width = reader.read(0, request_id="zero")

    assert at_tail.items == ()
    assert zero_width.items == ()
    assert at_tail.reason is StopReason.AT_TAIL
    assert zero_width.reason is StopReason.ZERO_WIDTH
    assert at_tail.actual_stop == zero_width.actual_start == 4
    assert reader.cursor == 4
    assert reader.verify_history().ok

    demo = canonical_demo(kernel_confirmed=False)
    empty_demo = demo["two_consecutive_empty_windows"]
    assert empty_demo["both_empty"] is True
    assert empty_demo["stop_reasons"] == ["at_tail", "zero_width"]
    assert empty_demo["verification"]["ok"] is True


@pytest.mark.parametrize("seed", range(80))
def test_arbitrary_lists_and_widths_keep_continuous_order_and_counts(
    seed: int,
) -> None:
    rng = random.Random(seed)
    source = [rng.randrange(-3, 4) for _ in range(rng.randrange(0, 12))]
    widths = [rng.randrange(0, 8) for _ in range(rng.randrange(0, 12))]

    reader, reports, verification = replay_widths(source, widths)

    expected: list[int] = []
    cursor = 0
    for width in widths:
        expected.extend(source[cursor : cursor + width])
        cursor += min(width, max(0, len(source) - cursor))

    merged = [item for report in reports for item in report.items]
    assert merged == expected
    assert reader.cursor == cursor
    assert Counter(merged) == Counter(expected)
    assert verification.ok
    assert verification.checks["positional_continuity"]


def test_switching_to_smaller_width_still_continues_from_published_stop() -> None:
    source = [7, 7, 8, 9, 10]
    reader = WindowReader(source)
    large = reader.read(4)
    smaller = reader.read(1)
    smallest = reader.read(0)
    tail = reader.read(3)

    assert large.actual_range == (0, 4)
    assert smaller.actual_range == (4, 5)
    assert smallest.reason is StopReason.ZERO_WIDTH
    assert smallest.actual_range == (5, 5)
    assert tail.actual_range == (5, 5)
    assert tail.reason is StopReason.AT_TAIL
    assert [*large.items, *smaller.items] == source[:5]
    assert reader.verify_history().ok


def test_invalid_request_leaves_other_confirmed_progress_independent() -> None:
    session = ProgressSession(CANONICAL)
    first = session.read("a", 2)
    assert first.actual_stop == 2

    with pytest.raises(InvalidReadRequest):
        session.read("a", -1)
    with pytest.raises(InvalidReadRequest):
        session.read("a", 1.5)  # type: ignore[arg-type]
    with pytest.raises(InvalidReadRequest):
        session.reader("a").query_boundary(-1, 1)

    assert session.progress("a")["cursor"] == 2
    resumed = session.read("a", 1)
    assert resumed.actual_start == 2
    assert resumed.items == (2,)
    assert session.progress("a")["cursor"] == 3

    session.read("b", 4)
    assert session.progress("b")["cursor"] == 4
    assert session.reader("a").confirmed_items == (1, 2, 2)
    assert session.reader("b").confirmed_items == tuple(CANONICAL)
    assert session.all_progress()["a"]["cursor"] == 3
    assert session.all_progress()["b"]["cursor"] == 4


def test_evidence_file_is_compact_deterministic_and_valid(
    tmp_path: Path,
) -> None:
    output = tmp_path / "replay.jsonl"
    summary_path = tmp_path / "summary.json"

    summary = generate_evidence_files(
        count=25,
        output_path=output,
        summary_path=summary_path,
        seed=20261210,
        kernel_confirmed=True,
    )

    assert summary.replay_count == 25
    assert output.read_text(encoding="utf-8").count("\n") == 25
    records = read_evidence(output)
    validation = validate_evidence_records(records)

    assert validation["all_ok"]
    assert all(record["all_ok"] for record in records)
    assert all("items" not in record for record in records)
    assert all(
        "items" not in window
        for record in records
        for window in [*record["windows"], *record["boundary_queries"]]
    )

    for record in records:
        reasons = {
            window["reason"]
            for window in [*record["windows"], *record["boundary_queries"]]
        }
        assert {
            "zero_width",
            "exact_tail",
            "at_tail",
            "beyond_tail",
        }.issubset(reasons)

    checked = check_evidence_file(output)
    assert checked["all_ok"]
    written_summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert written_summary["sha256"] == summary.sha256
    assert cli_main(["check-evidence", str(output)]) == 0


def test_evidence_records_are_deterministic() -> None:
    first = build_records(12, seed=42, kernel_confirmed=True)
    second = build_records(12, seed=42, kernel_confirmed=True)
    assert first == second


@pytest.mark.skipif(
    find_lean_executable() is None,
    reason="Lean 4 toolchain is not available in PATH or known tool paths",
)
def test_lean_kernel_module_compiles_without_sorry() -> None:
    receipt = LeanKernelVerifier(timeout_seconds=180).verify(force=True)
    assert receipt.confirmed, receipt.error or receipt.output_excerpt
    assert receipt.lean_version is not None and "4.33" in receipt.lean_version
    axioms = {report["theorem"]: report["axioms"] for report in receipt.axiom_reports}
    assert "WindowReplay.runWidths_chain_continuous" in axioms
    assert "WindowReplay.switch_to_smaller_window_continuous" in axioms
    assert "WindowReplay.runWidths_complete_eq" in axioms
    assert all("sorryAx" not in axiom_text for axiom_text in axioms.values())

    lean_source = (ROOT / "formal" / "WindowReplay.lean").read_text(encoding="utf-8")
    assert "theorem adjacent_windows_continuous" in lean_source
    assert "theorem runWidths_chain_continuous" in lean_source
    assert "theorem switch_to_smaller_window_continuous" in lean_source
    assert "theorem runWidths_complete_eq" in lean_source
