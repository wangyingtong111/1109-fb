#!/usr/bin/env python
"""
End-to-end acceptance scenario for independent PyPantograph proof delivery.

Run from the repository root with the project virtual environment:

    .venv\\Scripts\\python.exe examples\\independent_proof_delivery.py

The script uses one interactive PyPantograph session only to construct and
close short proofs.  Every successful receipt is then checked by a brand-new
one-shot REPL process containing only the initial ``Init`` environment.
A JSON report is written to ``tmp/independent-proof-delivery-report.json``.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pantograph import Server
from pantograph.delivery import (
    FreshReplVerifier,
    ProofDelivery,
    RejectReason,
    verify_delivery,
)
from pantograph.expr import TacticExpr


EQUATION_STATEMENT = "∀ (n m : Nat), n + m = m + n"
INCLUSION_STATEMENT = (
    "∀ (α : Type) (A B C : List α), "
    "A ⊆ B → B ⊆ C → A ⊆ C"
)
INCLUSION_PROOF = "fun ⦃x⦄ hx => hBC (hAB hx)"
OPEN_BRANCH_STATEMENT = "∀ (p q : Prop), p ∧ q"
IMPLICIT_EQ_STATEMENT = "∀ {α : Type} (x y z : α), x = y → y = z → x = z"
RENAMED_ENVIRONMENT = {
    "α": "β",
    "A": "leftSet",
    "B": "middleSet",
    "C": "rightSet",
    "hAB": "firstInclusion",
    "hBC": "secondInclusion",
    "x": "element",
    "hx": "member",
}


def main() -> int:
    checks: list[dict[str, object]] = []
    deliveries: dict[str, ProofDelivery] = {}
    extra_reports: dict[str, object] = {}

    def check(name: str, condition: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(condition), "detail": detail})
        print(f"{'PASS' if condition else 'FAIL'}  {name}" + (f" -- {detail}" if detail else ""))

    verifier = FreshReplVerifier(wall_timeout=30.0, max_message_chars=1200)

    with Server(timeout=60) as server:
        equation_origin = server.goal_start(EQUATION_STATEMENT)
        equation_context = server.goal_tactic(equation_origin, "intro n m")
        equation_closed = server.goal_tactic(
            equation_context,
            "exact Nat.add_comm n m",
        )
        equation = server.export_delivery(
            "env_equation_nat_add_comm",
            equation_closed,
            origin_state=equation_origin,
            context_state=equation_context,
            context_proof="Nat.add_comm n m",
            verifier=verifier,
            max_heartbeats=200_000,
            wall_timeout=30.0,
        )
        deliveries["equation"] = equation
        check(
            "equation from existing environment verifies in a fresh session",
            equation.independently_verifiable,
            equation.detail or equation.reason.value if equation.reason else "Nat.add_comm",
        )
        check(
            "equation receipt contains the closed environment term",
            equation.proof == "fun n m => Nat.add_comm n m" and "Nat.add_comm" in equation.source,
        )

        inclusion_origin = server.goal_start(INCLUSION_STATEMENT)
        inclusion_context = server.goal_tactic(
            inclusion_origin,
            "intro α A B C hAB hBC",
        )
        inclusion_closed = server.goal_tactic(
            inclusion_context,
            TacticExpr(INCLUSION_PROOF),
        )
        inclusion = server.export_delivery(
            "list_inclusion_transitivity",
            inclusion_closed,
            origin_state=inclusion_origin,
            context_state=inclusion_context,
            context_proof=INCLUSION_PROOF,
            verifier=verifier,
            max_heartbeats=200_000,
            wall_timeout=30.0,
        )
        deliveries["inclusion"] = inclusion
        check(
            "inclusion transitivity verifies in a fresh session",
            inclusion.independently_verifiable,
            inclusion.detail or inclusion.reason.value if inclusion.reason else f"{inclusion.report.duration_seconds:.2f}s",
        )
        check(
            "inclusion receipt contains the actual closed proof term",
            inclusion.proof is not None
            and "hBC (hAB hx)" in inclusion.proof
            and "A ⊆ B" in inclusion.statement
            and "B ⊆ C" in inclusion.statement,
            inclusion.proof or "",
        )
        check(
            "inclusion context explains both local inclusion premises",
            {item.name for item in inclusion.context} >= {"hAB", "hBC"}
            and any(item.type == "A ⊆ B" for item in inclusion.context)
            and any(item.type == "B ⊆ C" for item in inclusion.context),
        )

        inclusion_context_check = verify_delivery(inclusion, verifier, use_context=True)
        deliveries["inclusion_context_form"] = inclusion_context_check
        check(
            "context-form inclusion lemma independently verifies",
            inclusion_context_check.independently_verifiable,
            inclusion_context_check.detail or "",
        )

        implicit_equality_origin = server.goal_start(IMPLICIT_EQ_STATEMENT)
        implicit_equality_context = server.goal_tactic(
            implicit_equality_origin,
            "intro α x y z hxy hyz",
        )
        implicit_equality_closed = server.goal_tactic(
            implicit_equality_context,
            "exact Eq.trans hxy hyz",
        )
        implicit_equality = server.export_delivery(
            "implicit_type_parameter_equality_trans",
            implicit_equality_closed,
            origin_state=implicit_equality_origin,
            context_state=implicit_equality_context,
            context_proof="Eq.trans hxy hyz",
            verifier=verifier,
            max_heartbeats=200_000,
            wall_timeout=30.0,
        )
        deliveries["implicit_type_equality"] = implicit_equality
        implicit_equality_context_check = verify_delivery(
            implicit_equality,
            verifier,
            use_context=True,
            max_heartbeats=200_000,
        )
        check(
            "implicit type-parameter equality verifies with reconstructed context",
            implicit_equality.independently_verifiable
            and implicit_equality_context_check.independently_verifiable
            and any(item.name == "α" and item.implicit for item in implicit_equality.context),
            implicit_equality.detail or implicit_equality_context_check.detail or "",
        )
        check(
            "inclusion context is human-explainable",
            "hAB : A ⊆ B (explicit binder)" in inclusion.context_description
            and "hBC : B ⊆ C (explicit binder)" in inclusion.context_description,
            inclusion.context_description.replace("\n", " | ")[:300],
        )

        renamed = verify_delivery(
            inclusion,
            verifier,
            renames=RENAMED_ENVIRONMENT,
            use_context=True,
            max_heartbeats=200_000,
        )
        deliveries["renamed_equivalent_environment"] = renamed
        check(
            "renamed but equivalent context has a stable verified conclusion",
            renamed.independently_verifiable
            and "firstInclusion : leftSet ⊆ middleSet" in renamed.source
            and "secondInclusion : middleSet ⊆ rightSet" in renamed.source
            and "secondInclusion (firstInclusion member)" in renamed.source
            and "⦃element⦄ member" in renamed.source,
            renamed.detail or "",
        )

        missing_premise = verify_delivery(
            inclusion,
            verifier,
            omitted_context={"hAB"},
            use_context=True,
        )
        deliveries["missing_one_inclusion_premise"] = missing_premise
        check(
            "missing one inclusion premise is not independently consumable",
            (
                not missing_premise.independently_verifiable
                and missing_premise.reason is RejectReason.MISSING_PREMISE
                and "hAB" in (missing_premise.report.missing_symbols if missing_premise.report else ())
                and "Unknown identifier `hAB`" in (missing_premise.detail or "")
            ),
            missing_premise.detail or missing_premise.reason.value if missing_premise.reason else "",
        )

        open_origin = server.goal_start(OPEN_BRANCH_STATEMENT)
        open_context = server.goal_tactic(open_origin, "intro p q")
        open_state = server.goal_tactic(open_context, "apply And.intro")
        open_delivery = server.export_delivery(
            "unresolved_and_branch",
            open_state,
            origin_state=open_origin,
            context_state=open_context,
            verifier=verifier,
        )
        deliveries["unresolved_branch"] = open_delivery
        check(
            "candidate with unresolved branches is rejected as open_goals",
            (
                not open_delivery.independently_verifiable
                and open_delivery.reason is RejectReason.OPEN_GOALS
            ),
            open_delivery.detail or "",
        )

        unknown_axiom = ProofDelivery(
            name="unrelated_extra_axiom_term",
            statement="∀ (p : Prop), p",
            proof="cheat p",
        )
        axiom_term_result = verify_delivery(unknown_axiom, verifier)
        deliveries["unrelated_axiom_term"] = axiom_term_result
        check(
            "proof relying on an absent unrelated axiom fails in clean session",
            (
                not axiom_term_result.independently_verifiable
                and axiom_term_result.reason is RejectReason.MISSING_DEPENDENCY
                and "cheat" in (axiom_term_result.report.missing_symbols if axiom_term_result.report else ())
            ),
            axiom_term_result.detail or "",
        )

        bundled_axiom_source = (
            "axiom cheat : ∀ (p : Prop), p\n"
            "theorem bundled_extra_axiom : ∀ (p : Prop), p := cheat p\n"
        )
        bundled_axiom = ProofDelivery(
            name="bundled_extra_axiom",
            statement="∀ (p : Prop), p",
            source=bundled_axiom_source,
        )
        bundled_axiom_result = verify_delivery(bundled_axiom, verifier)
        deliveries["bundled_extra_axiom"] = bundled_axiom_result
        check(
            "a delivery that bundles an extra axiom is rejected before acceptance",
            (
                not bundled_axiom_result.independently_verifiable
                and bundled_axiom_result.reason is RejectReason.INVALID_ARTIFACT
                and "axiom cheat" in (bundled_axiom_result.detail or "")
            ),
            bundled_axiom_result.detail or "",
        )

        output_limited = verify_delivery(equation, verifier, max_output_size=40)
        deliveries["output_size_limit"] = output_limited
        check(
            "outer output-size limit produces an explicit rejection",
            output_limited.reason is RejectReason.OUTPUT_TOO_LARGE,
            output_limited.detail or "",
        )

        slow_report = verifier.check(
            "theorem controlled_timeout : True := by repeat skip\n",
            wall_timeout=1.5,
        )
        extra_reports["wallTimeoutControl"] = slow_report.to_dict()
        check(
            "outer wall timeout stops a non-terminating check and reports kernel/session timeout",
            not slow_report.ok and slow_report.reason is RejectReason.WALL_TIMEOUT,
            f"{slow_report.duration_seconds:.2f}s",
        )
        check(
            "kernel heartbeat budget is recorded on successful verification",
            inclusion.report is not None and inclusion.report.max_heartbeats == 200_000,
        )

        missing_dependency_verifier = FreshReplVerifier(
            imports=["Init.ThisModuleDoesNotExist"],
            wall_timeout=5.0,
        )
        dependency_report = missing_dependency_verifier.check(
            "theorem missing_dependency_probe : True := True.intro\n",
        )
        extra_reports["missingDependency"] = dependency_report.to_dict()
        check(
            "missing initial dependency is classified and includes a caller-checkable message",
            (
                not dependency_report.ok
                and dependency_report.reason is RejectReason.MISSING_DEPENDENCY
                and "Init.ThisModuleDoesNotExist" in (dependency_report.messages[0].data if dependency_report.messages else "")
            ),
            dependency_report.messages[0].data[:240] if dependency_report.messages else "",
        )

        for label, closed_state in (
            ("equation", equation_closed),
            ("inclusion", inclusion_closed),
            ("implicit-equality", implicit_equality_closed),
        ):
            post_query = server.run(
                "goal.print",
                {"stateId": closed_state.state_id, "rootExpr": True, "goals": True},
            )
            check(
                f"original {label} closed goal remains queryable after exports",
                (
                    "error" not in post_query
                    and post_query.get("root", {}).get("pp")
                    and not post_query.get("goals")
                    and not post_query.get("rootHasMVar")
                ),
                post_query.get("root", {}).get("pp", str(post_query))[:160],
            )

        original_context_query = server.run(
            "goal.print",
            {"stateId": inclusion_context.state_id, "goals": True},
        )
        check(
            "pre-close inclusion context remains available in the same interactive session",
            (
                "error" not in original_context_query
                and len(original_context_query.get("goals", [])) == 1
                and original_context_query["goals"][0]["target"]["pp"] == "A ⊆ C"
            ),
            json.dumps(original_context_query.get("goals", []), ensure_ascii=False)[:240],
        )

        roundtrip = verify_delivery(
            ProofDelivery.from_dict(inclusion.to_dict()),
            verifier,
        )
        deliveries["json_roundtrip"] = roundtrip
        check(
            "JSON delivery round-trips and remains independently verifiable",
            roundtrip.independently_verifiable,
            roundtrip.detail or "",
        )

    report_path = REPO_ROOT / "tmp" / "independent-proof-delivery-report.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "questionId": "74942",
        "generatedAt": time.time(),
        "promptSha256": "b1cd2db48edff3ffb7a57cbbaa9df17192f9b9b0f34f1288d696143489236119",
        "allChecksPassed": all(item["ok"] for item in checks),
        "checks": checks,
        "extraReports": extra_reports,
        "deliveries": {key: delivery.to_dict() for key, delivery in deliveries.items()},
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    passed = sum(1 for item in checks if item["ok"])
    print(f"\n{passed}/{len(checks)} acceptance checks passed")
    print(f"report: {report_path}")
    return 0 if report["allChecksPassed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
