import json
import tempfile
import unittest
from pathlib import Path

from pantograph import Server
from pantograph.delivery import (
    FreshReplVerifier,
    ProofDelivery,
    RejectReason,
    read_delivery_json,
    verify_delivery,
    write_delivery_json,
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
REPO_ROOT = Path(__file__).resolve().parents[1]


class TestProofDelivery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = Server(timeout=60)
        cls.verifier = FreshReplVerifier(wall_timeout=30.0, max_message_chars=1200)

    @classmethod
    def tearDownClass(cls):
        cls.server._close()

    def export_equation(self, name="test_equation"):
        origin = self.server.goal_start(EQUATION_STATEMENT)
        context = self.server.goal_tactic(origin, "intro n m")
        closed = self.server.goal_tactic(context, "exact Nat.add_comm n m")
        delivery = self.server.export_delivery(
            name,
            closed,
            origin_state=origin,
            context_state=context,
            context_proof="Nat.add_comm n m",
            verifier=self.verifier,
            max_heartbeats=200_000,
        )
        return origin, context, closed, delivery

    def export_inclusion(self, name="test_inclusion"):
        origin = self.server.goal_start(INCLUSION_STATEMENT)
        context = self.server.goal_tactic(
            origin,
            "intro α A B C hAB hBC",
        )
        closed = self.server.goal_tactic(context, TacticExpr(INCLUSION_PROOF))
        delivery = self.server.export_delivery(
            name,
            closed,
            origin_state=origin,
            context_state=context,
            context_proof=INCLUSION_PROOF,
            verifier=self.verifier,
            max_heartbeats=200_000,
        )
        return origin, context, closed, delivery

    def test_equation_and_inclusion_verify_in_fresh_sessions(self):
        _, _, equation_closed, equation = self.export_equation()
        self.assertTrue(equation.independently_verifiable, equation.detail)
        self.assertEqual(equation.reason, None)
        self.assertIn("Nat.add_comm n m", equation.proof)
        self.assertEqual(equation.report.max_heartbeats, 200_000)

        _, _, inclusion_closed, inclusion = self.export_inclusion()
        self.assertTrue(inclusion.independently_verifiable, inclusion.detail)
        self.assertIn("hBC (hAB hx)", inclusion.proof)
        self.assertIn("A ⊆ B", inclusion.statement)
        self.assertIn("B ⊆ C", inclusion.statement)
        context_names = {item.name for item in inclusion.context}
        self.assertGreaterEqual(context_names, {"α", "A", "B", "C", "hAB", "hBC"})
        self.assertIn("hAB : A ⊆ B (explicit binder)", inclusion.context_description)

        implicit_origin = self.server.goal_start(IMPLICIT_EQ_STATEMENT)
        implicit_context = self.server.goal_tactic(
            implicit_origin,
            "intro α x y z hxy hyz",
        )
        implicit_closed = self.server.goal_tactic(
            implicit_context,
            "exact Eq.trans hxy hyz",
        )
        implicit_equality = self.server.export_delivery(
            "test_implicit_type_equality",
            implicit_closed,
            origin_state=implicit_origin,
            context_state=implicit_context,
            context_proof="Eq.trans hxy hyz",
            verifier=self.verifier,
            max_heartbeats=200_000,
        )
        self.assertTrue(implicit_equality.independently_verifiable, implicit_equality.detail)
        self.assertTrue(
            any(item.name == "α" and item.implicit for item in implicit_equality.context),
            implicit_equality.context_description,
        )
        implicit_context_check = verify_delivery(
            implicit_equality,
            self.verifier,
            use_context=True,
            max_heartbeats=200_000,
        )
        self.assertTrue(implicit_context_check.independently_verifiable, implicit_context_check.detail)

        for closed in (equation_closed, inclusion_closed, implicit_closed):
            printed = self.server.run(
                "goal.print",
                {"stateId": closed.state_id, "rootExpr": True, "goals": True},
            )
            self.assertNotIn("error", printed)
            self.assertEqual(printed["goals"], [])
            self.assertFalse(printed["rootHasMVar"])

    def test_renamed_context_is_stable_and_missing_premise_is_rejected(self):
        _, context, _, inclusion = self.export_inclusion("test_inclusion_variants")

        renamed = verify_delivery(
            inclusion,
            self.verifier,
            renames=RENAMED_ENVIRONMENT,
            use_context=True,
        )
        self.assertTrue(renamed.independently_verifiable, renamed.detail)
        self.assertIn("firstInclusion : leftSet ⊆ middleSet", renamed.source)
        self.assertIn("secondInclusion : middleSet ⊆ rightSet", renamed.source)
        self.assertIn("secondInclusion (firstInclusion member)", renamed.source)

        missing = verify_delivery(
            inclusion,
            self.verifier,
            omitted_context={"hAB"},
            use_context=True,
        )
        self.assertFalse(missing.independently_verifiable)
        self.assertEqual(missing.reason, RejectReason.MISSING_PREMISE)
        self.assertIn("hAB", missing.report.missing_symbols)
        self.assertIn("Unknown identifier `hAB`", missing.detail)
        self.assertNotIn("(hAB : A ⊆ B)", missing.source)

        original_context = self.server.run(
            "goal.print",
            {"stateId": context.state_id, "goals": True},
        )
        self.assertEqual(len(original_context["goals"]), 1)
        self.assertEqual(original_context["goals"][0]["target"]["pp"], "A ⊆ C")

    def test_open_branch_is_not_exported_as_success(self):
        origin = self.server.goal_start(OPEN_BRANCH_STATEMENT)
        context = self.server.goal_tactic(origin, "intro p q")
        open_state = self.server.goal_tactic(context, "apply And.intro")
        self.assertEqual(len(open_state.goals), 2)

        delivery = self.server.export_delivery(
            "test_open_branch",
            open_state,
            origin_state=origin,
            context_state=context,
            verifier=self.verifier,
        )
        self.assertFalse(delivery.independently_verifiable)
        self.assertEqual(delivery.reason, RejectReason.OPEN_GOALS)
        self.assertIn("2 open goal(s)", delivery.detail)

    def test_extra_axiom_and_unknown_dependency_are_rejected(self):
        unknown_axiom = ProofDelivery(
            name="test_unknown_axiom",
            statement="∀ (p : Prop), p",
            proof="cheat p",
        )
        result = verify_delivery(unknown_axiom, self.verifier)
        self.assertFalse(result.independently_verifiable)
        self.assertEqual(result.reason, RejectReason.MISSING_DEPENDENCY)
        self.assertIn("cheat", result.report.missing_symbols)

        bundled_source = (
            "axiom cheat : ∀ (p : Prop), p\n"
            "theorem test_bundled_axiom : ∀ (p : Prop), p := cheat p\n"
        )
        bundled = ProofDelivery(
            name="test_bundled_axiom",
            statement="∀ (p : Prop), p",
            source=bundled_source,
        )
        result = verify_delivery(bundled, self.verifier)
        self.assertFalse(result.independently_verifiable)
        self.assertEqual(result.reason, RejectReason.INVALID_ARTIFACT)
        self.assertIn("unsupported declaration `axiom cheat`", result.detail)

    def test_output_limit_json_roundtrip_and_missing_verifier(self):
        _, _, _, equation = self.export_equation("test_limits_roundtrip")
        limited = verify_delivery(equation, self.verifier, max_output_size=40)
        self.assertEqual(limited.reason, RejectReason.OUTPUT_TOO_LARGE)
        self.assertFalse(limited.independently_verifiable)

        test_tmp_root = REPO_ROOT / "tmp"
        test_tmp_root.mkdir(parents=True, exist_ok=True)
        path = test_tmp_root / "test-delivery-roundtrip.json"
        try:
            write_delivery_json(equation, path)
            restored = read_delivery_json(path)
            self.assertEqual(restored.name, equation.name)
            self.assertEqual(restored.proof, equation.proof)
            roundtrip = verify_delivery(restored, self.verifier)
            self.assertTrue(roundtrip.independently_verifiable, roundtrip.detail)

            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertNotIn("history", payload)
            self.assertNotIn("replHistory", payload)
            self.assertLess(len(path.read_text(encoding="utf-8")), 30_000)
        finally:
            path.unlink(missing_ok=True)

        missing_verifier = FreshReplVerifier(
            repl_path=Path(tempfile.gettempdir()) / "missing-pantograph-repl.exe",
        )
        report = missing_verifier.check("theorem missing_verifier_probe : True := True.intro\n")
        self.assertFalse(report.ok)
        self.assertEqual(report.reason, RejectReason.VERIFIER_UNAVAILABLE)

    def test_missing_initial_module_is_classified(self):
        verifier = FreshReplVerifier(
            imports=["Init.ThisModuleDoesNotExist"],
            wall_timeout=5.0,
        )
        report = verifier.check("theorem missing_module_probe : True := True.intro\n")
        self.assertFalse(report.ok)
        self.assertEqual(report.reason, RejectReason.MISSING_DEPENDENCY)
        self.assertIn("Init.ThisModuleDoesNotExist", report.messages[0].data)

    def test_wall_timeout_is_classified(self):
        report = self.verifier.check(
            "theorem timeout_probe : True := by repeat skip\n",
            wall_timeout=1.5,
        )
        self.assertFalse(report.ok)
        self.assertEqual(report.reason, RejectReason.WALL_TIMEOUT)
        self.assertGreaterEqual(report.duration_seconds, 1.4)


if __name__ == "__main__":
    unittest.main()
