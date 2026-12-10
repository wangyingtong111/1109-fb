import unittest

from lean_interact.interface import Message, Pos, Range, Sorry, message_intersects_code


class TestPosOrdering(unittest.TestCase):
    def test_total_ordering(self):
        self.assertLess(Pos(line=1, column=0), Pos(line=1, column=5))
        self.assertLess(Pos(line=1, column=9), Pos(line=2, column=0))
        self.assertGreater(Pos(line=2, column=0), Pos(line=1, column=9))
        self.assertLessEqual(Pos(line=1, column=5), Pos(line=1, column=5))
        self.assertGreaterEqual(Pos(line=1, column=5), Pos(line=1, column=5))

    def test_mixed_type_comparison_does_not_crash(self):
        pos = Pos(line=1, column=0)
        for operation in (lambda a, b: a < b, lambda a, b: a > b, lambda a, b: a <= b, lambda a, b: a >= b):
            with self.assertRaises(TypeError):
                operation(pos, 42)


class TestRange(unittest.TestCase):
    def setUp(self):
        self.start = Pos(line=1, column=0)
        self.finish = Pos(line=1, column=5)

    def test_swap_invariant_equality(self):
        ordered = Range(synthetic=False, start=self.start, finish=self.finish)
        swapped = Range(synthetic=False, start=self.finish, finish=self.start)
        self.assertEqual(ordered, swapped)

    def test_endpoints_are_canonical_and_preserve_provenance(self):
        ordered = Range(synthetic=False, start=self.start, finish=self.finish)
        swapped = Range(synthetic=False, start=self.finish, finish=self.start)
        self.assertEqual(ordered.endpoints, (self.start, self.finish))
        self.assertEqual(swapped.endpoints, (self.start, self.finish))
        # The original, separately identifiable positions stay accessible.
        self.assertIs(swapped.start, self.finish)
        self.assertIs(swapped.finish, self.start)

    def test_coincident_endpoints_remain_a_full_pair(self):
        coincident = Range(synthetic=False, start=self.finish, finish=self.finish)
        self.assertEqual(coincident.endpoints, (self.finish, self.finish))
        self.assertIsNot(coincident.start, None)
        self.assertIsNot(coincident.finish, None)
        self.assertNotEqual(coincident, Range(synthetic=False, start=self.start, finish=self.finish))

    def test_distinct_endpoints_are_not_equal(self):
        base = Range(synthetic=False, start=self.start, finish=self.finish)
        different = Range(synthetic=False, start=self.start, finish=Pos(line=1, column=9))
        self.assertNotEqual(base, different)

    def test_equality_ignores_synthetic_flag(self):
        # Backward-compatible endpoint-only equality.
        self.assertEqual(
            Range(synthetic=False, start=self.start, finish=self.finish),
            Range(synthetic=True, start=self.start, finish=self.finish),
        )

    def test_equality_is_type_safe(self):
        rng = Range(synthetic=False, start=self.start, finish=self.finish)
        self.assertNotEqual(rng, 42)
        self.assertNotEqual(rng, "not a range")

    def test_hash_is_consistent_with_equality(self):
        ordered = Range(synthetic=False, start=self.start, finish=self.finish)
        swapped = Range(synthetic=False, start=self.finish, finish=self.start)
        self.assertEqual(hash(ordered), hash(swapped))
        self.assertEqual(len({ordered, swapped}), 1)


class TestMessageIntersectsCode(unittest.TestCase):
    def setUp(self):
        self.message = Message(
            start_pos=Pos(line=5, column=8),
            end_pos=Pos(line=5, column=20),
            severity="error",
            data="boom",
        )

    def test_swap_invariance_with_two_bounds(self):
        lower = Pos(line=2, column=0)
        upper = Pos(line=8, column=0)
        self.assertTrue(message_intersects_code(self.message, lower, upper))
        self.assertTrue(message_intersects_code(self.message, upper, lower))

    def test_missing_side_is_distinct_from_full_pair(self):
        lower = Pos(line=2, column=0)
        upper = Pos(line=8, column=0)
        self.assertTrue(message_intersects_code(self.message, lower, None))
        self.assertTrue(message_intersects_code(self.message, None, upper))
        self.assertTrue(message_intersects_code(self.message, None, None))

    def test_full_pair_outside_does_not_intersect(self):
        below = (Pos(line=1, column=0), Pos(line=3, column=0))
        above = (Pos(line=6, column=0), Pos(line=7, column=0))
        self.assertFalse(message_intersects_code(self.message, *below))
        self.assertFalse(message_intersects_code(self.message, *reversed(below)))
        self.assertFalse(message_intersects_code(self.message, *above))
        self.assertFalse(message_intersects_code(self.message, *reversed(above)))

    def test_one_sided_bounds(self):
        self.assertFalse(message_intersects_code(self.message, Pos(line=6, column=0), None))
        self.assertTrue(message_intersects_code(self.message, Pos(line=5, column=0), None))
        self.assertFalse(message_intersects_code(self.message, None, Pos(line=3, column=0)))
        self.assertTrue(message_intersects_code(self.message, None, Pos(line=5, column=20)))

    def test_column_precision_on_single_line(self):
        message = Message(
            start_pos=Pos(line=1, column=8),
            end_pos=Pos(line=1, column=20),
            severity="error",
            data="x",
        )
        self.assertFalse(message_intersects_code(message, Pos(line=1, column=21), Pos(line=1, column=25)))
        self.assertTrue(message_intersects_code(message, Pos(line=1, column=0), Pos(line=1, column=8)))

    def test_sorry_without_positions_always_intersects(self):
        sorry = Sorry(goal="⊢ True")
        self.assertTrue(message_intersects_code(sorry, Pos(line=1, column=0), Pos(line=2, column=0)))
        self.assertTrue(message_intersects_code(sorry, None, None))


if __name__ == "__main__":
    unittest.main()
