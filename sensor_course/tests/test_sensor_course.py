from __future__ import annotations

import json

import pytest

from sensor_course.corpus import (
    ALL_PASSED,
    EMPTY,
    FAILED,
    PENDING,
    generate_cases,
    render_case_chunk,
)
from sensor_course.runner import (
    ANNOTATIONS_PATH,
    COURSE_HTML_PATH,
    EVIDENCE_LIMIT_BYTES,
    RESULTS_PATH,
    build_batch,
    reopen_case,
)


@pytest.fixture(scope="module")
def batch_report() -> dict:
    return build_batch(build_html=True)


def test_corpus_has_200_independent_deterministic_inputs() -> None:
    cases = generate_cases()
    assert len(cases) == 200
    assert len({case.case_id for case in cases}) == 200
    assert len({case.module_name for case in cases}) == 200

    expected_counts = {EMPTY: 20, ALL_PASSED: 79, FAILED: 81, PENDING: 20}
    counts = {status: 0 for status in expected_counts}
    for case in cases:
        counts[case.expected_status] += 1
        chunk = render_case_chunk(case)
        assert f"Module {case.module_name}." in chunk
        assert f'case_id : string := "{case.case_id}"' in chunk
        assert "Import SensorEvidence." in chunk

    assert counts == expected_counts

    empty = cases[0]
    assert empty.positions == ()
    assert empty.expected_boolean is True
    assert empty.expected_status == EMPTY

    failure = cases[2]
    assert failure.positions == (10, 11, 12)
    assert failure.expected_failure == 11
    assert failure.expected_status == FAILED

    pending = cases[3]
    assert pending.positions == (3, 7)
    assert pending.pending_position == 7
    assert pending.expected_status == PENDING


def test_batch_reports_and_performance_limits(batch_report: dict) -> None:
    assert batch_report["count"] == 200
    assert batch_report["all_cases_ok"] is True
    assert batch_report["observer_error_count"] == 0
    assert batch_report["within_time_limit"] is True
    assert batch_report["total_seconds"] <= 15.0
    assert batch_report["within_size_limit"] is True
    assert batch_report["evidence_bytes"] <= EVIDENCE_LIMIT_BYTES
    assert all(result["ok"] for result in batch_report["cases"])

    by_id = {result["case"]["case_id"]: result for result in batch_report["cases"]}
    assert by_id["case-0000"]["actual_report"] == {
        "case_id": "case-0000",
        "status": EMPTY,
        "bool": "true",
        "members": 0,
        "positions": (),
        "failure": None,
        "pending": None,
    }
    assert by_id["case-0001"]["actual_report"]["status"] == ALL_PASSED
    assert by_id["case-0001"]["actual_report"]["positions"] == (0, 1, 2)
    assert by_id["case-0004"]["actual_report"]["status"] == ALL_PASSED
    assert by_id["case-0004"]["actual_report"]["positions"] == (20, 21)
    assert by_id["case-0002"]["actual_report"]["status"] == FAILED
    assert by_id["case-0002"]["actual_report"]["failure"] == 11
    assert by_id["case-0003"]["actual_report"]["status"] == PENDING
    assert by_id["case-0003"]["actual_report"]["pending"] == 7
    assert by_id["case-0003"]["admitted_command"] is True


def test_annotation_artifacts_are_readable_and_small() -> None:
    annotations = json.loads(ANNOTATIONS_PATH.read_text(encoding="utf-8"))
    results = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))

    assert len(annotations) == 201
    assert len(results["cases"]) == 200
    assert ANNOTATIONS_PATH.stat().st_size < EVIDENCE_LIMIT_BYTES
    assert RESULTS_PATH.stat().st_size < EVIDENCE_LIMIT_BYTES

    core_group = annotations[0]
    assert any(fragment.get("_type") == "sentence" for fragment in core_group)


def test_course_html_keeps_equal_boolean_blocks_separate() -> None:
    assert COURSE_HTML_PATH.is_file()
    html = COURSE_HTML_PATH.read_text(encoding="utf-8")

    assert "SENSOR_REPORT|case-0000|EMPTY|bool=true|members=0|positions=empty" in html
    assert "SENSOR_REPORT|case-0001|ALL_PASSED|bool=true|members=3|positions=0,1,2" in html
    assert "SENSOR_REPORT|case-0004|ALL_PASSED|bool=true|members=2|positions=20,21" in html
    assert "SENSOR_REPORT|case-0002|FAILED|bool=false|members=3|positions=10,11,12|failure=11" in html
    assert "SENSOR_REPORT|case-0003|PENDING|bool=true|members=2|positions=3,7|failure=-|pending=7" in html
    assert html.count("alectryon-sentence") > 100
    assert "pending_member_evidence" in html
    assert "Admitted" in html


def test_reopen_confirmed_exercise_verifies_original_evidence() -> None:
    result = reopen_case("case-0001")
    assert result["ok"] is True
    assert result["observer_errors"] == []
    assert result["actual_report"]["case_id"] == "case-0001"
    assert result["actual_report"]["status"] == ALL_PASSED
    assert result["sentence_count"] > 10
