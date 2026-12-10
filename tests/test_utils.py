import unittest

from lean_interact.utils import (
    CommentSpan,
    clean_last_theorem_string,
    clean_theorem_string,
    extract_last_theorem,
    indent_code,
    lean_comment_spans,
    lean_comments_ranges,
    remove_lean_comments,
    split_conclusion,
    split_implementation,
)


class TestLeanUtils(unittest.TestCase):
    def test_indent_code(self):
        code = "theorem my_theorem : True := by\n  sorry"
        expected = "  theorem my_theorem : True := by\n    sorry"
        self.assertEqual(indent_code(code, 2), expected)

    def test_lean_comments_ranges(self):
        code = "/- This is a comment -/\ntheorem my_theorem : True := by\n-- single line comment\n  sorry"
        comment_ranges = lean_comments_ranges(code)
        expected_first_comment = "/- This is a comment -/"
        expected_second_comment = "-- single line comment"
        self.assertEqual(code[comment_ranges[0][0] : comment_ranges[0][1]], expected_first_comment)
        self.assertEqual(code[comment_ranges[1][0] : comment_ranges[1][1]], expected_second_comment)

    def test_remove_lean_comments(self):
        code = "/- This is a comment -/\ntheorem my_theorem : True := by\n-- single line comment\n  sorry"
        expected = "\ntheorem my_theorem : True := by\n\n  sorry"
        self.assertEqual(remove_lean_comments(code), expected)

    def test_remove_lean_comments_non_opened(self):
        code = " This is a comment -/\ntheorem my_theorem : True := by\n-- single line comment\n  sorry"
        expected = "\ntheorem my_theorem : True := by\n\n  sorry"
        self.assertEqual(remove_lean_comments(code), expected)

    def test_single_line_comment_without_newline_keeps_its_range(self):
        code = "theorem x : True := by\n  sorry -- trailing"
        ranges = lean_comments_ranges(code)
        self.assertEqual(len(ranges), 1)
        start, end = ranges[0]
        self.assertEqual(code[start:end], "-- trailing")
        self.assertEqual(remove_lean_comments(code), "theorem x : True := by\n  sorry ")

    def test_comment_spans_record_pending_multiline_comment(self):
        code = "theorem x : True := by\n  sorry\n/- unfinished"
        spans = lean_comment_spans(code)
        self.assertEqual(len(spans), 1)
        span = spans[0]
        self.assertIsInstance(span, CommentSpan)
        self.assertFalse(span.closed)
        self.assertTrue(span.open)
        self.assertEqual(span.actual_range, (code.index("/-"), len(code)))
        self.assertIsNone(span.requested_end)

    def test_comment_spans_record_complete_multiline_comment(self):
        code = "theorem x : True := by /- done -/ sorry"
        spans = lean_comment_spans(code)
        self.assertEqual(len(spans), 1)
        self.assertTrue(spans[0].closed)
        self.assertTrue(spans[0].complete)
        self.assertEqual(spans[0].multiline, True)

    def test_duplicate_comment_markers_keep_positions(self):
        code = "-- same\nfoo -- same\nbar -- same"
        ranges = lean_comments_ranges(code, remove_single_line_comments=True)
        self.assertEqual(len(ranges), 3)
        self.assertEqual([code[start:end] for start, end in ranges], ["-- same", "-- same", "-- same"])
        self.assertEqual(remove_lean_comments(code), "\nfoo \nbar ")

    def test_adjacent_comment_ranges_do_not_lose_text(self):
        code = "a/- first -/b/- second -/c"
        ranges = lean_comments_ranges(code)
        self.assertEqual(len(ranges), 2)
        self.assertEqual(code[ranges[0][1] : ranges[1][0]], "b")
        self.assertEqual(remove_lean_comments(code), "abc")

    def test_split_implementation(self):
        declaration = "theorem my_theorem : True := by\n  sorry"
        split_idx = split_implementation(declaration)
        expected_first = "theorem my_theorem : True "
        expected_second = ":= by\n  sorry"
        self.assertEqual(declaration[:split_idx], expected_first)
        self.assertEqual(declaration[split_idx:], expected_second)

    def test_split_conclusion(self):
        declaration = "theorem my_theorem : True := by\n  sorry"
        split_idx = split_conclusion(declaration)
        expected_first = "theorem my_theorem "
        expected_second = ": True := by\n  sorry"
        self.assertEqual(declaration[:split_idx], expected_first)
        self.assertEqual(declaration[split_idx:], expected_second)

    def test_clean_theorem_string(self):
        theorem_string = "/- comment -/ theorem my_theorem  : \nTrue := by\n  sorry"
        expected = "theorem dummy : \nTrue"
        self.assertEqual(clean_theorem_string(theorem_string, "dummy", add_sorry=False), expected)

    def test_clean_theorem_string_partial_comment_1(self):
        theorem_string = "comment -/ theorem my_theorem  : \nTrue := by\n  sorry"
        expected = "theorem dummy : \nTrue"
        self.assertEqual(clean_theorem_string(theorem_string, "dummy", add_sorry=False), expected)

    def test_clean_theorem_string_partial_comment_2(self):
        theorem_string = """
lemma integrable_x_mul_Smooth1 (SmoothingF : ℝ → ℝ) (ε : ℝ) (hF : ∀ x, 0 ≤ SmoothingF x) (hF' : ContinuousWithDeriv (fun x ↦ SmoothingF x / x) ℝ) (hsupp :
support (fun x ↦ SmoothingF x) = Icc (1/2) 2) (htotal : ∫ x : ℝ in Ioi 0, SmoothingF x / x) = 1) :
  IntegrableOn (fun x : ℝ ↦ x * SmoothingF x) (Ioi 0) :=
  sorry -/"""
        self.assertIsNone(clean_theorem_string(theorem_string, "integrable_x_mul_Smooth1", add_sorry=False))

    def test_clean_theorem_string_hard(self):
        theorem_string = "theorem test (h := 1): let x := 1; x = 1 := by\n  sorry"
        expected = "theorem dummy (h := 1): let x := 1; x = 1"
        self.assertEqual(clean_theorem_string(theorem_string, "dummy", add_sorry=False), expected)

    def test_clean_theorem_string_hard_real(self):
        theorem_string = """theorem nrRealPlaces_eq_zero [IsCyclotomicExtension {n} ℚ K]
  (hn : 2 < n) :
  haveI := IsCyclotomicExtension.numberField {n} ℚ K
  NrRealPlaces K = 0 := by
have := IsCyclotomicExtension.numberField {n} ℚ K
apply (IsCyclotomicExtension.zeta_spec n ℚ K).nrRealPlaces_eq_zero_of_two_lt h"""
        expected = """theorem dummy [IsCyclotomicExtension {n} ℚ K]
  (hn : 2 < n) :
  haveI := IsCyclotomicExtension.numberField {n} ℚ K
  NrRealPlaces K = 0"""
        self.assertEqual(clean_theorem_string(theorem_string, "dummy", add_sorry=False), expected)

    def test_clean_theorem_string_real_edge_case(self):
        theorem_string = """lemma ZetaNear1BndExact:
    ∃ (c : ℝ) (_ : 0 < c), ∀ (σ : ℝ) (_ : σ ∈ Ioc 1 2), ‖ζ σ‖ ≤ c / (σ - 1) := by sorry"""
        expected = """theorem dummy :
    ∃ (c : ℝ) (_ : 0 < c), ∀ (σ : ℝ) (_ : σ ∈ Ioc 1 2), ‖ζ σ‖ ≤ c / (σ - 1)"""
        self.assertEqual(clean_theorem_string(theorem_string, "dummy", add_sorry=False), expected)

    def test_extract_last_theorem(self):
        code = "/- comment -/ theorem my_theorem : True := by\n  sorry"
        start_idx = extract_last_theorem(code)
        expected_output = "theorem my_theorem : True := by\n  sorry"
        self.assertEqual(code[start_idx:], expected_output)

    def test_clean_last_theorem_string(self):
        code = "/- comment -/\ntheorem my_theorem : True := by\n  sorry"
        expected = "/- comment -/\ntheorem dummy : True"
        self.assertEqual(clean_last_theorem_string(code, "dummy"), expected)


if __name__ == "__main__":
    unittest.main()
