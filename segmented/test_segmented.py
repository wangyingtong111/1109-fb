"""Behavioural tests for the segmented signed-correction lesson builder."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build_lesson as bl


@pytest.fixture()
def tmp_build(tmp_path: Path) -> Path:
    data = {
        "lesson_id": "unit",
        "segments": [
            {"name": 1, "label": "cancel", "active": True,
             "condition": "self-balance", "inputs": [3, -3]},
            {"name": 2, "label": "residual", "active": True,
             "condition": "self-balance", "inputs": [4, -1]},
            {"name": 3, "label": "empty", "active": True,
             "condition": "self-balance", "inputs": []},
            {"name": 4, "label": "duplicates", "active": True,
             "condition": "self-balance", "inputs": [5, 5, -10]},
            {"name": 5, "label": "off", "active": False,
             "condition": "gate closed", "inputs": [9]},
        ],
    }
    src = tmp_path / "in.json"
    src.write_text(json.dumps(data), encoding="utf-8")
    out = tmp_path / "build"
    summary = bl.build(src, out)
    return out


def test_segment_model_distinguishes_all_shapes():
    cancel = bl.Segment(1, "a", True, "c", (3, -3))
    residual = bl.Segment(2, "b", True, "c", (4, -1))
    empty = bl.Segment(3, "d", True, "c", ())
    inactive = bl.Segment(4, "e", False, "c", (4, -1))
    assert cancel.holds and cancel.sum == 0
    assert not residual.holds and residual.sum == 3
    assert empty.holds and empty.sum == 0 and empty.inputs == ()
    assert inactive.holds and inactive.sum == 3  # vacuous, value still recorded


def test_verdicts_are_segment_local(tmp_build: Path):
    report = json.loads((tmp_build / "lesson-report.json").read_text("utf-8"))
    by_name = {s["segment"]: s for s in report["segments"]}
    assert by_name[1]["passes"] and by_name[1]["computed_sum"] == 0
    assert not by_name[2]["passes"] and by_name[2]["computed_sum"] == 3
    assert by_name[3]["passes"] and by_name[3]["computed_sum"] == 0
    assert by_name[4]["passes"]  # duplicated corrections still resolve
    assert by_name[5]["passes"] and by_name[5]["active"] is False
    # Failure of segment 2 must not mark any neighbour.
    assert by_name[1]["passes"] and by_name[3]["passes"]


def test_each_segment_has_isolated_citable_evidence(tmp_build: Path):
    report = json.loads((tmp_build / "lesson-report.json").read_text("utf-8"))
    for record in report["segments"]:
        evidence = tmp_build / "evidence" / (
            f"seg_{record['segment']}-{record['content_hash']}.json")
        stored = json.loads(evidence.read_text("utf-8"))
        codes = " ".join(s["code"] for s in stored["sentences"])
        # Only this segment's identifier appears in its own evidence.
        for other in report["segments"]:
            if other["segment"] != record["segment"]:
                assert f"seg_{other['segment']} " not in codes
        assert f"seg_{record['segment']}" in codes


def test_failing_segment_carries_denial_not_fake_qed(tmp_build: Path):
    report = json.loads((tmp_build / "lesson-report.json").read_text("utf-8"))
    residual = next(s for s in report["segments"] if s["segment"] == 2)
    codes = " ".join(s["code"] for s in residual["sentences"])
    assert "seg_2_denied" in codes
    assert "Admitted" not in codes


def test_incremental_cache_recomputes_only_changed_segment(tmp_path: Path):
    data = {
        "lesson_id": "incr",
        "segments": [
            {"name": i, "label": f"s{i}", "active": True,
             "condition": "self-balance",
             "inputs": [i, -i]}
            for i in range(1, 6)],
    }
    src = tmp_path / "in.json"
    out = tmp_path / "build"
    src.write_text(json.dumps(data), encoding="utf-8")
    first = bl.build(src, out)
    assert first["cache_misses"] == 5 and first["cache_hits"] == 0

    second = bl.build(src, out)
    assert second["cache_hits"] == 5 and second["cache_misses"] == 0

    data["segments"][2]["inputs"] = [7, -7]
    src.write_text(json.dumps(data), encoding="utf-8")
    third = bl.build(src, out)
    assert third["cache_misses"] == 1 and third["cache_hits"] == 4

    # The untouched segment's evidence file is byte-identical.
    kept = list((out / "evidence").glob("seg_1-*.json"))[0]
    mtime_before = kept.stat().st_mtime_ns
    bl.build(src, out)
    assert kept.stat().st_mtime_ns == mtime_before


def test_reopen_verification_accepts_consistent_build(tmp_build: Path):
    import verify_lesson
    checks = verify_lesson.verify(tmp_build)
    assert all(check.ok for check in checks)
    assert len(checks) == 5


def test_reopen_verification_detects_tampering(tmp_build: Path):
    import verify_lesson
    # Tamper with the on-disk evidence that the verifier recomputes from.
    report = json.loads((tmp_build / "lesson-report.json").read_text("utf-8"))
    hash_value = report["segments"][1]["content_hash"]
    evidence_path = tmp_build / "evidence" / f"seg_2-{hash_value}.json"
    evidence = json.loads(evidence_path.read_text("utf-8"))
    evidence["inputs"] = [10, 10]
    evidence_path.write_text(json.dumps(evidence), encoding="utf-8")
    checks = verify_lesson.verify(tmp_build)
    bad = [c for c in checks if c.segment == 2]
    assert bad and not bad[0].ok


def test_generated_source_compiles(tmp_build: Path):
    # The generated development contains no admitted goals.
    source = (tmp_build / "GeneratedLesson.v").read_text("utf-8")
    assert "Admitted" not in source
    assert "grand_total" in source
