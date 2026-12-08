import unittest

from alectryon.core import Goal, Hypothesis

from goaldiff.core.obligations import (
    BackendResult, Obligation, Step, diff_results)


def make_step(index, conclusion, hyp_specs=(), sentence="s."):
    hyps = [Hypothesis(list(names), None, htype)
            for names, htype in hyp_specs]
    goal = Goal(None, conclusion, hyps)
    return Step(index, sentence, (Obligation.from_goal(0, goal),))


def result(backend, steps, ok=True, error=None):
    return BackendResult(backend=backend, steps=list(steps), ok=ok, error=error)


class DiffTest(unittest.TestCase):
    def test_identical_run_is_same(self):
        step = make_step(0, "n = 0")
        diffs = diff_results(result("L", [step]), result("R", [step]))
        self.assertEqual([d.status for d in diffs], ["same"])

    def test_layout_only_diff_keeps_fingerprint(self):
        left = make_step(0, "n = 0")
        right = Step(0, "s.", (
            Obligation.from_goal(0, Goal(None, "n =\n0", [])),))
        diffs = diff_results(result("L", [left]), result("R", [right]))
        self.assertEqual(diffs[0].status, "layout")
        self.assertEqual(left.fingerprint, right.fingerprint)

    def test_renamed_hypotheses_are_same_obligation(self):
        left = make_step(0, "n >= 1",
                         [(["n"], "nat"), (["H"], "n > 0")])
        right = make_step(0, "k >= 1",
                          [(["k"], "nat"), (["Hk"], "k > 0")])
        diffs = diff_results(result("L", [left]), result("R", [right]))
        # Raw display strings differ (n/k, H/Hk) but the canonical
        # fingerprints match, so this is a layout-only difference, not a new
        # obligation.
        self.assertEqual(diffs[0].status, "layout")
        self.assertEqual(left.fingerprint, right.fingerprint)

    def test_changed_hypothesis_type_is_flagged_and_located(self):
        left = make_step(0, "n + n = m + m",
                         [(["n", "m"], "nat"), (["H"], "n = m")])
        right = make_step(0, "n + n = m + m",
                          [(["n", "m"], "nat"), (["H"], "m = n")])
        diffs = diff_results(result("L", [left]), result("R", [right]))
        self.assertEqual(diffs[0].status, "changed")
        self.assertIn("hypothesis #1 type changed", diffs[0].detail)

    def test_partial_backend_marks_unmatched_tail(self):
        shared = make_step(0, "n = 0")
        only_left = make_step(1, "n = 1")
        left = result("L", [shared, only_left])
        right = result("R", [shared], ok=False, error="boom")
        diffs = diff_results(left, right)
        self.assertEqual([d.status for d in diffs],
                         ["same", "unmatched"])
        self.assertEqual(diffs[1].detail, "missing on right")
        # The step both sides confirmed is still present.
        self.assertIsNotNone(diffs[0].left)
        self.assertIsNotNone(diffs[0].right)

    def test_goal_count_change_is_located(self):
        two_goal = Goal(None, "x", [])
        left = Step(0, "s.", (
            Obligation.from_goal(0, Goal(None, "a", [])),
            Obligation.from_goal(1, two_goal)))
        right = make_step(0, "a")
        diffs = diff_results(result("L", [left]), result("R", [right]))
        self.assertEqual(diffs[0].status, "changed")
        self.assertIn("goal count", diffs[0].detail)


if __name__ == "__main__":
    unittest.main()
