import unittest

import pyperf
from pyperf._time_window import (TimeWindowError, TimeWindowSample,
                                 filter_benchmark_by_time,
                                 iter_window_samples, parse_time_window)


NORMALIZED = 0.01


def make_benchmark():
    # Run 1: a warmup using loops=2 (different from the measured loops=4).
    run1 = pyperf.Run(
        values=(NORMALIZED, NORMALIZED),
        warmups=((2, NORMALIZED),),
        metadata={'name': 'bench', 'loops': 4, 'unit': 'second'},
        collect_metadata=False)

    # Calibration-only run: it advances the elapsed time but has no measured
    # value and must never contribute to the stable-phase statistics.
    calibration = pyperf.Run(
        values=(),
        warmups=((8, 0.012),),
        metadata={'name': 'bench', 'loops': 8, 'unit': 'second',
                  'calibrate_loops': 8},
        collect_metadata=False)

    # Run 2: same normalized measured values but a different total loop count.
    run2 = pyperf.Run(
        values=(NORMALIZED, NORMALIZED),
        warmups=((16, NORMALIZED),),
        metadata={'name': 'bench', 'loops': 16, 'unit': 'second'},
        collect_metadata=False)

    return pyperf.Benchmark([run1, calibration, run2])


class TimeWindowTests(unittest.TestCase):
    def setUp(self):
        self.bench = make_benchmark()

    def test_timeline(self):
        # run1 warmup: 0.01*2          -> [0.000, 0.020)
        # run1 value 1: 0.01*4 = 0.04  -> [0.020, 0.060)
        # run1 value 2:                -> [0.060, 0.100)
        # calibration: 0.012*8 = 0.096 -> [0.100, 0.196)
        # run2 warmup: 0.01*16 = 0.16  -> [0.196, 0.356)
        # run2 value 1:                -> [0.356, 0.516)
        # run2 value 2:                -> [0.516, 0.676)
        samples = list(iter_window_samples(self.bench))
        self.assertEqual(
            [(s.run_index, s.value_index, s.start, s.duration)
             for s in samples],
            [(0, 0, 0.020, 0.04),
             (0, 1, 0.060, 0.04),
             (2, 0, 0.356, 0.16),
             (2, 1, 0.516, 0.16)])

    def test_window_intersects_single_observation(self):
        # The window only crosses the first measured value of the second run.
        samples = list(iter_window_samples(self.bench, 0.20, 0.40))
        self.assertEqual(samples, [
            TimeWindowSample(run_index=2, value_index=0,
                             start=0.356, duration=0.16,
                             value=NORMALIZED)])

        filtered, selected = filter_benchmark_by_time(
            self.bench, 0.20, 0.40)
        self.assertEqual(selected, tuple(samples))
        self.assertEqual(filtered.get_nrun(), 1)
        self.assertEqual(filtered.get_values(), (NORMALIZED,))

        run = filtered.get_runs()[0]
        # The original run position and loops are preserved, the value keeps
        # its normalized unit and the warmup is dropped.
        self.assertEqual(run.get_loops(), 16)
        self.assertEqual(run.warmups, ())
        self.assertEqual(run.values, (NORMALIZED,))

    def test_real_duration_and_normalized_value(self):
        samples = list(iter_window_samples(self.bench, 0.20, 0.40))
        sample = samples[0]
        # Real measurement time uses the loops of the second run (16).
        self.assertEqual(sample.duration, NORMALIZED * 16)
        # The stored value stays normalized per loop iteration.
        self.assertEqual(sample.value, NORMALIZED)

    def test_inner_loops_count_in_real_duration(self):
        normalized = 0.001
        # outer loops=4 and inner loops=3: total loops per value is 12.
        run = pyperf.Run(
            (normalized, normalized),
            warmups=((2, normalized),),
            metadata={'name': 'bench', 'loops': 4, 'inner_loops': 3,
                      'unit': 'second'},
            collect_metadata=False)
        bench = pyperf.Benchmark([run])

        # warmup: 0.001 * 2 * 3 = 0.006
        # value 1: 0.001 * 4 * 3 = 0.012 -> [0.006, 0.018)
        # value 2: 0.012                     -> [0.018, 0.030)
        samples = list(iter_window_samples(bench))
        self.assertEqual([s.value_index for s in samples], [0, 1])
        self.assertEqual([s.duration for s in samples], [0.012, 0.012])
        self.assertAlmostEqual(samples[0].start, 0.006)
        self.assertAlmostEqual(samples[1].start, 0.018)

    def test_half_open_boundaries(self):
        # An observation starting exactly at the end is excluded.
        samples = list(iter_window_samples(self.bench, 0.0, 0.356))
        self.assertEqual([(s.run_index, s.value_index) for s in samples],
                         [(0, 0), (0, 1)])

        # An observation starting exactly at the start is included, while the
        # one starting at end is excluded: a consistent half-open window.
        samples = list(iter_window_samples(self.bench, 0.356, 0.516))
        self.assertEqual([(s.run_index, s.value_index) for s in samples],
                         [(2, 0)])

    def test_open_ended_window(self):
        samples = list(iter_window_samples(self.bench, 0.0))
        self.assertEqual(len(samples), 4)
        # No warmup or calibration observation is ever selected.
        self.assertTrue(all(s.value == NORMALIZED for s in samples))

    def test_calibration_gap_generates_no_sample(self):
        # A window lying only inside the calibration run selects nothing
        # instead of synthesizing zero-valued observations.
        with self.assertRaises(TimeWindowError):
            filter_benchmark_by_time(self.bench, 0.11, 0.19)
        self.assertEqual(
            list(iter_window_samples(self.bench, 0.11, 0.19)), [])

    def test_invalid_window(self):
        with self.assertRaises(TimeWindowError):
            list(iter_window_samples(self.bench, -1.0))
        with self.assertRaises(TimeWindowError):
            list(iter_window_samples(self.bench, 0.5, 0.2))

    def test_parse_time_window(self):
        self.assertEqual(parse_time_window("0.2:0.4"), (0.2, 0.4))
        self.assertEqual(parse_time_window("0.2"), (0.2, None))
        self.assertIsNone(parse_time_window(None))
        with self.assertRaises(TimeWindowError):
            parse_time_window("abc")
        with self.assertRaises(TimeWindowError):
            parse_time_window("0.5:0.2")

    def test_rejects_non_second_unit(self):
        run = pyperf.Run((1024.0,),
                         metadata={'name': 'memory', 'unit': 'byte'},
                         collect_metadata=False)
        bench = pyperf.Benchmark([run])
        with self.assertRaises(TimeWindowError):
            list(iter_window_samples(bench, 0.0, 1.0))

    def test_benchmark_method(self):
        filtered, samples = self.bench.filter_by_time(0.20, 0.40)
        self.assertEqual(filtered.get_values(), (NORMALIZED,))
        self.assertEqual(samples[0].run_index, 2)
        self.assertEqual(samples[0].value_index, 0)


if __name__ == "__main__":
    unittest.main()
