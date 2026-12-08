import unittest

from goaldiff.core.tokens import fingerprint, tokenize


class TokenizerTest(unittest.TestCase):
    def test_splits_identifiers_operators_and_brackets(self):
        self.assertEqual(
            tokenize("map f (g x ++ ys) = z"),
            ("map", "f", "(", "g", "x", "++", "ys", ")", "=", "z"))

    def test_keeps_primed_and_qualified_idents(self):
        self.assertEqual(tokenize("n'"), ("n'",))
        self.assertEqual(
            tokenize("Coq.Init.Datatypes.nat"),
            ("Coq.Init.Datatypes.nat",))

    def test_arrows_and_conjunctions_are_single_tokens(self):
        self.assertEqual(tokenize("A -> B /\\ C"),
                         ("A", "->", "B", "/\\", "C"))

    def test_layout_independent(self):
        single = "map f (map g xs ++ ys) = map f ys"
        wrapped = "map f\n  (map g xs ++ ys) =\nmap f ys"
        self.assertEqual(fingerprint(single), fingerprint(wrapped))

    def test_extra_whitespace_never_changes_fingerprint(self):
        base = fingerprint("n + 0 = n")
        self.assertEqual(base, fingerprint("n  +  0  =  n"))
        self.assertEqual(base, fingerprint("n\t+\n0 =   n"))

    def test_numerals_distinguish_obligations(self):
        self.assertNotEqual(fingerprint("x = 0"), fingerprint("x = 1"))


if __name__ == "__main__":
    unittest.main()
