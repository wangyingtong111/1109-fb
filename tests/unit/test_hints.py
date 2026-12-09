"""Unit tests for bounded minimum-hint selection."""

from dataclasses import replace

from leanclient.hints import (
    HintCheck,
    HintOptions,
    HintResult,
    bounded_minimal_search,
    dependency_closure,
    extract_current_namespace,
    extract_goal_hypotheses,
    extract_local_declarations,
    fact_is_allowed,
    parse_simp_facts,
    render_simp_hint,
)
from leanclient import LeanLSPClient


def _checker(closing_sets):
    closing = {frozenset(item) for item in closing_sets}

    def check(facts):
        closed = frozenset(facts) in closing
        return HintCheck(
            facts=facts,
            closed=closed,
            errors=[] if closed else ["unsolved goals"],
        )

    return check


def test_parse_and_render_simp_hint():
    message = "Try this:\n  [apply] simp only [List.nil_append, measured]"
    assert parse_simp_facts(message) == ["List.nil_append", "measured"]
    assert parse_simp_facts("simp only [← measured]") == ["← measured"]
    assert render_simp_hint(["measured"]) == "simp only [measured]"
    assert render_simp_hint(["← measured"]) == "simp only [← measured]"
    assert render_simp_hint(["measured"], "simp_all") == "simp_all only [measured]"
    assert render_simp_hint([]) == "simp only []"


def test_local_declarations_respect_namespace_boundary():
    source = """\
namespace Empty
theorem same : xs.length = 0 := by simp
end Empty

namespace NonEmpty
theorem same : xs.length = 1 := by simp
theorem target : xs.length = 1 := by
  simp?
end NonEmpty
"""
    names = extract_local_declarations(source, 8)
    assert names == ["NonEmpty.same", "NonEmpty.target"]
    assert extract_current_namespace(source, 8) == "NonEmpty"


def test_attributed_declarations_are_visible():
    source = """\
@[simp]
theorem first : xs.length = 0 := by simp

@[simp] theorem second : xs.length = 0 := by simp
theorem target : xs.length = 0 := by
  simp?
"""
    assert extract_local_declarations(source, 5) == [
        "first",
        "second",
        "target",
    ]


def test_client_context_drops_the_target_declaration_only():
    source = """\
namespace Course
theorem helper : True := by trivial
theorem target : True := by
  simp?
end Course
"""
    names, namespace = LeanLSPClient._visible_declarations(source, 3)
    assert names == ["Course.helper"]
    assert namespace == "Course"

    example_source = """\
theorem helper : True := by trivial
example : True := by
  simp?
"""
    names, namespace = LeanLSPClient._visible_declarations(example_source, 2)
    assert names == ["helper"]
    assert namespace is None


def test_goal_hypotheses_are_limited_to_propositions():
    goal = "xs : List Nat\nh_empty : xs = []\nh_mem : x ∈ xs\n⊢ xs.length = 0"
    assert extract_goal_hypotheses(goal) == ["h_empty", "h_mem"]


def test_dependency_closure_blocks_indirect_assumption():
    deps = {"measured": ["helper"], "helper": ["List.nil_append"]}
    assert dependency_closure("measured", deps) == {
        "helper",
        "List.nil_append",
    }
    assert not fact_is_allowed(
        "measured",
        excluded_facts=("List.nil_append",),
        dependencies=deps,
    )


def test_short_name_does_not_cross_namespace_for_dependencies():
    deps = {"Other.same": ["forbidden_helper"]}
    assert not dependency_closure(
        "Local.same", deps, namespace="Local"
    )
    assert fact_is_allowed(
        "Local.same",
        dependencies=deps,
        excluded_facts=("forbidden_helper",),
        namespace="Local",
    )


def test_local_hypothesis_shadows_qualified_dependency_key():
    deps = {"Shadow.same": ["forbidden_helper"]}
    assert not dependency_closure(
        "same",
        deps,
        namespace="Shadow",
        local_facts=("same",),
    )


def test_local_context_can_bypass_a_declaration_whitelist_when_requested():
    assert not fact_is_allowed(
        "h_local",
        allowed_facts=("measured",),
        local_facts=("h_local",),
    )
    assert fact_is_allowed(
        "h_local",
        allowed_facts=("measured",),
        local_facts=("h_local",),
        local_facts_always_allowed=True,
    )


def test_one_local_fact_beats_complete_suggestion_and_is_optimal():
    suggestion = [
        "List.length_append",
        "List.length_reverse",
        "List.nil_append",
        "Nat.add_left_cancel_iff",
    ]
    universe = [*suggestion, "measured"]
    outcome = bounded_minimal_search(
        universe,
        check=_checker([suggestion, ["measured"]]),
        complete_candidate=suggestion,
        budget=32,
    )
    assert outcome.status == "optimal"
    assert outcome.facts == ["measured"]
    assert outcome.optimal is True
    assert outcome.verified is True
    assert outcome.kernel_requests == 6


def test_facts_that_only_work_together_are_not_pruned():
    outcome = bounded_minimal_search(
        ["a", "b", "c"],
        check=_checker([["a", "b"]]),
        budget=32,
    )
    assert outcome.status == "optimal"
    assert outcome.facts == ["a", "b"]
    assert outcome.optimal is True
    checked = [attempt.facts for attempt in outcome.attempts]
    assert ["a"] in checked and ["b"] in checked and ["c"] in checked


def test_budget_keeps_candidate_and_marks_optimality_unknown():
    suggestion = ["a", "b", "c"]
    outcome = bounded_minimal_search(
        [*suggestion, "d"],
        check=_checker([suggestion, ["d"]]),
        complete_candidate=suggestion,
        budget=1,
    )
    assert outcome.status == "candidate"
    assert outcome.facts == suggestion
    assert outcome.closed is True
    assert outcome.optimal is None
    assert outcome.exhausted is True
    assert outcome.kernel_requests == 1


def test_zero_budget_keeps_unverified_complete_candidate():
    outcome = bounded_minimal_search(
        ["a", "b"],
        check=_checker([["a", "b"]]),
        complete_candidate=["a", "b"],
        budget=0,
    )
    assert outcome.status == "candidate"
    assert outcome.facts == ["a", "b"]
    assert outcome.optimal is None
    assert outcome.kernel_requests == 0
    assert outcome.verified is False
    assert outcome.exhausted is True


def test_no_hint_and_budget_exhausted_are_distinct():
    no_hint = bounded_minimal_search(
        ["a", "b"],
        check=_checker([]),
        budget=8,
    )
    assert no_hint.status == "no_hint"
    assert no_hint.exhausted is False

    exhausted = bounded_minimal_search(
        ["a", "b", "c", "d"],
        check=_checker([["a", "b", "c", "d"]]),
        budget=1,
    )
    assert exhausted.status == "budget_exhausted"
    assert exhausted.facts is None
    assert exhausted.exhausted is True


def test_excluded_dependency_removes_one_fact_candidate():
    outcome = bounded_minimal_search(
        ["measured", "List.nil_append"],
        check=_checker([["measured"]]),
        complete_candidate=["measured", "List.nil_append"],
        dependencies={"measured": ["forbidden_helper"]},
        excluded_facts=["forbidden_helper"],
        budget=8,
    )
    assert outcome.status == "no_hint"
    assert outcome.facts is None


def test_repeated_search_is_deterministic():
    universe = [f"fact{i}" for i in range(40)]
    closing = [["fact0", "fact1"]]
    first = bounded_minimal_search(
        universe,
        check=_checker(closing),
        budget=64,
    )
    second = bounded_minimal_search(
        reversed(universe),
        check=_checker(closing),
        budget=64,
    )
    assert first.facts == second.facts
    assert first.kernel_requests == second.kernel_requests
    assert first.status == second.status == "optimal"
    assert first.kernel_requests <= 64


def test_empty_candidate_is_optional():
    outcome = bounded_minimal_search(
        ["a"],
        check=_checker([[]]),
        budget=4,
        include_empty=True,
    )
    assert outcome.status == "optimal"
    assert outcome.facts == []
    assert outcome.kernel_requests == 1


def test_boolean_check_oracle_is_accepted():
    outcome = bounded_minimal_search(
        ["a"],
        check=lambda facts: facts == ["a"],
        budget=2,
    )
    assert outcome.status == "optimal"
    assert outcome.facts == ["a"]


def test_hint_result_is_list_and_mapping_compatible():
    action = {"title": "Try this: simp only [measured]"}
    result = HintResult(
        [action],
        status="optimal",
        hint="simp only [measured]",
        facts=["measured"],
        optimal=True,
        kernel_requests=1,
        budget=8,
        exhausted=False,
        attempts=[],
        reason="test",
    )
    assert result[0] == action
    assert result["fact_count"] == 1
    assert result["used_facts"] == ["measured"]
    assert result["auxiliary_fact_count"] == 1
    assert result["actions"] == [action]
    assert result["code_action"] == action
    assert result.fact_count == 1
    assert result.budget_exhausted is False
    assert result.remaining_budget == 7


def test_hint_options_reject_negative_budget():
    try:
        HintOptions(max_kernel_requests=-1)
    except ValueError as exc:
        assert "non-negative" in str(exc)
    else:
        raise AssertionError("negative budget should be rejected")


def test_hint_options_aliases_and_dataclass_replace():
    options = HintOptions(
        budget=3,
        forbidden_facts=("blocked",),
        auxiliary_facts=("local",),
    )
    assert options.max_kernel_requests == 3
    assert options.budget == 3
    assert options.excluded_facts == ("blocked",)
    assert options.local_facts == ("local",)
    replaced = replace(options, max_kernel_requests=1)
    assert replaced.max_kernel_requests == 1
