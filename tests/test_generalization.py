import os
import unittest

from lean_interact.config import LeanREPLConfig
from lean_interact.generalization import (
    InstantiationTarget,
    check_candidate_generalization,
)
from lean_interact.interface import Command
from lean_interact.server import LeanServer

# A local, pre-built REPL can be pointed to directly (useful offline); otherwise the
# default git-based setup is used, as in the other test suites of this repository.
LOCAL_REPL_PATH = os.environ.get("LEAN_INTERACT_LOCAL_REPL_PATH")
LAKE_PATH = os.environ.get("LEAN_INTERACT_LAKE_PATH", "lake")

# The original universe-polymorphic statement: a short lemma about a map preserving
# the length of a list. Its proof is still pending (`sorry`).
ORIGINAL = """theorem map_preserves_length.{u} {α β : Type u} (f : α → β) (xs : List α) :
    (xs.map f).length = xs.length := sorry"""

# Control statement: the higher-order parameters genuinely depend on each other
# (`β` depends on `α`, and the type of `f` mentions both).
ORIGINAL_DEP = """theorem map_preserves_length_dep.{u} {α : Type u} {β : α → Type u}
    (f : ∀ a, β a) (xs : List α) :
    (xs.map fun a => Sigma.mk a (f a)).length = xs.length := sorry"""

# A genuinely general candidate: it never mentions the element type.
GENERAL_CANDIDATE = """induction xs with
| nil => rfl
| cons x xs ih => simp [List.map, ih]"""

# A candidate that only passes the low-level (`Nat`) sample: `cases x` requires the
# elements to be natural numbers and fails on lifted types.
NAT_ONLY_CANDIDATE = """induction xs with
| nil => rfl
| cons x xs ih => cases x <;> simp [List.map, ih]"""

# A candidate with a missing premise: the `cons` case is left open.
PARTIAL_CANDIDATE = """induction xs with
| nil => rfl
| cons x xs ih => sorry"""

LOW_TARGET = InstantiationTarget(
    name="low",
    declaration="""theorem map_preserves_length_low (f : Nat → Nat) (xs : List Nat) :
    (xs.map f).length = xs.length""",
    downstream=(
        """theorem use_low_1 (xs : List Nat) : (xs.map Nat.succ).length = xs.length :=
  map_preserves_length_low Nat.succ xs""",
        """theorem use_low_2 (g : Nat → Nat) (a b : List Nat) :
    (a.map g).length = a.length ∧ (b.map g).length = b.length :=
  ⟨map_preserves_length_low g a, map_preserves_length_low g b⟩""",
    ),
)

HIGH_TARGET = InstantiationTarget(
    name="high",
    declaration="""theorem map_preserves_length_high (f : Type → Type) (xs : List Type) :
    (xs.map f).length = xs.length""",
    downstream=(
        """theorem use_high_1 (xs : List Type) : (xs.map id).length = xs.length :=
  map_preserves_length_high id xs""",
        """theorem use_high_2 (g : Type → Type) (a b : List Type) :
    (a.map g).length = a.length ∧ (b.map g).length = b.length :=
  ⟨map_preserves_length_high g a, map_preserves_length_high g b⟩""",
    ),
)

EXTRA_TARGET = InstantiationTarget(
    name="extra",
    declaration="""theorem map_preserves_length_extra (f : Bool → Bool) (xs : List Bool) :
    (xs.map f).length = xs.length""",
)

DEP_LOW_TARGET = InstantiationTarget(
    name="dep_low",
    declaration="""theorem dep_low (f : ∀ n : Nat, Fin (n + 1)) (xs : List Nat) :
    (xs.map fun a => Sigma.mk a (f a)).length = xs.length""",
    downstream=(
        """theorem dep_low_use_1 (xs : List Nat) :
    (xs.map fun a => Sigma.mk a (⟨0, Nat.succ_pos a⟩ : Fin (a + 1))).length = xs.length :=
  dep_low (fun n => ⟨0, Nat.succ_pos n⟩) xs""",
        """theorem dep_low_use_2 (f : ∀ n : Nat, Fin (n + 1)) (a b : List Nat) :
    (a.map fun x => Sigma.mk x (f x)).length = a.length
      ∧ (b.map fun x => Sigma.mk x (f x)).length = b.length :=
  ⟨dep_low f a, dep_low f b⟩""",
    ),
)

DEP_HIGH_TARGET = InstantiationTarget(
    name="dep_high",
    declaration="""theorem dep_high (f : ∀ T : Type, T → Type) (xs : List Type) :
    (xs.map fun a => Sigma.mk a (f a)).length = xs.length""",
    downstream=(
        """theorem dep_high_use_1 (xs : List Type) :
    (xs.map fun a => Sigma.mk a ((fun (T : Type) (_ : T) => Nat) a)).length = xs.length :=
  dep_high (fun _ _ => Nat) xs""",
        """theorem dep_high_use_2 (f : ∀ T : Type, T → Type) (a b : List Type) :
    (a.map fun x => Sigma.mk x (f x)).length = a.length
      ∧ (b.map fun x => Sigma.mk x (f x)).length = b.length :=
  ⟨dep_high f a, dep_high f b⟩""",
    ),
)


class TestGeneralizationCheck(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        if LOCAL_REPL_PATH:
            config = LeanREPLConfig(
                local_repl_path=LOCAL_REPL_PATH,
                lake_path=LAKE_PATH,
                build_repl=False,
            )
        else:
            config = LeanREPLConfig(lake_path=LAKE_PATH)
        cls.server = LeanServer(config)

    @classmethod
    def tearDownClass(cls):
        cls.server.kill()

    def test_general_candidate_accepted_across_levels(self):
        report = check_candidate_generalization(
            self.server, ORIGINAL, GENERAL_CANDIDATE, [LOW_TARGET, HIGH_TARGET]
        )
        self.assertTrue(report.accepted)
        self.assertEqual([r.success for r in report.targets], [True, True])
        # the proven instances are usable by the caller at both levels
        self.assertEqual(
            report.usable_instances,
            ["map_preserves_length_low", "map_preserves_length_high"],
        )
        for result in report.targets:
            self.assertEqual(result.errors, [])
            self.assertEqual(result.downstream_errors, [])
            self.assertEqual(result.missing_premises, [])

    def test_term_candidate_accepted_across_levels(self):
        report = check_candidate_generalization(
            self.server,
            ORIGINAL,
            "List.length_map f",
            [LOW_TARGET, HIGH_TARGET],
            proof_kind="term",
        )
        self.assertTrue(report.accepted)
        self.assertEqual(len(report.usable_instances), 2)

    def test_nat_only_candidate_fails_at_higher_level(self):
        report = check_candidate_generalization(
            self.server, ORIGINAL, NAT_ONLY_CANDIDATE, [LOW_TARGET, HIGH_TARGET]
        )
        # the candidate passes the low-level sample but must not be accepted
        self.assertFalse(report.accepted)
        low, high = report.targets
        self.assertTrue(low.success)
        self.assertFalse(high.success)
        self.assertEqual(report.usable_instances, ["map_preserves_length_low"])
        # the report points at the restricted declaration of the failing level,
        # not arbitrarily at the first goal
        self.assertEqual(high.declaration_name, "map_preserves_length_high")
        self.assertNotEqual(high.errors, [])
        start, end = high.declaration_span
        for error in high.errors:
            self.assertGreaterEqual(error.start_pos.line, start)
            self.assertLessEqual(error.start_pos.line, end)
        self.assertEqual(high.downstream_errors, [])

    def test_dependent_higher_order_control(self):
        # control: higher-order parameters genuinely depend on each other
        report = check_candidate_generalization(
            self.server, ORIGINAL_DEP, GENERAL_CANDIDATE, [DEP_LOW_TARGET, DEP_HIGH_TARGET]
        )
        self.assertTrue(report.accepted)
        self.assertEqual(report.usable_instances, ["dep_low", "dep_high"])

        nat_only = check_candidate_generalization(
            self.server, ORIGINAL_DEP, NAT_ONLY_CANDIDATE, [DEP_LOW_TARGET, DEP_HIGH_TARGET]
        )
        self.assertFalse(nat_only.accepted)
        self.assertTrue(nat_only.targets[0].success)
        self.assertFalse(nat_only.targets[1].success)
        self.assertEqual(nat_only.targets[1].declaration_name, "dep_high")

    def test_missing_premises_are_reported(self):
        report = check_candidate_generalization(
            self.server, ORIGINAL, PARTIAL_CANDIDATE, [LOW_TARGET]
        )
        self.assertFalse(report.accepted)
        (result,) = report.targets
        self.assertFalse(result.success)
        # no hard errors, but the caller sees which premises are still missing
        self.assertEqual(result.errors, [])
        self.assertEqual(len(result.missing_premises), 1)
        self.assertIn("⊢", result.missing_premises[0])
        self.assertIn("cons", result.missing_premises[0])
        self.assertEqual(report.missing_premises["low"], result.missing_premises)

    def test_original_obligations_not_replaced_by_instances(self):
        report = check_candidate_generalization(
            self.server, ORIGINAL, GENERAL_CANDIDATE, [LOW_TARGET, HIGH_TARGET]
        )
        self.assertTrue(report.accepted)
        # stage progress: the original pending declaration is not discharged by
        # the instantiated results
        self.assertEqual(len(report.pending_obligations), 1)
        self.assertIn("⊢", report.pending_obligations[0])
        self.assertIn("Type u", report.original.constraints[0])
        # the re-read between the low- and high-level checks still returns the full
        # constraints and remaining obligations of the uninstantiated statement
        self.assertIsNotNone(report.reread)
        self.assertEqual(report.reread.constraints, report.original.constraints)
        self.assertEqual(report.reread.obligations, report.original.obligations)
        # the session environment still serves the uninstantiated declaration
        response = self.server.run(Command(cmd="#check @map_preserves_length", env=report.session_env))
        self.assertFalse(response.has_errors())
        self.assertIn("Type u", response.messages[0].data)

    def test_max_targets_limits_checked_goals(self):
        report = check_candidate_generalization(
            self.server,
            ORIGINAL,
            GENERAL_CANDIDATE,
            [LOW_TARGET, HIGH_TARGET, EXTRA_TARGET],
            max_targets=1,
        )
        self.assertEqual(len(report.targets), 1)
        self.assertEqual([t.name for t in report.skipped_targets], ["high", "extra"])
        # not every required level was verified, so the candidate is not accepted
        self.assertFalse(report.accepted)

    def test_repeated_checks_in_same_session_have_stable_latency(self):
        env = None
        durations = []
        envs = []
        for _ in range(3):
            report = check_candidate_generalization(
                self.server, ORIGINAL, GENERAL_CANDIDATE, [LOW_TARGET, HIGH_TARGET], env=env
            )
            self.assertTrue(report.accepted)
            env = report.session_env
            envs.append(env)
            durations.append(report.elapsed_seconds)
        # the same already-loaded session environment is reused across checks
        self.assertEqual(envs, [envs[0]] * 3)
        # latency stays stable when re-checking a finite set of levels
        self.assertLess(max(durations), 60)
        self.assertLess(max(durations), 5 * min(durations) + 1)


if __name__ == "__main__":
    unittest.main()
