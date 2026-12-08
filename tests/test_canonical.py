import unittest

from alectryon.core import Hypothesis

from goaldiff.core.canonical import canonicalize


def hyps(*specs):
    return [Hypothesis([name], None, htype) for name, htype in specs]


class CanonicalizeTest(unittest.TestCase):
    def test_display_rename_is_erased(self):
        left = canonicalize(
            hyps(("n", "nat"), ("H", "n > 0")), "n >= 1")
        right = canonicalize(
            hyps(("k", "nat"), ("Hk", "k > 0")), "k >= 1")
        self.assertEqual(left.fingerprint(), right.fingerprint())

    def test_references_in_later_hyps_follow_slots(self):
        left = canonicalize(
            hyps(("n", "nat"), ("m", "nat"), ("H", "n = m")), "n + m = 0")
        right = canonicalize(
            hyps(("a", "nat"), ("b", "nat"), ("Hab", "a = b")), "a + b = 0")
        self.assertEqual(left.fingerprint(), right.fingerprint())

    def test_genuine_type_change_is_not_erased(self):
        forward = canonicalize(
            hyps(("n", "nat"), ("m", "nat"), ("H", "n = m")), "n + n = m + m")
        reversed_ = canonicalize(
            hyps(("n", "nat"), ("m", "nat"), ("H", "m = n")), "n + n = m + m")
        self.assertNotEqual(forward.fingerprint(), reversed_.fingerprint())

    def test_conclusion_change_is_detected(self):
        same_hyps = hyps(("n", "nat"))
        self.assertNotEqual(
            canonicalize(same_hyps, "n = 0").fingerprint(),
            canonicalize(same_hyps, "n = 1").fingerprint())

    def test_grouped_names_get_distinct_slots(self):
        grouped = [Hypothesis(["n", "m"], None, "nat"),
                   Hypothesis(["H"], None, "n = m")]
        canon = canonicalize(grouped, "n + m = 0")
        self.assertEqual(canon.hypotheses[0].slots, ("?h0", "?h1"))
        # H's type references both slots positionally.
        self.assertEqual(canon.hypotheses[1].type,
                         ("?h0", "=", "?h1"))

    def test_qualified_name_not_captured_by_local_rename(self):
        # A local name ``n`` must not rewrite inside a qualified ``Datatypes.n``.
        canon = canonicalize(hyps(("n", "Datatypes.nat")), "Datatypes.n = n")
        conclusion = canon.conclusion
        self.assertIn("Datatypes.n", conclusion)
        self.assertIn("?h0", conclusion)


if __name__ == "__main__":
    unittest.main()
