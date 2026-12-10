import time
import unittest

from lean_interact.ranges import (
    PendingWindow,
    RangeCache,
    RangeRead,
    ReadResult,
    SampleBuffer,
    StaleRequestError,
    adjacent_reads,
    clamp_range,
    full_read,
    read,
    read_length,
    read_samples,
    spans_compose,
)


class TestClampedRanges(unittest.TestCase):
    def test_length_bound_for_arbitrary_bounds(self):
        values = list(range(10))
        for start in range(-3, 15):
            for end in range(-3, 15):
                result = read(values, start, end)
                self.assertEqual(result.actual_length, len(result.values))
                self.assertLessEqual(result.actual_length, result.requested_length)
                self.assertGreaterEqual(result.actual_start, 0)
                self.assertLessEqual(result.actual_end, len(values))
                self.assertLessEqual(result.actual_start, result.actual_end)

    def test_end_past_buffer_is_truncation(self):
        result = read([0, 1, 2, 3], 1, 99)
        self.assertEqual(list(result), [1, 2, 3])
        self.assertTrue(result.truncated)
        self.assertFalse(result.complete)
        self.assertEqual(result.dropped, 95)
        self.assertEqual(result.actual_range, (1, 4))

    def test_start_at_tail_is_empty(self):
        result = read([0, 1, 2], 3, 5)
        self.assertTrue(result.empty)
        self.assertEqual(list(result), [])
        self.assertFalse(result.complete)
        self.assertTrue(result.truncated)
        self.assertEqual(result.actual_range, (3, 3))
        exact = read([0, 1, 2], 3, 3)
        self.assertTrue(exact.empty)
        self.assertTrue(exact.complete)

    def test_reversed_request_produces_no_samples(self):
        result = read([0, 1, 2, 3], 3, 1)
        self.assertTrue(result.empty)
        self.assertTrue(result.reversed)
        self.assertEqual(list(result), [])
        self.assertEqual(result.actual_range, (3, 3))
        self.assertFalse(result.complete)

    def test_requested_length_interpretation(self):
        result = read_length(list(range(8)), 2, 20)
        self.assertEqual(result.requested_range, (2, 22))
        self.assertEqual(result.actual_range, (2, 8))
        self.assertEqual(result.dropped, 14)
        self.assertTrue(result.truncated)
        self.assertEqual(list(read_samples(list(range(8)), 2, 3)), [2, 3, 4])

    def test_full_read_characterization(self):
        self.assertTrue(full_read(list(range(5)), 0, 5))
        self.assertTrue(full_read(list(range(5)), 2, 2))
        self.assertFalse(full_read(list(range(5)), 0, 6))
        self.assertFalse(full_read(list(range(5)), 4, 3))
        self.assertFalse(full_read(list(range(5)), -1, 2))

    def test_read_result_behaves_like_the_returned_sequence(self):
        result = read("abcdef", 1, 4)
        self.assertEqual(result, "bcd")
        self.assertEqual(result[1], "c")
        self.assertIn("c", result)
        self.assertEqual(len(result), 3)

    def test_sample_buffer_slice_and_read_alias(self):
        buffer = SampleBuffer([1, 1, 2, 3, 3])
        by_slice = buffer[1:4]
        by_read = buffer.read(1, 4)
        self.assertEqual(by_slice.values, by_read.values)
        self.assertEqual(by_slice.bounds, by_read.bounds)

    def test_adjacent_chunks_compose_even_with_duplicate_values(self):
        values = [7, 7, 7, 8, 8, 8]
        left, right, complete = adjacent_reads(values, 1, 3, 6)
        self.assertEqual(list(left) + list(right), list(complete))
        self.assertTrue(spans_compose(left.actual_range, right.actual_range, complete.actual_range))

    def test_clamp_range_metadata(self):
        bounds = clamp_range(7, 5, 10)
        self.assertEqual((bounds.actual_start, bounds.actual_end), (5, 7))
        self.assertEqual(bounds.requested_length, 5)
        self.assertEqual(bounds.actual_length, 2)
        self.assertEqual(bounds.dropped, 3)
        self.assertTrue(bounds.truncated)
        self.assertFalse(bounds.complete)
        self.assertEqual(tuple(bounds), (5, 7))


class TestRangeCache(unittest.TestCase):
    def test_requested_actual_and_pending_ranges(self):
        cache = RangeCache([0, 1, 2, 3, 4], owner="buffer-a")
        candidate = cache.request(2, 9)
        self.assertIsInstance(candidate, PendingWindow)
        self.assertFalse(candidate.closed)
        self.assertTrue(candidate.open)
        self.assertEqual(candidate.requested_range, (2, 9))
        self.assertIsNone(candidate.actual_range)

        cache.close(candidate)
        self.assertTrue(candidate.closed)
        self.assertEqual(candidate.actual_range, (2, 5))
        self.assertEqual(list(candidate.result), [2, 3, 4])
        self.assertFalse(candidate.result.complete)

    def test_cache_distinguishes_closed_and_pending(self):
        cache = RangeCache([1, 2, 3], owner="owner-1")
        completed = cache.read(0, 3)
        pending = cache.request(1, 3)
        self.assertEqual(len(cache.completed), 1)
        self.assertEqual(len(cache.pending), 1)
        self.assertEqual(completed.actual_range, (0, 3))
        self.assertIsNone(pending.actual_range)

    def test_buffers_keep_their_own_results(self):
        cache = RangeCache([0, 1, 2], owner="old")
        old = cache.read(0, 3)
        old_pending = cache.request(1, 3)
        cache.replace([9, 9, 9, 9], owner="new")

        self.assertEqual(old.owner, "old")
        self.assertEqual(old.generation, 0)
        self.assertEqual(list(old), [0, 1, 2])
        self.assertTrue(old_pending.stale)
        self.assertFalse(old_pending.applicable)
        self.assertIn(old_pending, cache.stale_pending)

        new = cache.read(0, 4)
        self.assertEqual(new.owner, "new")
        self.assertEqual(new.generation, 1)
        self.assertEqual(list(new), [9, 9, 9, 9])

    def test_closing_stale_request_raises(self):
        cache = RangeCache([0, 1], owner="old")
        candidate = cache.request(0, 2)
        cache.replace([3, 4], owner="new")
        with self.assertRaises(StaleRequestError):
            cache.close(candidate)

    def test_two_hundred_short_segments_stay_small_and_fast(self):
        cache = RangeCache(["segment" for _ in range(400)], owner="bulk")
        started = time.perf_counter()
        for index in range(200):
            cache.read(index, index + 2)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 12.0)
        self.assertLess(cache.memory_usage, 16 * 1024 * 1024)
        self.assertEqual(len(cache), 200)

    def test_owned_results_are_independently_referenceable(self):
        cache = RangeCache([1, 2], owner="a")
        first = cache.read(0, 2)
        cache.replace([3, 4], owner="b")
        second = cache.read(0, 2)
        self.assertEqual(cache.owned_by("a"), [first])
        self.assertEqual(cache.owned_by("b"), [second])
        self.assertEqual(list(first), [1, 2])
        self.assertEqual(list(second), [3, 4])

    def test_range_read_alias(self):
        self.assertIs(ReadResult, RangeRead)


if __name__ == "__main__":
    unittest.main()
