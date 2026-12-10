"""Tests for the versioned grouping/GCD reduction course."""

from __future__ import annotations

import json
import math
import os
import random
import subprocess
import sys
import time
from pathlib import Path

import pytest

from leanclient.grouping_course import (
    BOUNDARY_BOTH_ZERO,
    BOUNDARY_EQUAL,
    BOUNDARY_REDUCIBLE,
    BOUNDARY_REVERSED,
    BOUNDARY_RIGHT_ZERO,
    RECORD_SIZE_LIMIT_BYTES,
    BatchReport,
    DeclarationRegistry,
    GroupingCourse,
    analyze_grouping,
    batch_evaluate,
    coerce_pair,
    default_batch_inputs,
    evaluate_grouping,
    main,
    run_course,
)

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_canonical_24_18_has_equal_value_but_independent_states() -> None:
    result = evaluate_grouping(24, 18)

    assert result.value == result.gcd == 6
    assert result.proof_status == "verified"
    assert result.boundary == BOUNDARY_REDUCIBLE
    assert result.terminal is False
    assert result.can_continue is True
    assert result.proof is not None
    assert result.proof.left_equation == "24 = 4 × 6"
    assert result.proof.right_equation == "18 = 3 × 6"

    candidate = result.candidate
    assert candidate is not None
    assert candidate.pair == (18, 6)
    assert candidate.max_common_group_size == 6
    assert candidate.proof is not None
    assert candidate.proof.proof_id != result.proof.proof_id
    assert candidate.context_id == result.context_id
    assert result.transition is not None
    assert result.transition.before_proof_id == result.proof.proof_id
    assert result.transition.after_proof_id == candidate.proof.proof_id

    course = run_course(24, 18)
    assert [state.pair for state in course.states] == [(24, 18), (18, 6), (6, 0)]
    assert [state.max_common_group_size for state in course.states] == [6, 6, 6]

    final = course.final
    assert final.pair == (6, 0)
    assert final.boundary == BOUNDARY_RIGHT_ZERO
    assert final.terminal is True
    assert final.can_continue is False
    assert course.complete is True
    assert course.legal_reduction_count == 2

    proof_ids = {state.proof.proof_id for state in course.states if state.proof is not None}
    assert len(proof_ids) == 3
    for certificate in course.transitions:
        assert certificate.legal is True
        assert certificate.before_proof_id in proof_ids
        assert certificate.after_proof_id in proof_ids
        assert certificate.before_reference and certificate.after_reference
        assert (
            certificate.quotient * certificate.before_pair[1] + certificate.remainder
            == certificate.before_pair[0]
        )
        assert certificate.after_pair == (
            certificate.before_pair[1],
            certificate.remainder,
        )


@pytest.mark.parametrize(
    ("a", "b", "boundary", "value", "terminal", "can_continue"),
    [
        (6, 0, BOUNDARY_RIGHT_ZERO, 6, True, False),
        (12, 0, BOUNDARY_RIGHT_ZERO, 12, True, False),
        (5, 5, BOUNDARY_EQUAL, 5, True, False),
        (1, 1, BOUNDARY_EQUAL, 1, True, False),
        (18, 24, BOUNDARY_REVERSED, 6, False, True),
        (0, 6, BOUNDARY_REVERSED, 6, False, True),
        (0, 0, BOUNDARY_BOTH_ZERO, 0, True, False),
    ],
)
def test_explicit_boundary_families(
    a: int,
    b: int,
    boundary: str,
    value: int,
    terminal: bool,
    can_continue: bool,
) -> None:
    result = evaluate_grouping(a, b)
    assert result.boundary == boundary
    assert result.max_common_group_size == value
    assert result.terminal is terminal
    assert result.can_continue is can_continue
    assert result.explanation

    course = run_course(a, b)
    assert course.complete is True
    assert course.final.can_continue is False
    assert all(certificate.legal for certificate in course.transitions)


def test_reversed_order_is_normalized_without_claiming_a_shrink() -> None:
    result = evaluate_grouping(18, 24)
    assert result.transition is not None
    assert result.transition.kind == "orientation_normalization"
    assert result.transition.rule == "order_normalization_euclidean_zero_quotient"
    assert result.transition.strictly_smaller is False
    assert result.candidate is not None
    assert result.candidate.pair == (24, 18)
    assert result.candidate.max_common_group_size == 6

    course = run_course(18, 24)
    assert [state.pair for state in course.states] == [
        (18, 24),
        (24, 18),
        (18, 6),
        (6, 0),
    ]
    assert course.orientation_normalization_count == 1
    assert course.legal_reduction_count == 2
    assert course.terminal_reason == BOUNDARY_RIGHT_ZERO


def test_equal_pair_is_directly_terminal_without_fake_continuation() -> None:
    result = evaluate_grouping(42, 42)
    assert result.boundary == BOUNDARY_EQUAL
    assert result.proof is not None
    assert result.proof.left_groups == 1
    assert result.proof.right_groups == 1
    assert result.next_pair is None
    assert result.transition is None

    course = run_course(42, 42)
    assert len(course.states) == 1
    assert course.transitions == []
    assert course.terminal_reason == BOUNDARY_EQUAL
    assert course.final.max_common_group_size == 42


def test_both_zero_has_no_positive_proof_and_cannot_issue_candidate() -> None:
    result = analyze_grouping(0, 0)
    assert result.max_common_group_size == 0
    assert result.proof_status == "not_defined"
    assert result.proof is None
    assert result.next_pair is None
    assert result.transition is None

    course = run_course(0, 0)
    assert course.complete is True
    assert course.transitions == []
    record = course.compact_record()
    assert record["proof_id"] is None
    assert record["proof_reference"] is None
    assert record["boundary"] == BOUNDARY_BOTH_ZERO


def test_arbitrary_short_pairs_agree_with_gcd_and_certificates() -> None:
    cases = [
        (24, 18),
        (18, 24),
        (6, 0),
        (0, 6),
        (5, 5),
        (0, 0),
        (-24, 18),
        (24, -18),
        (-12, -18),
    ]
    rng = random.Random(77051)
    cases.extend((rng.randint(0, 500), rng.randint(0, 500)) for _ in range(500))

    for a, b in cases:
        course = run_course(a, b)
        expected = math.gcd(abs(a), abs(b))
        assert course.final.max_common_group_size == expected
        assert course.final.can_continue is False

        for state in course.states:
            if state.proof is not None:
                group_size = state.proof.group_size
                assert group_size == math.gcd(*state.pair)
                assert state.pair[0] % group_size == 0
                assert state.pair[1] % group_size == 0
                assert state.proof.left_groups == state.pair[0] // group_size
                assert state.proof.right_groups == state.pair[1] // group_size

        for certificate in course.transitions:
            assert certificate.legal is True
            assert all(certificate.conditions.values())
            assert math.gcd(*certificate.before_pair) == math.gcd(*certificate.after_pair)
            assert certificate.after_pair == (
                certificate.before_pair[1],
                certificate.remainder,
            )
            assert (
                certificate.quotient * certificate.before_pair[1] + certificate.remainder
                == certificate.before_pair[0]
            )


def test_three_hundred_inputs_meet_time_and_record_budget() -> None:
    inputs = default_batch_inputs(300)
    assert len(inputs) == 300

    started = time.perf_counter()
    report = batch_evaluate(inputs)
    wall_seconds = time.perf_counter() - started

    assert isinstance(report, BatchReport)
    assert report.count == 300
    assert wall_seconds < 10.0
    assert report.elapsed_seconds < 10.0
    assert report.within_time_limit is True
    assert report.record_bytes <= RECORD_SIZE_LIMIT_BYTES
    assert report.within_record_limit is True
    assert report.limits_satisfied is True
    assert report.all_complete is True
    assert len(report.records) == 300
    assert len(report) == 300
    assert report[0].input_pair == inputs[0]

    compact_bytes = len(
        json.dumps(report.records, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    )
    assert compact_bytes == report.record_bytes
    full_bytes = len(
        json.dumps(report.to_dict(include_conclusions=True), ensure_ascii=False, separators=(",", ":"))
        .encode("utf-8")
    )
    assert full_bytes <= RECORD_SIZE_LIMIT_BYTES

    for index, record in enumerate(report.records):
        assert record["index"] == index
        assert record["input"] == list(inputs[index])
        assert record["max_common_group_size"] == math.gcd(*inputs[index])
        assert record["proof_status"] in {"verified", "not_defined"}
        assert isinstance(record["can_continue"], bool)
        assert record["terminal"] is True
        assert record["complete"] is True


def test_batch_accepts_mixed_input_shapes_and_is_json_serializable() -> None:
    inputs = [
        (24, 18),
        {"a": 18, "b": 24},
        "6,0",
        [5, 5],
        {"left": 0, "right": 0},
        "12；18",
    ]
    report = batch_evaluate(inputs)
    assert [record["input"] for record in report.records] == [
        [24, 18],
        [18, 24],
        [6, 0],
        [5, 5],
        [0, 0],
        [12, 18],
    ]
    json.dumps(report.to_dict(include_conclusions=True), ensure_ascii=False)
    assert coerce_pair({"pair": "  49, 21 "}) == (49, 21)


def test_versioned_same_name_declarations_keep_input_ownership() -> None:
    registry = DeclarationRegistry()
    old_course = GroupingCourse(version="old-v1", declaration="same-name", registry=registry)
    new_course = GroupingCourse(version="new-v2", declaration="same-name", registry=registry)

    old_24_18 = old_course.evaluate(24, 18)
    later_terminal = new_course.evaluate(6, 0)
    new_24_18 = new_course.evaluate(24, 18)
    old_terminal = old_course.evaluate(6, 0)

    assert len(registry) == 4
    old_record = registry.get(24, 18, version="old-v1", name="same-name")
    new_terminal_record = registry.get(6, 0, version="new-v2", name="same-name")
    new_same_input_record = registry.get(24, 18, version="new-v2", name="same-name")
    old_terminal_record = registry.get(6, 0, version="old-v1", name="same-name")

    assert old_record is not None and old_record.sequence == 1
    assert old_record.input_pair == (24, 18)
    assert old_record.max_common_group_size == 6
    assert old_record.conclusion["input"] == [24, 18]
    assert old_record.conclusion["states"][0]["pair"] == [24, 18]
    assert old_record.conclusion["complete"] is True

    assert new_terminal_record is not None
    assert new_terminal_record.input_pair == (6, 0)
    assert new_terminal_record.max_common_group_size == 6
    assert new_same_input_record is not None and new_same_input_record.sequence == 3
    assert old_terminal_record is not None and old_terminal_record.sequence == 4

    assert old_24_18.states[0].proof is not None
    assert new_24_18.states[0].proof is not None
    assert old_24_18.states[0].proof.proof_id != new_24_18.states[0].proof.proof_id
    assert old_24_18.final.boundary == BOUNDARY_RIGHT_ZERO
    assert later_terminal.final.pair == (6, 0)
    assert old_terminal.final.boundary == BOUNDARY_RIGHT_ZERO

    # A later terminal query for another input must not replace the old input key.
    assert registry.get(24, 18, version="old-v1", name="same-name") == old_record
    independent_course = GroupingCourse(version="old-v1", declaration="same-name")
    assert independent_course.get_record(24, 18) is None


def test_registry_records_are_independent_snapshots() -> None:
    registry = DeclarationRegistry()
    course = GroupingCourse(registry=registry)
    conclusion = course.evaluate(24, 18)
    record = registry.get(24, 18)
    assert record is not None

    conclusion.states.append(analyze_grouping(1, 1))
    assert len(record.conclusion["states"]) == 3

    returned = registry.get(24, 18)
    assert returned is not None
    returned.conclusion["input"] = [999, 999]
    assert registry.get(24, 18).conclusion["input"] == [24, 18]


def test_cli_eval_and_confirm_entries(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    exit_code = main(["eval", "24", "18"])
    output = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert output["max_common_group_size"] == 6
    assert output["can_continue"] is True
    assert output["boundary"] == BOUNDARY_REDUCIBLE

    records_path = tmp_path / "records.json"
    report_path = tmp_path / "report.json"
    exit_code = main(
        [
            "batch",
            "--count",
            "30",
            "--records-out",
            str(records_path),
            "--output",
            str(report_path),
            "--strict-limits",
        ]
    )
    assert exit_code == 0
    capsys.readouterr()
    records = json.loads(records_path.read_text(encoding="utf-8"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert len(records) == 30
    assert report["count"] == 30
    assert report["limits_satisfied"] is True

    exit_code = main(["confirm", "--batch-count", "30"])
    confirmed = json.loads(capsys.readouterr().out)
    assert exit_code == 0
    assert confirmed["confirmed"] is True
    assert confirmed["canonical"]["max_common_group_size"] == 6
    assert confirmed["batch"]["count"] == 30


def test_python_module_and_root_course_entry_subprocesses() -> None:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    package_proc = subprocess.run(
        [sys.executable, "-m", "leanclient", "eval", "24", "18"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=20,
        env=env,
        check=False,
    )
    assert package_proc.returncode == 0, package_proc.stderr
    package_payload = json.loads(package_proc.stdout)
    assert package_payload["max_common_group_size"] == 6
    assert package_payload["can_continue"] is True

    module_proc = subprocess.run(
        [sys.executable, "-m", "leanclient.course", "eval", "6", "0"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=20,
        env=env,
        check=False,
    )
    assert module_proc.returncode == 0, module_proc.stderr
    module_payload = json.loads(module_proc.stdout)
    assert module_payload["max_common_group_size"] == 6
    assert module_payload["can_continue"] is False

    root_proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "course.py"), "eval", "18", "24"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=20,
        env=env,
        check=False,
    )
    assert root_proc.returncode == 0, root_proc.stderr
    root_payload = json.loads(root_proc.stdout)
    assert root_payload["boundary"] == BOUNDARY_REVERSED
    assert root_payload["max_common_group_size"] == 6
