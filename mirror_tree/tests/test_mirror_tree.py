"""Tests for the mirror-tree replay and correspondence checks."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mirror_tree import (  # noqa: E402
    Candidate,
    Leaf,
    LEFT,
    Node,
    RIGHT,
    check_correspondence,
    diagnose,
    lookup,
    mirror,
    replay,
    replay_collected,
    reverse_route,
)


def asymmetric_two_level_tree():
    """Interleaved directions: a node whose left child is itself a node."""
    return Node(
        Node(Leaf(1), Leaf(2)),
        Leaf(3),
    )


def deep_tree(depth, sentinel=99):
    """A left-only spine of the given depth, with the sample at the leaf."""
    tree = Leaf(sentinel)
    for level in range(depth):
        tree = Node(tree, Leaf(level))
    return tree


class MirrorSemanticsTests(unittest.TestCase):
    def test_single_leaf_reads_normally(self):
        tree = Leaf(5)
        self.assertEqual(lookup(tree, []), 5)
        self.assertEqual(lookup(tree, [LEFT]), None)

    def test_zero_sample_is_distinct_from_missing(self):
        tree = Node(Leaf(0), Leaf(7))
        self.assertEqual(lookup(tree, [LEFT]), 0)
        self.assertIsNotNone(lookup(tree, [LEFT]))
        self.assertIsNone(lookup(tree, [LEFT, LEFT]))

    def test_reverse_route_and_mirror_involutions(self):
        route = [LEFT, RIGHT, LEFT]
        self.assertEqual(reverse_route(reverse_route(route)), route)
        tree = asymmetric_two_level_tree()
        self.assertEqual(mirror(mirror(tree)), tree)

    def test_mirror_correspondence_on_two_level_tree(self):
        tree = asymmetric_two_level_tree()
        cases = [
            ([LEFT, LEFT], 1),
            ([LEFT, RIGHT], 2),
            ([RIGHT], 3),
            ([LEFT], None),       # stops at an internal node
            ([RIGHT, LEFT], None),  # continues past a leaf
            ([], None),
        ]
        for route, expected in cases:
            with self.subTest(route=route):
                self.assertEqual(lookup(tree, route), expected)
                self.assertEqual(
                    lookup(mirror(tree), reverse_route(route)), expected
                )

    def test_generic_correspondence_holds_for_deep_route(self):
        depth = 25
        tree = deep_tree(depth)
        route = [LEFT] * depth
        self.assertEqual(lookup(tree, route), 99)
        self.assertEqual(
            lookup(mirror(tree), reverse_route(route)), 99
        )

    def test_route_one_past_deep_leaf_is_missing(self):
        depth = 25
        tree = deep_tree(depth)
        self.assertIsNone(lookup(tree, [LEFT] * depth + [RIGHT]))


class ReplayTests(unittest.TestCase):
    def test_replay_grows_with_visited_route_only(self):
        tree = deep_tree(10)
        route = [LEFT] * 7
        steps = list(replay(tree, route, target="original"))
        self.assertEqual(len(steps), 7)
        self.assertEqual([step.depth for step in steps], list(range(7)))
        self.assertTrue(all(step.target == "original" for step in steps))
        self.assertEqual(steps[0].note, "left subtree")

    def test_replay_stops_at_first_leaf_divergence(self):
        tree = Node(Leaf(0), Leaf(7))
        steps = list(replay(tree, [LEFT, LEFT, RIGHT], target="mirror"))
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[0].branch, LEFT)
        self.assertIn("leaf", steps[1].note)
        self.assertEqual(steps[1].target, "mirror")

    def test_replay_renders_branch_and_target(self):
        tree = asymmetric_two_level_tree()
        rendered = replay_collected(tree, [LEFT, RIGHT]).render()
        self.assertIn("target=original", rendered)
        self.assertIn("take R", rendered)
        self.assertIn("Some(2)", rendered)


class CandidateTests(unittest.TestCase):
    def test_confirmed_legal_targets_pass(self):
        tree = asymmetric_two_level_tree()
        candidates = [
            Candidate("a", tree, (LEFT, LEFT), 1),
            Candidate("b", tree, (LEFT, RIGHT), 2),
            Candidate("c", tree, (RIGHT,), 3),
        ]
        self.assertEqual(check_correspondence(candidates), [])

    def test_unclosed_candidate_is_not_bundled_as_pass(self):
        tree = asymmetric_two_level_tree()
        candidates = [
            Candidate("good", tree, (RIGHT,), 3),
            Candidate("bad", tree, (LEFT,), 3),  # actually None
        ]
        failures = check_correspondence(candidates)
        self.assertEqual(len(failures), 1)
        self.assertIn("bad", failures[0])

    def test_missing_vs_zero_caught_explicitly(self):
        tree = Node(Leaf(0), Leaf(7))
        # A naive "missing means 0" comparison would accept this wrongly.
        candidates = [Candidate("past", tree, (LEFT, LEFT), 0)]
        failures = check_correspondence(candidates)
        self.assertEqual(len(failures), 1)
        self.assertIn("None", failures[0])


class DiagnosisTests(unittest.TestCase):
    def test_diagnose_reports_first_divergence_position(self):
        tree = asymmetric_two_level_tree()
        self.assertEqual(diagnose(tree, [LEFT, LEFT]).kind, "found")
        stopped = diagnose(tree, [LEFT])
        self.assertEqual(stopped.kind, "fell_off_node")
        self.assertEqual(stopped.depth, 1)
        past = diagnose(tree, [RIGHT, LEFT])
        self.assertEqual(past.kind, "past_leaf")
        self.assertEqual(past.depth, 1)
        self.assertEqual(past.value, 3)

    def test_diagnose_agrees_with_lookup(self):
        tree = Node(Leaf(0), Leaf(7))
        report = diagnose(tree, [LEFT])
        self.assertEqual(report.kind, "found")
        self.assertEqual(report.value, lookup(tree, [LEFT]))
        self.assertIsNone(lookup(tree, [LEFT, RIGHT]))
        self.assertEqual(diagnose(tree, [LEFT, RIGHT]).kind, "past_leaf")


if __name__ == "__main__":
    unittest.main(verbosity=2)
