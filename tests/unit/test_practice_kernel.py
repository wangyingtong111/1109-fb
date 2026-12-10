"""Tests for the versioned signed-range practice kernel."""

from __future__ import annotations

import copy
import json
from fractions import Fraction

import pytest

import leanclient as lc
from leanclient.practice_page import PracticePage as PracticePageAlias
from leanclient.practice import (
    DEFAULT_EVIDENCE_LIMIT_BYTES,
    DEFAULT_QUERY_LIMIT_SECONDS,
    MeasurementKernel,
    PracticePage,
    evaluate,
    evaluate_segment,
    run_batch,
)


pytestmark = pytest.mark.unit


def _segment(segment_id: str, delta: int, upper: int, *, lower: int = 0) -> dict:
    return {
        "segment_id": segment_id,
        "delta": delta,
        "range": {"range_id": f"range-{segment_id}", "lower": lower, "upper": upper},
    }


def test_four_boundary_outcomes_match_exact_input() -> None:
    equal = evaluate_segment(_segment("equal", 3, 3))
    strict = evaluate_segment(_segment("strict", 3, 5))
    zero = evaluate_segment(
        {"segment_id": "zero", "delta": 0, "range": {"lower": -1, "upper": 1}}
    )
    insufficient = evaluate_segment({"segment_id": "missing-range", "delta": 2})

    assert equal["status"] == "equal"
    assert equal["outcome"] == "equal"
    assert equal["comparison"] == 0
    assert equal["upper_bound"] == Fraction(3)
    assert equal["at_upper_bound"] is True
    assert equal["sign"] == 1
    assert equal["symbol"] == "+"

    assert strict["status"] == "strict_less"
    assert strict["comparison"] == -1
    assert strict["upper_bound"] == Fraction(5)
    assert strict["at_upper_bound"] is False

    decimal_sample = evaluate_segment(
        {
            "segment_id": "decimal",
            "delta": "0.1",
            "range": {"lower": "0", "upper": "0.2"},
        }
    )
    assert decimal_sample["delta"] == Fraction(1, 10)
    assert decimal_sample["status"] == "strict_less"

    assert zero["status"] == "zero_segment"
    assert zero["is_zero_segment"] is True
    assert zero["sign"] == 0
    assert zero["symbol"] == "0"
    assert zero["segment_attribution"]["range_id"] == "range-zero"

    assert insufficient["status"] == "insufficient_conditions"
    assert insufficient["legal"] is False
    assert insufficient["upper_bound"] is None
    assert insufficient["confirmed_upper_bound"] is None
    assert insufficient["certificate_id"] is None
    assert insufficient["comparison"] is None
    assert "missing_range" in insufficient["reasons"]


def test_kernel_confirmed_bound_supports_independent_declaration() -> None:
    kernel = MeasurementKernel()
    segment = kernel.evaluate_segment(_segment("bound", 7, 7))
    certificate_id = segment["certificate_id"]

    assert certificate_id
    certificate = kernel.get_certificate(certificate_id)
    assert certificate["status"] == "equal"
    assert certificate["evidence_hash"]

    reached = kernel.evaluate_declaration(
        {
            "declaration_id": "reached",
            "certificate_id": certificate_id,
            "value": 7,
            "operator": "==",
        }
    )
    assert reached["status"] == "proved"
    assert reached["verdict"] == "proved"
    assert reached["proved"] is True
    assert reached["comparison"] == 0

    below = kernel.evaluate_declaration(
        {
            "declaration_id": "below",
            "certificate_id": certificate_id,
            "value": 6,
            "operator": "<=",
        }
    )
    assert below["status"] == "proved"
    assert below["comparison"] == -1

    candidate = kernel.evaluate_declaration(
        {
            "declaration_id": "candidate",
            "certificate_id": "bound-does-not-exist",
            "value": 7,
            "operator": "==",
        }
    )
    assert candidate["status"] == "insufficient_conditions"
    assert candidate["proved"] is None
    assert candidate["certificate"] is None
    assert "unknown_confirmed_bound_reference" in candidate["reasons"]


def test_opposite_and_canceling_segments_keep_range_attribution() -> None:
    kernel = MeasurementKernel()
    document = {
        "document_id": "attribution",
        "groups": [
            {
                "group_id": "cancel",
                "segments": [
                    {
                        "segment_id": "out",
                        "start": 0,
                        "end": 6,
                        "range": {"range_id": "range-out", "lower": 0, "upper": 6},
                    },
                    {
                        "segment_id": "back",
                        "start": 6,
                        "end": 0,
                        "range": {"range_id": "range-back", "lower": -6, "upper": 0},
                    },
                ],
            },
            {
                "group_id": "same-net-a",
                "segments": [
                    _segment("a1", 4, 4, lower=0),
                    {
                        "segment_id": "a2",
                        "delta": -2,
                        "range": {"range_id": "range-a2", "lower": -2, "upper": 0},
                    },
                ],
            },
            {
                "group_id": "same-net-b",
                "segments": [
                    _segment("b1", 5, 5, lower=0),
                    {
                        "segment_id": "b2",
                        "delta": -3,
                        "range": {"range_id": "range-b2", "lower": -3, "upper": 0},
                    },
                ],
            },
        ],
    }

    evaluation = kernel.evaluate_document(document)
    groups = {group["group_id"]: group for group in evaluation["groups"]}

    assert groups["cancel"]["net_offset"] == 0
    assert groups["same-net-a"]["net_offset"] == 2
    assert groups["same-net-b"]["net_offset"] == 2

    cancel_attributions = groups["cancel"]["segment_attributions"]
    assert [item["segment_id"] for item in cancel_attributions] == ["out", "back"]
    assert [item["range_id"] for item in cancel_attributions] == [
        "range-out",
        "range-back",
    ]
    assert [item["sign"] for item in cancel_attributions] == [1, -1]

    assert groups["same-net-a"]["segment_attributions"][0]["owner_id"] == "range-a1"
    assert groups["same-net-a"]["segment_attributions"][1]["owner_id"] == "range-a2"
    assert groups["same-net-b"]["segment_attributions"][0]["owner_id"] == "range-b1"
    assert groups["same-net-b"]["segment_attributions"][1]["owner_id"] == "range-b2"

    segment_by_id = {
        segment["segment_id"]: segment
        for group in evaluation["groups"]
        for segment in group["segments"]
    }
    assert segment_by_id["out"]["certificate_id"]
    assert segment_by_id["back"]["certificate_id"]
    assert segment_by_id["out"]["upper_bound"] == 6
    assert segment_by_id["back"]["upper_bound"] == 0


def test_invalid_subsegment_blocks_only_its_group() -> None:
    kernel = MeasurementKernel()
    document = {
        "document_id": "isolation",
        "groups": [
            {
                "group_id": "blocked-group",
                "segments": [
                    _segment("valid-a", 2, 2),
                    {"segment_id": "missing-range"},
                ],
            },
            {
                "group_id": "complete-group",
                "segments": [
                    _segment("complete-a", 1, 1),
                    _segment("complete-b", 2, 3),
                ],
            },
        ],
    }

    evaluation = kernel.evaluate_document(document)
    blocked, complete = evaluation["groups"]

    assert evaluation["status"] == "partial"
    assert blocked["status"] == "blocked"
    assert blocked["complete"] is False
    assert blocked["blocking_segment_ids"] == ["missing-range"]
    assert blocked["segments"][0]["certificate_id"]
    assert blocked["segments"][1]["upper_bound"] is None

    assert complete["status"] == "complete"
    assert complete["complete"] is True
    assert complete["blocking_segment_ids"] == []

    diagnostics = kernel.get_diagnostics("isolation")
    assert isinstance(diagnostics, list)
    assert diagnostics.stale is False
    codes = {diagnostic["code"] for diagnostic in diagnostics}
    assert "practice.conditions_insufficient" in codes
    assert "practice.segment_reaches_confirmed_upper_bound" in codes

    valid_certificate = blocked["segments"][0]["certificate_id"]
    assert kernel.get_certificate(valid_certificate)["segment_id"] == "valid-a"
    assert kernel.get_evaluation("isolation")["complete_group_ids"] == ["complete-group"]

    established_claim = kernel.evaluate_declaration(
        {
            "declaration_id": "established-isolated-claim",
            "certificate_id": valid_certificate,
            "value": 2,
            "operator": "==",
        }
    )
    assert established_claim["status"] == "proved"
    assert kernel.get_declaration("established-isolated-claim")["declaration_id"] == (
        "established-isolated-claim"
    )
    assert kernel.get_certificate(complete["segments"][0]["certificate_id"])["status"] == "equal"


def test_edited_ranges_bind_diagnostics_and_claims_to_content_version() -> None:
    kernel = MeasurementKernel()
    document_v1 = {
        "document_id": "editable",
        "groups": [
            {
                "group_id": "practice-group",
                "segments": [
                    {
                        "segment_id": "editable-segment",
                        "delta": 5,
                        "range": {"range_id": "editable-range", "lower": 0, "upper": 5},
                    }
                ],
            }
        ],
    }

    evaluation_v1 = kernel.evaluate_document(document_v1)
    certificate_v1 = evaluation_v1["segments"][0]["certificate_id"]
    hash_v1 = evaluation_v1["content_hash"]

    pending_report = kernel.get_diagnostics("editable")
    assert pending_report.revision == 1
    assert pending_report.content_hash == hash_v1
    assert pending_report.stale is False

    document_v2 = copy.deepcopy(document_v1)
    document_v2["groups"][0]["segments"][0]["range"]["upper"] = 6
    kernel.update_document(document_v2)

    stale_report = kernel.get_diagnostics("editable")
    assert stale_report.revision == 1
    assert stale_report.current_revision == 2
    assert stale_report.content_hash == hash_v1
    assert stale_report.stale is True
    assert stale_report[0]["content_hash"] == hash_v1

    old_claim = kernel.evaluate_declaration(
        {
            "declaration_id": "old-version-claim",
            "certificate_id": certificate_v1,
            "value": 5,
            "operator": "==",
        }
    )
    assert old_claim["status"] == "insufficient_conditions"
    assert old_claim["stale"] is True
    assert "document_content_changed" in old_claim["reasons"]

    old_snapshot = kernel.get_evaluation("editable", revision=1)
    assert old_snapshot["content_hash"] == hash_v1
    assert old_snapshot["segments"][0]["status"] == "equal"

    evaluation_v2 = kernel.evaluate_document(document_id="editable")
    segment_v2 = evaluation_v2["segments"][0]
    assert evaluation_v2["document_revision"] == 2
    assert evaluation_v2["content_hash"] != hash_v1
    assert segment_v2["status"] == "strict_less"
    assert segment_v2["upper_bound"] == Fraction(6)

    current_report = kernel.get_diagnostics("editable")
    assert current_report.revision == 2
    assert current_report.stale is False

    new_claim = kernel.evaluate_declaration(
        {
            "declaration_id": "current-version-claim",
            "certificate_id": segment_v2["certificate_id"],
            "value": 5,
            "operator": "<=",
        }
    )
    assert new_claim["status"] == "proved"
    assert new_claim["stale"] is False


def test_practice_page_edit_updates_view_and_diagnostics() -> None:
    page = PracticePage(
        {
            "document_id": "page",
            "groups": [
                {
                    "group_id": "page-group",
                    "segments": [_segment("page-segment", 4, 4)],
                }
            ],
        }
    )

    assert page.view_model()["groups"][0]["segments"][0]["status"] == "equal"
    page.edit_range("page-group", "page-segment", upper=5)

    view = page.view_model()
    assert view["revision"] == 2
    segment_view = view["groups"][0]["segments"][0]
    assert segment_view["status"] == "strict_less"
    assert segment_view["upper_bound"] == Fraction(5)
    assert page.diagnostics.stale is False


def test_batch_two_hundred_queries_meet_time_and_evidence_limits() -> None:
    kernel = MeasurementKernel()
    queries = []
    expected_statuses = []

    for index in range(200):
        kind = index % 4
        if kind == 0:
            segment = _segment(f"equal-{index}", index + 1, index + 1)
            expected_statuses.append("equal")
        elif kind == 1:
            segment = _segment(f"strict-{index}", index + 1, index + 2)
            expected_statuses.append("strict_less")
        elif kind == 2:
            segment = {
                "segment_id": f"zero-{index}",
                "delta": 0,
                "range": {"lower": -(index + 1), "upper": index + 1},
            }
            expected_statuses.append("zero_segment")
        else:
            segment = {"segment_id": f"invalid-{index}", "delta": index}
            expected_statuses.append("insufficient_conditions")
        queries.append({"query_id": f"query-{index:03d}", "type": "segment", "segment": segment})

    batch = kernel.run_batch(
        queries,
        time_limit_seconds=DEFAULT_QUERY_LIMIT_SECONDS,
        evidence_limit_bytes=DEFAULT_EVIDENCE_LIMIT_BYTES,
    )

    assert batch["query_count"] == 200
    assert len(batch["results"]) == 200
    assert all(result["ok"] for result in batch["results"])
    assert batch["within_time_limit"] is True
    assert batch["elapsed_seconds"] < DEFAULT_QUERY_LIMIT_SECONDS
    assert batch["within_evidence_limit"] is True
    assert batch["evidence_bytes"] < DEFAULT_EVIDENCE_LIMIT_BYTES
    assert len(batch["kernel_states"]) == 200
    assert all("certificate_count" in state for state in batch["kernel_states"])

    actual_statuses = [result["result"]["status"] for result in batch["results"]]
    assert actual_statuses == expected_statuses
    assert batch["kernel_state"]["certificate_count"] == 150

    evidence_json = json.dumps(batch["evidence"], ensure_ascii=False, default=str).encode("utf-8")
    assert len(evidence_json) < DEFAULT_EVIDENCE_LIMIT_BYTES


def test_module_entry_and_package_exports_preserve_core_contract() -> None:
    result = evaluate(
        {
            "segment_id": "entry-segment",
            "start": -2,
            "end": 3,
            "range": [0, 5],
        }
    )

    assert result["delta"] == Fraction(5)
    assert result["sign"] == 1
    assert result["segment_attribution"]["segment_id"] == "entry-segment"
    assert result["segment_attribution"]["range_id"] == "range-entry-segment"
    assert result["comparison"] == 0
    assert result["status"] == "equal"

    batch = run_batch(
        [
            {"type": "segment", "segment": _segment("batch-a", 1, 1)},
            {"type": "segment", "segment": {"segment_id": "batch-b"}},
        ]
    )
    assert [item["result"]["status"] for item in batch["results"]] == [
        "equal",
        "insufficient_conditions",
    ]

    assert lc.MeasurementKernel is MeasurementKernel
    assert lc.PracticePage is PracticePage
    assert lc.evaluate is evaluate
    assert PracticePageAlias is PracticePage
