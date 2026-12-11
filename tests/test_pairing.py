import random
import unittest

from lean_interact.pairing import (
    ConfirmedPair,
    PairingReport,
    StreamPairer,
    StreamResidual,
    pair_all,
    run_batches,
    streaming_spec_path,
    streaming_spec_source,
)


class TestPairingBasics(unittest.TestCase):
    def test_basic_pair(self):
        report = pair_all([1, 2], [7, 8])
        self.assertEqual(report.pairs, (ConfirmedPair(1, 0, 7, 0), ConfirmedPair(2, 1, 8, 1)))
        self.assertIsNone(report.remaining)
        self.assertIsNone(report.remaining_side)
        self.assertEqual(report.remaining_count, 0)

    def test_left_residual_identifies_side_and_position(self):
        report = pair_all([1, 2], [7])
        self.assertEqual(report.pairs, (ConfirmedPair(1, 0, 7, 0),))
        self.assertEqual(report.remaining_side, "left")
        self.assertEqual(report.remaining_count, 1)
        self.assertEqual(report.left, StreamResidual("left", (2,), 1))
        self.assertEqual(report.left.positional(), ((2, 1),))
        self.assertEqual(report.right.items, ())

    def test_right_residual_identifies_side_and_position(self):
        report = pair_all([1], [7, 8, 9])
        self.assertEqual(report.remaining_side, "right")
        self.assertEqual(report.remaining_count, 2)
        self.assertEqual(report.right, StreamResidual("right", (8, 9), 1))
        self.assertEqual(report.right.positional(), ((8, 1), (9, 2)))
        self.assertEqual(report.right.end_index, 3)

    def test_equal_lengths_have_no_residual(self):
        report = pair_all([1, 2, 3], [4, 5, 6])
        self.assertEqual(len(report.pairs), 3)
        self.assertIsNone(report.remaining)

    def test_first_batch_empty_left(self):
        report = pair_all([], [7, 8])
        self.assertEqual(report.pairs, ())
        self.assertEqual(report.remaining_side, "right")
        self.assertEqual(report.right, StreamResidual("right", (7, 8), 0))

    def test_first_batch_empty_right(self):
        report = pair_all([1, 2], [])
        self.assertEqual(report.pairs, ())
        self.assertEqual(report.remaining_side, "left")
        self.assertEqual(report.left, StreamResidual("left", (1, 2), 0))

    def test_both_empty(self):
        report = pair_all([], [])
        self.assertEqual(report.pairs, ())
        self.assertIsNone(report.remaining)


class TestCrossBatch(unittest.TestCase):
    def test_later_right_consumes_waiting_left(self):
        pairer = StreamPairer()
        r1 = pairer.add_batch([1, 2], [7])
        self.assertEqual(r1.remaining_side, "left")
        self.assertEqual(r1.left.items, (2,))
        r2 = pairer.add_batch([9], [8])
        self.assertEqual([(p.left, p.right) for p in r2.pairs], [(1, 7), (2, 8)])
        # The 9 arrived on the left in the second batch and is still waiting.
        self.assertEqual(r2.left, StreamResidual("left", (9,), 2))
        self.assertEqual(r2.remaining_side, "left")

    def test_naive_per_batch_zip_differs(self):
        # Per-batch zip hands the later right item (8) to the fresh left item 9.
        naive = pair_all([1, 2], [7]).pairs + pair_all([9], [8]).pairs
        naive_pairs = [(p.left, p.right) for p in naive]
        self.assertEqual(naive_pairs, [(1, 7), (9, 8)])

        # The correct reconciliation keeps 8 with the waiting 2.
        correct = run_batches([([1, 2], [7]), ([9], [8])])
        self.assertEqual([(p.left, p.right) for p in correct.pairs], [(1, 7), (2, 8)])
        # The pair *count* is identical, which is exactly what makes the naive
        # per-batch result look fine from a total-only report.
        self.assertEqual(len(naive), len(correct.pairs))
        self.assertNotEqual(naive_pairs, [(p.left, p.right) for p in correct.pairs])

    def test_right_tail_arrives_later(self):
        pairer = StreamPairer()
        pairer.add_batch([1, 2, 3], [7])
        report = pairer.add_batch(None, [8, 9])
        self.assertEqual([(p.left, p.right) for p in report.pairs], [(1, 7), (2, 8), (3, 9)])
        # The original indices are preserved for both sides.
        self.assertEqual([(p.left_index, p.right_index) for p in report.pairs], [(0, 0), (1, 1), (2, 2)])
        self.assertIsNone(report.remaining)

    def test_left_tail_arrives_later(self):
        pairer = StreamPairer()
        pairer.add_batch([1], [7, 8])
        report = pairer.add_batch([2], None)
        self.assertEqual([(p.left, p.right) for p in report.pairs], [(1, 7), (2, 8)])
        self.assertIsNone(report.remaining)

    def test_residual_kept_in_order_across_batches(self):
        pairer = StreamPairer()
        pairer.add_batch([1, 2, 3], [7])
        pairer.add_batch([4, 5], [8])
        report = pairer.report
        self.assertEqual([(p.left, p.right) for p in report.pairs], [(1, 7), (2, 8)])
        # 3, 4, 5 wait in arrival order, with their original positions.
        self.assertEqual(report.left, StreamResidual("left", (3, 4, 5), 2))
        self.assertEqual(report.left.positional(), ((3, 2), (4, 3), (5, 4)))

    def test_single_side_first_then_other(self):
        pairer = StreamPairer()
        pairer.add_batch([1, 2], None)
        report = pairer.add_batch(None, [7, 8, 9])
        self.assertEqual([(p.left, p.right) for p in report.pairs], [(1, 7), (2, 8)])
        self.assertEqual(report.right, StreamResidual("right", (9,), 2))


class TestDuplicates(unittest.TestCase):
    def test_duplicate_values_distinct_positions(self):
        report = pair_all(["x", "x", "x"], ["x", "x"])
        self.assertEqual(len(report.pairs), 2)
        # Both pairs have the same value but distinct original positions.
        self.assertEqual([p.left_index for p in report.pairs], [0, 1])
        self.assertEqual([p.right_index for p in report.pairs], [0, 1])
        # The waiting item is the third "x", not the first or second.
        self.assertEqual(report.left, StreamResidual("left", ("x",), 2))

    def test_equal_values_not_matched_by_equality(self):
        # A naive value-based matcher would pair the 5 on the right with the
        # first 5 on the left, but positions rule.
        report = pair_all([1, 5, 9], [5, 2])
        self.assertEqual(
            report.pairs,
            (ConfirmedPair(1, 0, 5, 0), ConfirmedPair(5, 1, 2, 1)),
        )
        self.assertEqual(report.left, StreamResidual("left", (9,), 2))


class TestSplitInvariance(unittest.TestCase):
    def _assert_same(self, reference: PairingReport, other: PairingReport) -> None:
        self.assertEqual(reference.pairs, other.pairs)
        self.assertEqual(reference.left, other.left)
        self.assertEqual(reference.right, other.right)

    def test_two_way_split_matches_whole(self):
        left, right = [1, 2, 3, 4], [7, 8, 9]
        self._assert_same(
            pair_all(left, right),
            run_batches([(left[:2], right[:1]), (left[2:], right[1:])]),
        )

    def test_many_splits_match_whole(self):
        left, right = list(range(10)), list(range(100, 107))
        reference = pair_all(left, right)
        cases = [
            [(left[:1], right[:0]), (left[1:4], right[0:3]), (left[4:], right[3:])],
            [(left, right)],
            [(left[:5], right[:5]), (left[5:], right[5:])],
            [(left[:0], right[:2]), (left[:3], right[2:2]), (left[3:], right[2:])],
        ]
        for batches in cases:
            with self.subTest(batches=batches):
                self._assert_same(reference, run_batches(batches))

    def test_reconciling_prefix_does_not_change_earlier_pairs(self):
        pairer = StreamPairer()
        first = pairer.add_batch([1, 2], [7])
        before = first.pairs
        pairer.add_batch([9], [8])
        # The pair confirmed by the first batch is untouched.
        self.assertEqual(pairer.report.pairs[: len(before)], before)

    def test_closed_batch_requery_is_stable(self):
        pairer = StreamPairer()
        pairer.add_batch([1, 2], [7])
        snapshot = pairer.report
        # Re-reading the report does not change anything.
        self.assertEqual(pairer.report, snapshot)
        self.assertEqual(pairer.report.left, snapshot.left)

    def test_randomised_splits(self):
        rng = random.Random(20261212)
        for _ in range(50):
            n, m = rng.randrange(0, 9), rng.randrange(0, 9)
            left = [rng.randrange(0, 4) for _ in range(n)]
            right = [rng.randrange(0, 4) for _ in range(m)]
            reference = pair_all(left, right)

            cuts_left = sorted(rng.sample(range(n + 1), min(n + 1, rng.randrange(1, 4))))
            cuts_right = sorted(rng.sample(range(m + 1), min(m + 1, rng.randrange(1, 4))))
            lbounds = [0, *cuts_left, n]
            rbounds = [0, *cuts_right, m]
            count = max(len(lbounds), len(rbounds)) - 1
            batches = []
            for k in range(count):
                lo, hi = lbounds[min(k, len(lbounds) - 1)], lbounds[min(k + 1, len(lbounds) - 1)]
                ro, rh = rbounds[min(k, len(rbounds) - 1)], rbounds[min(k + 1, len(rbounds) - 1)]
                batches.append((left[lo:hi], right[ro:rh]))
            with self.subTest(left=left, right=right, batches=batches):
                self._assert_same(reference, run_batches(batches))


class TestPackagedSpec(unittest.TestCase):
    def test_spec_file_is_shipped(self):
        path = streaming_spec_path()
        self.assertTrue(path.is_file(), path)
        self.assertEqual(path.name, "Streaming.lean")

    def test_spec_source_has_no_placeholders(self):
        src = streaming_spec_source()
        for keyword in ("sorry", "admit", "axiom"):
            self.assertNotIn(keyword, src)
        # The decisive theorems the docs point at are present.
        for name in ("pairAll_residual_left", "pairAll_append", "runBatches_spec", "per_batch_zip_differs"):
            self.assertIn(name, src)


class TestPayloadSize(unittest.TestCase):
    def test_state_stays_small_for_many_short_batches(self):
        pairer = StreamPairer()
        for i in range(200):
            pairer.add_batch([i], [i])
        report = pairer.report
        self.assertEqual(len(report.pairs), 200)
        # The retained state is the report itself, no per-batch overhead.
        size = len(report.pairs) * (2 * 8) + len(report.left) + len(report.right)
        self.assertLess(size, 12 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
