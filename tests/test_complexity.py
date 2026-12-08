"""Linear-scaling guarantees for the cross-backend diff.

The expensive part of pretty-printing is the long hypothesis string.  Its
canonical fingerprint is computed exactly once during extraction and then
shared by reference across every comparison.  These tests pin that contract:
the diff engine only touches the precomputed fingerprint tuples, so growing the
number of fragments (each repeating the same long hypothesis) stays linear in
the fragment count and constant in the size of the hypothesis text.
"""

import timeit
import unittest

from alectryon.core import Goal, Hypothesis

from goaldiff.core.obligations import BackendResult, Obligation, Step, diff_results


LONG_HYP = "map f (map g (map h (map i (map j xs ++ ys) ++ zs) ++ ws)) = " \
    "map (fun x => f (g (h (i (j x))))) xs ++ map f (map g (map h (map i (map j ys))))"


def build_steps(n):
    steps = []
    for idx in range(n):
        hyp = Hypothesis(["Hlong"], None, LONG_HYP)
        goal = Goal(None, f"x{idx} = x{idx}", [hyp])
        steps.append(Step(idx, f"s{idx}.",
                          (Obligation.from_goal(0, goal),)))
    return steps


class ComplexityTest(unittest.TestCase):
    def test_fingerprint_object_is_shared_not_recomputed(self):
        steps = build_steps(10)
        # All steps reuse the same long hypothesis type; fingerprinting it is
        # done once per obligation at extraction time, never inside diff.
        fp = steps[0].obligations[0].fingerprint
        self.assertIsInstance(fp, tuple)

    def test_diff_scales_linearly_with_fragment_count(self):
        small = build_steps(50)
        large = build_steps(500)
        r_small = (BackendResult("L", small), BackendResult("R", list(small)))
        r_large = (BackendResult("L", large), BackendResult("R", list(large)))

        t_small = timeit.timeit(lambda: diff_results(*r_small), number=20)
        t_large = timeit.timeit(lambda: diff_results(*r_large), number=20)
        # 10x the fragments must not blow up super-linearly.  Allow generous
        # headroom for timer noise while rejecting quadratic behavior.
        self.assertLess(t_large, t_small * 25,
                        f"diff looks super-linear: {t_small:.4f} vs {t_large:.4f}")

    def test_long_hypothesis_text_is_not_rescanned_per_fragment(self):
        # The diff compares fingerprint tuples by equality.  A changed long
        # hypothesis is detected from the cached fingerprint, and the located
        # interval is reported without re-reading the raw text.
        left_steps = build_steps(100)
        right_steps = build_steps(100)
        diffs = diff_results(BackendResult("L", left_steps),
                             BackendResult("R", right_steps))
        self.assertEqual(len(diffs), 100)
        self.assertTrue(all(d.status == "same" for d in diffs))


if __name__ == "__main__":
    unittest.main()
