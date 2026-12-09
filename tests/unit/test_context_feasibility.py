"""Tests for kernel-certified joint context feasibility."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Callable

import pytest

import leanclient
from leanclient.client import LeanLSPClient
from leanclient.context_feasibility import (
    EMPTY,
    FEASIBLE,
    INFEASIBLE,
    KernelReceipt,
    LeanKernelSession,
    SubprocessKernel,
    OriginalDeclaration,
    Premise,
    VariableSpec,
    canonical_number_bound_report,
    check_context_feasibility,
    classify_editor_handoff,
    suggest_numeric_witness,
    verify_lean_source,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_LEAN = REPO_ROOT / "examples" / "context_feasibility" / "NumberBounds.lean"

CONFLICT_ORIGINAL = """
theorem recorded (x y : Nat) (h1 : x + y < 5) (h2 : x ≥ 3) (h3 : y ≥ 4) : x = 0 := by
  omega
""".strip()

COMPATIBLE_ORIGINAL = """
theorem compatible (x y : Nat) (h1 : x + y < 10) (h2 : x ≥ 3) (h3 : y ≥ 4) :
    x + y ≥ 7 := by
  omega
""".strip()


class ScriptedKernel:
    """Record generated Lean files and answer with scripted kernel receipts."""

    def __init__(self, handler: Callable[[str], tuple[bool, list[dict[str, Any]], str]]):
        self.handler = handler
        self.sources: list[str] = []
        self.paths: list[Path] = []

    def run_file(self, source_path: str | Path, timeout: float | None = None) -> KernelReceipt:
        path = Path(source_path)
        source = path.read_text(encoding="utf-8")
        self.sources.append(source)
        self.paths.append(path)
        accepted, diagnostics, output = self.handler(source)
        return KernelReceipt(
            command=["fake-lean", "--json", str(path)],
            cwd=None,
            exit_code=0 if accepted else 1,
            timed_out=False,
            elapsed_seconds=0.01,
            output=output,
            source_path=str(path),
            diagnostics=diagnostics,
        )


def canonical_handler(source: str) -> tuple[bool, list[dict[str, Any]], str]:
    if "¬ ∃" in source:
        accepted = "x + y < 5" in source
        diagnostics: list[dict[str, Any]] = [] if accepted else [
            {"severity": "error", "data": "omega could not prove the goal"}
        ]
        return accepted, diagnostics, json.dumps(diagnostics)
    return True, [], ""


def test_public_api_is_exported_and_client_method_is_wired():
    assert leanclient.check_context_feasibility is check_context_feasibility
    assert callable(LeanLSPClient.check_context_feasibility)

    class DummyClient:
        pass

    report = LeanLSPClient.check_context_feasibility(DummyClient(), [], kernel=ScriptedKernel(canonical_handler))
    assert report.status == EMPTY
    assert report.kernel_calls == 0


def test_suggest_numeric_witness_uses_lower_bounds_without_enumeration():
    variables = [VariableSpec("x"), VariableSpec("y")]
    assert suggest_numeric_witness(variables, [Premise("x + y < 10"), Premise("x ≥ 3"), Premise("y ≥ 4")]) == {
        "x": 3,
        "y": 4,
    }
    assert suggest_numeric_witness(variables, [Premise("x ≥ 2 + 1")]) == {"x": 3, "y": 0}
    assert suggest_numeric_witness([VariableSpec("z", "Int")], [Premise("z > -2")]) == {"z": -1}


def test_conflicting_three_premises_has_minimal_kernel_certificate_and_removals():
    kernel = ScriptedKernel(canonical_handler)
    report = check_context_feasibility(
        [
            Premise("x + y < 5", key="h_sum", name="h1"),
            Premise("x ≥ 3", key="h_x", name="h2"),
            Premise("y ≥ 4", key="h_y", name="h3"),
        ],
        variables=[VariableSpec("x"), VariableSpec("y")],
        original_declaration=OriginalDeclaration(source=CONFLICT_ORIGINAL, name="recorded"),
        kernel=kernel,
        check_individuals=False,
        max_kernel_calls=16,
        overall_seconds=None,
    )

    assert report.status == INFEASIBLE
    assert report.feasible is False
    assert report.verified is True
    assert report.conflict is not None
    assert report.conflict.indices == (0, 1, 2)
    assert report.conflict.minimal is True
    assert report.original_check is not None and report.original_check.verified
    assert report.kernel_calls == 5
    assert len(kernel.sources) == 5
    assert report.editor_action["kind"] == "conflict_certificate"
    handoff = classify_editor_handoff(report=report)
    assert handoff["kind"] == "conflict_certificate"
    assert handoff["accepted"] is True

    assert [(item.removed_key, item.feasible) for item in report.removals] == [
        ("h_sum", True),
        ("h_x", True),
        ("h_y", True),
    ]
    assert [item.witness.values for item in report.removals if item.witness] == [
        {"x": 3, "y": 4},
        {"x": 0, "y": 4},
        {"x": 3, "y": 0},
    ]
    assert all("List.range" not in source for source in kernel.sources)
    assert all("omega" in source for source in kernel.sources if "¬ ∃" in source)
    assert any("theorem recorded" in source for source in kernel.sources)

    serialized = json.loads(report.to_json())
    assert serialized["status"] == "infeasible"
    assert serialized["conflict"]["verified"] is True
    assert len(serialized["removals"]) == 3


def test_widened_upper_bound_is_reachable_with_kernel_checked_witness():
    kernel = ScriptedKernel(canonical_handler)
    report = check_context_feasibility(
        [Premise("x + y < 10"), Premise("x ≥ 3"), Premise("y ≥ 4")],
        variables=[VariableSpec("x"), VariableSpec("y")],
        witness={"x": 3, "y": 4},
        original_declaration=OriginalDeclaration(source=COMPATIBLE_ORIGINAL, name="compatible"),
        kernel=kernel,
        max_kernel_calls=8,
        overall_seconds=None,
    )

    assert report.status == FEASIBLE
    assert report.feasible is True
    assert report.verified is True
    assert report.witness is not None and report.witness.values == {"x": 3, "y": 4}
    assert report.kernel_calls == 3
    assert report.checks[1].verified is False
    assert report.checks[2].verified is True
    assert report.editor_action["kind"] == "continuable_verified_context"
    handoff = classify_editor_handoff(report=report)
    assert handoff["kind"] == "continuable_verified_context"
    assert handoff["accepted"] is True


def test_individual_success_does_not_override_joint_conflict():
    kernel = ScriptedKernel(canonical_handler)
    report = check_context_feasibility(
        [Premise("x + y < 5"), Premise("x ≥ 3"), Premise("y ≥ 4")],
        variables=[VariableSpec("x"), VariableSpec("y")],
        kernel=kernel,
        check_individuals=True,
        max_kernel_calls=16,
        overall_seconds=None,
    )

    assert report.status == INFEASIBLE
    assert [item.satisfiable for item in report.individuals] == [True, True, True]
    assert [item.witness.values if item.witness else None for item in report.individuals] == [
        {"x": 0, "y": 0},
        {"x": 3, "y": 0},
        {"x": 0, "y": 4},
    ]


def test_reordered_refined_and_auxiliary_premises_keep_original_identity():
    auxiliary = """
theorem refined_lower_bounds (x y : Nat) :
    x ≥ 2 + 1 → y ≥ 3 + 1 → x ≥ 3 ∧ y ≥ 4 := by
  omega
""".strip()
    original = """
theorem refined_reordered_recorded (x y : Nat)
    (h3 : y ≥ 3 + 1) (h1 : x + y < 5) (h2 : x ≥ 2 + 1) : x = 0 := by
  omega
""".strip()
    kernel = ScriptedKernel(canonical_handler)
    report = check_context_feasibility(
        [
            Premise("y ≥ 3 + 1", key="h3", origin="refined"),
            Premise("x + y < 5", key="h1", origin="reordered"),
            Premise("x ≥ 2 + 1", key="h2", origin="auxiliary", source_lemma="refined_lower_bounds"),
        ],
        variables=["x: Nat", "y: Nat"],
        original_declaration=OriginalDeclaration(source=original, name="refined_reordered_recorded"),
        auxiliary_declarations=[auxiliary],
        kernel=kernel,
        check_individuals=False,
        max_kernel_calls=16,
        overall_seconds=None,
    )

    assert report.status == INFEASIBLE
    assert report.conflict is not None
    assert report.conflict.keys == ("h3", "h1", "h2")
    assert report.original_check is not None and report.original_check.verified
    assert all("refined_lower_bounds" in source for source in kernel.sources)
    assert [item.witness.values for item in report.removals if item.witness] == [
        {"x": 3, "y": 0},
        {"x": 3, "y": 4},
        {"x": 0, "y": 4},
    ]


def test_empty_context_is_handed_to_editor_without_fake_certificate():
    report = check_context_feasibility([], kernel=ScriptedKernel(canonical_handler))
    assert report.status == EMPTY
    assert report.feasible is None
    assert report.verified is False
    assert report.kernel_calls == 0
    assert report.editor_action["kind"] == "empty_context"


def test_budget_stops_subset_search_but_keeps_full_conflict_certificate():
    kernel = ScriptedKernel(canonical_handler)
    report = check_context_feasibility(
        [Premise("x + y < 5"), Premise("x ≥ 3"), Premise("y ≥ 4")],
        variables=[VariableSpec("x"), VariableSpec("y")],
        kernel=kernel,
        check_original=False,
        check_individuals=False,
        max_kernel_calls=1,
        overall_seconds=None,
    )

    assert report.status == INFEASIBLE
    assert report.verified is True
    assert report.kernel_calls == 1
    assert report.conflict is not None and report.conflict.minimal is False
    assert any("budget" in warning for warning in report.warnings)


def test_sorry_candidate_is_not_a_complete_proof():
    def sorry_handler(source: str) -> tuple[bool, list[dict[str, Any]], str]:
        diagnostics = [{"severity": "warning", "kind": "hasSorry", "data": "declaration uses `sorry`"}]
        return True, diagnostics, json.dumps(diagnostics)

    check = verify_lean_source(
        "theorem incomplete_candidate : False := by sorry",
        kernel=ScriptedKernel(sorry_handler),
    )
    assert check.verified is False
    assert check.receipt.has_sorry is True
    handoff = classify_editor_handoff(candidate=check)
    assert handoff["kind"] == "incomplete_candidate"
    assert handoff["accepted"] is False


def test_missing_lean_executable_is_an_unverified_receipt():
    kernel = SubprocessKernel(executable="leanclient-definitely-missing-lean-4331", timeout=1)
    check = verify_lean_source("theorem ordinary : True := trivial", kernel=kernel)
    assert check.verified is False
    assert check.receipt.exit_code is None
    assert "Failed to launch Lean kernel" in check.receipt.output


def test_editor_classifier_handles_empty_and_ordinary_goal_states():
    empty_report = check_context_feasibility([], kernel=ScriptedKernel(canonical_handler))
    assert classify_editor_handoff(report=empty_report)["kind"] == "empty_context"
    assert classify_editor_handoff(goal="")["kind"] == "empty_context"
    ordinary = "x : Nat\nh : x ≥ 0\n⊢ x + 0 = x"
    assert classify_editor_handoff(goal=ordinary)["kind"] == "ordinary_step"
    assert classify_editor_handoff(goal="No goals")["kind"] == "closed_goal"


def test_shared_session_tracks_each_report_without_counting_previous_case():
    kernel = ScriptedKernel(canonical_handler)
    with LeanKernelSession(kernel=kernel, max_calls=32, overall_seconds=None) as session:
        conflicting = check_context_feasibility(
            [Premise("x + y < 5"), Premise("x ≥ 3"), Premise("y ≥ 4")],
            variables=[VariableSpec("x"), VariableSpec("y")],
            kernel=kernel,
            session=session,
            check_original=False,
            check_individuals=False,
        )
        compatible = check_context_feasibility(
            [Premise("x + y < 10"), Premise("x ≥ 3"), Premise("y ≥ 4")],
            variables=[VariableSpec("x"), VariableSpec("y")],
            witness={"x": 3, "y": 4},
            kernel=kernel,
            session=session,
            check_original=False,
            check_individuals=False,
        )

    assert conflicting.kernel_calls == 4
    assert compatible.kernel_calls == 2
    assert len(session.checks) == 6
    assert conflicting.status == INFEASIBLE
    assert compatible.status == FEASIBLE


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.skipif(shutil.which("lean") is None, reason="native Lean executable is unavailable")
def test_real_lean_canonical_scenarios_are_kernel_verified():
    conflicting = canonical_number_bound_report(
        variant="conflicting",
        check_individuals=True,
        max_kernel_calls=32,
        overall_seconds=90,
        timeout=15,
    )
    assert conflicting.status == INFEASIBLE
    assert conflicting.verified is True
    assert conflicting.original_check is not None and conflicting.original_check.verified
    assert conflicting.conflict is not None and conflicting.conflict.minimal is True
    assert [item.satisfiable for item in conflicting.individuals] == [True, True, True]
    assert all(item.witness.verified for item in conflicting.removals if item.witness)
    assert len(conflicting.removals) == 3

    compatible = canonical_number_bound_report(
        variant="compatible",
        check_individuals=True,
        max_kernel_calls=32,
        overall_seconds=90,
        timeout=15,
    )
    assert compatible.status == FEASIBLE
    assert compatible.verified is True
    assert compatible.original_check is not None and compatible.original_check.verified
    assert compatible.witness is not None and compatible.witness.values == {"x": 3, "y": 4}

    lower_only = check_context_feasibility(
        [Premise("x ≥ 3", key="lower")],
        variables=[VariableSpec("x")],
        check_individuals=False,
        max_kernel_calls=8,
        overall_seconds=30,
        timeout=15,
    )
    assert lower_only.status == FEASIBLE
    assert lower_only.verified is True
    assert lower_only.witness is not None and lower_only.witness.values == {"x": 3}

    receipt = shutil.which("lean")
    assert receipt is not None


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.skipif(shutil.which("lean") is None, reason="native Lean executable is unavailable")
def test_bundled_number_bounds_example_compiles():
    kernel = leanclient.context_feasibility.SubprocessKernel(timeout=20)
    receipt = kernel.run_file(EXAMPLE_LEAN)
    assert receipt.kernel_accepted, receipt.output
