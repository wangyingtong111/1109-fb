import unittest

from lean_interact.interface import (
    CodeRangeValidation,
    CommandNode,
    CommandResponse,
    InfoTree,
    Message,
    Pos,
    Range,
    Sorry,
    Syntax,
)


def make_infotree(pp: str, finish: Pos) -> InfoTree:
    return InfoTree(
        node=CommandNode(
            stx=Syntax(
                pp=pp,
                range=Range(synthetic=False, start=Pos(line=1, column=0), finish=finish),
                kind="Lean.Parser.Command.declaration",
            ),
            elaborator="Lean.Elab.Command.elabDeclaration",
        ),
        kind="CommandInfo",
    )


class TestInfoTreeRanges(unittest.TestCase):
    def test_pp_up_to_clamps_and_can_be_empty(self):
        tree = make_infotree("abc\ndef\nghijk", Pos(line=3, column=5))
        self.assertEqual(tree.pp_up_to(Pos(line=1, column=2)), "ab")
        self.assertEqual(tree.pp_up_to(Pos(line=1, column=0)), "")
        self.assertEqual(tree.pp_up_to(Pos(line=9, column=99)), "abc\ndef\nghijk")
        self.assertEqual(tree.pp_up_to(Pos(line=3, column=5)), "abc\ndef\nghijk")

    def test_pp_between_arbitrary_positions(self):
        tree = make_infotree("abc\ndef\nghijk", Pos(line=3, column=5))
        self.assertEqual(tree.pp_between(Pos(line=1, column=2), Pos(line=1, column=3)), "c")
        self.assertEqual(tree.pp_between(Pos(line=3, column=5), Pos(line=3, column=5)), "")
        self.assertEqual(tree.pp_between(Pos(line=3, column=5), Pos(line=1, column=1)), "")
        self.assertEqual(tree.pp_between(Pos(line=1, column=0), Pos(line=9, column=99)), "abc\ndef\nghijk")

    def test_adjacent_pp_ranges_compose_with_duplicate_lines(self):
        tree = make_infotree("same\nsame\nsame", Pos(line=3, column=4))
        full = tree.pp_between(Pos(line=1, column=0), Pos(line=3, column=4))
        left = tree.pp_between(Pos(line=1, column=0), Pos(line=2, column=2))
        right = tree.pp_between(Pos(line=2, column=2), Pos(line=3, column=4))
        self.assertEqual(left + right, full)
        self.assertEqual(full, "same\nsame\nsame")

    def test_pp_aliases(self):
        tree = make_infotree("abc", Pos(line=1, column=3))
        self.assertEqual(tree.pp_range(), tree.pp_between())
        self.assertEqual(tree.pp_slice(Pos(line=1, column=0), Pos(line=1, column=2)), "ab")
        self.assertEqual(tree.read_range(Pos(line=1, column=1), Pos(line=1, column=3)), "bc")


class TestRangeObjects(unittest.TestCase):
    def test_range_equality_hash_and_intersection_use_positions(self):
        first = Range(synthetic=False, start=Pos(line=1, column=0), finish=Pos(line=1, column=4))
        synthetic = Range(synthetic=True, start=Pos(line=1, column=0), finish=Pos(line=1, column=4))
        second = Range(synthetic=False, start=Pos(line=2, column=0), finish=Pos(line=2, column=2))
        self.assertEqual(first, synthetic)
        self.assertEqual(hash(first), hash(synthetic))
        self.assertFalse(first.intersects(second))
        self.assertTrue(first.contains(Pos(line=1, column=2)))
        self.assertFalse(first.intersection(second).empty)
        self.assertEqual(first.merge(second).to_tuple(), (1, 0, 2, 2))

    def test_message_intersection_is_column_aware(self):
        message = Message(
            start_pos=Pos(line=1, column=8),
            end_pos=Pos(line=1, column=20),
            severity="error",
            data="duplicate text",
        )

        response = CommandResponse(env=0, messages=[message])
        self.assertTrue(response.lean_code_is_valid(start_pos=Pos(line=1, column=0), end_pos=Pos(line=1, column=7)))
        self.assertTrue(response.lean_code_is_valid(start_pos=Pos(line=1, column=10), end_pos=Pos(line=1, column=10)))
        self.assertTrue(response.lean_code_is_valid(start_pos=Pos(line=1, column=20), end_pos=Pos(line=1, column=8)))
        self.assertFalse(response.lean_code_is_valid(start_pos=Pos(line=1, column=9), end_pos=Pos(line=1, column=10)))
        self.assertTrue(response.lean_code_is_valid(start_pos=Pos(line=1, column=21), end_pos=Pos(line=1, column=30)))

    def test_duplicate_messages_are_separated_by_position(self):
        first = Message(
            start_pos=Pos(line=1, column=0), end_pos=Pos(line=1, column=4), severity="error", data="same"
        )
        second = Message(
            start_pos=Pos(line=2, column=0), end_pos=Pos(line=2, column=4), severity="error", data="same"
        )
        response = CommandResponse(env=0, messages=[first, second])
        messages, _ = response.messages_in_range(Pos(line=1, column=0), Pos(line=1, column=4))
        self.assertEqual(messages, [first])
        self.assertFalse(response.lean_code_is_valid(start_pos=Pos(line=1, column=0), end_pos=Pos(line=1, column=4)))
        self.assertTrue(response.lean_code_is_valid(start_pos=Pos(line=2, column=5), end_pos=Pos(line=3, column=0)))

    def test_sorry_is_pending_and_can_be_scoped(self):
        sorry = Sorry(
            start_pos=Pos(line=1, column=5),
            end_pos=Pos(line=1, column=10),
            goal="⊢ True",
        )
        response = CommandResponse(env=0, sorries=[sorry])
        self.assertTrue(response.lean_code_is_valid(start_pos=Pos(line=1, column=0), end_pos=Pos(line=1, column=20)))
        self.assertFalse(
            response.lean_code_is_valid(
                start_pos=Pos(line=1, column=0), end_pos=Pos(line=1, column=20), allow_sorry=False
            )
        )
        self.assertTrue(
            response.lean_code_is_valid(
                start_pos=Pos(line=2, column=0), end_pos=Pos(line=2, column=1), allow_sorry=False
            )
        )

    def test_range_report_separates_requested_actual_and_pending(self):
        message = Message(
            start_pos=Pos(line=1, column=2),
            end_pos=Pos(line=1, column=6),
            severity="warning",
            data="duplicate text",
        )
        sorry = Sorry(
            start_pos=Pos(line=2, column=3),
            end_pos=Pos(line=2, column=8),
            goal="⊢ True",
        )
        response = CommandResponse(env=0, messages=[message], sorries=[sorry])
        report = response.range_report(Pos(line=1, column=0), Pos(line=3, column=0))
        self.assertIsInstance(report, CodeRangeValidation)
        self.assertEqual(report.requested_range, (Pos(line=1, column=0), Pos(line=3, column=0)))
        self.assertEqual(report.actual_range, (Pos(line=1, column=2), Pos(line=2, column=8)))
        self.assertTrue(report.pending)
        self.assertTrue(report.open)
        self.assertFalse(report.closed)
        self.assertTrue(report.valid)

        strict = response.range_report(Pos(line=1, column=0), Pos(line=3, column=0), allow_sorry=False)
        self.assertFalse(strict.valid)


if __name__ == "__main__":
    unittest.main()
