import unittest
from unittest import mock

import pyperf
from pyperf import tests
from pyperf._manager import WorkerBenchmarkError


class FakeManagerTest(unittest.TestCase):
    def create_runner(self, args, auto_warmup=False):
        pyperf.Runner._created.clear()
        runner = pyperf.Runner()
        runner._cpu_affinity = lambda: None
        runner.parse_args(list(args))
        if auto_warmup:
            # Request warmup calibration the same way the manager detects it:
            # loops are still unknown and the number of warmups is unset.
            runner.args.warmups = None
        return runner

    def make_suite(self, name, loops, warmup=None, calibration_loops=False,
                   values=()):
        if calibration_loops:
            warmups = ((loops, 0.5),)
            metadata = {'name': name, 'loops': loops,
                        'calibrate_loops': loops}
            run_values = ()
        elif warmup is not None:
            warmups = ((loops, 0.5),) * warmup
            metadata = {'name': name, 'loops': loops,
                        'calibrate_warmups': warmup}
            run_values = ()
        else:
            warmups = None
            metadata = {'name': name, 'loops': loops}
            run_values = values
        run = pyperf.Run(run_values, warmups=warmups, metadata=metadata,
                         collect_metadata=False)
        bench = pyperf.Benchmark((run,))
        return pyperf.BenchmarkSuite([bench])

    def make_spawn(self, fail_warmup_names=(), fail_value_names=()):
        # Emulate the manager state machine: first a loop calibration, then a
        # warmup calibration (or a value run when warmups are fixed), then
        # value runs. Workers whose benchmark name is listed fail on purpose.
        # The failure sets are mutable so a test can make a retry succeed.
        # Every worker command is recorded for assertions.
        commands = []
        fail_warmup_names = set(fail_warmup_names)
        fail_value_names = set(fail_value_names)

        def fake_spawn(manager, calibrate_loops, calibrate_warmups):
            manager.worker_cmd(calibrate_loops, calibrate_warmups, 0)
            commands.append(list(manager.last_cmd))
            args = manager.args
            name = manager.runner._active_name
            if calibrate_loops:
                # Emulate a calibration which increases the number of loops.
                args.loops = max(1, args.loops) * 8
                return self.make_suite(name, args.loops,
                                       calibration_loops=True)
            if calibrate_warmups:
                if name in fail_warmup_names:
                    raise WorkerBenchmarkError("boom",
                                               cmd=list(manager.last_cmd),
                                               exitcode=1)
                return self.make_suite(name, args.loops, warmup=1)
            if name in fail_value_names:
                raise WorkerBenchmarkError("boom",
                                           cmd=list(manager.last_cmd),
                                           exitcode=1)
            return self.make_suite(name, args.loops,
                                   values=(1.0,) * args.values)

        return fake_spawn, commands, fail_warmup_names, fail_value_names

    def run_bench(self, runner, name, func=None):
        func = func or (lambda loops: 1.0)
        with tests.capture_stdout():
            return runner.bench_time_func(name, func)

    def task_arg(self, cmd):
        return [arg for arg in cmd if arg.startswith('--worker-task=')][0]

    def test_abort_then_new_target_starts_fresh_and_keeps_results(self):
        runner = self.create_runner(['-p1', '-n2', '--quiet'], auto_warmup=True)
        fake_spawn, commands, _, _ = self.make_spawn(fail_warmup_names=('B',))

        with mock.patch('pyperf._manager.Manager.spawn_worker', fake_spawn):
            # B is the first target: it calibrates its loops, then its warmup
            # worker fails before warmup completion is confirmed.
            with self.assertRaises(WorkerBenchmarkError):
                self.run_bench(runner, 'B')
            failed_cmd = list(commands[-1])

            # B confirmed its loops with the calibration worker and failed in
            # the warmup worker.
            self.assertIn('--calibrate-loops', commands[-2])
            self.assertNotIn('--calibrate-loops', failed_cmd)
            self.assertIn('--loops', failed_cmd)
            self.assertIn('--calibrate-warmups', failed_cmd)

            # Give up on B: its auto-calibrated settings are discarded.
            runner.abort_benchmark()
            self.assertEqual(runner.args.loops, 0)
            self.assertIsNone(runner.args.warmups)

            # C starts exactly like a brand new target.
            bench_c = self.run_bench(runner, 'C')
            self.assertIsNotNone(bench_c)
            first_c_cmd = commands[-3]
            self.assertIn('--calibrate-loops', first_c_cmd)
            self.assertNotIn('--loops', first_c_cmd)
            self.assertNotIn('--recalibrate-loops', first_c_cmd)

        # A's measured result is still available on the runner.
        self.assertIn('C', runner.get_benchmarks())
        self.assertNotIn('B', runner.get_benchmarks())

    def test_earlier_result_kept_when_later_target_fails_and_is_aborted(self):
        runner = self.create_runner(['-p1', '-n2', '--loops=4',
                                     '--warmups=1', '--quiet'])
        fake_spawn, commands, _, fail_values = self.make_spawn(
            fail_value_names=('B',))

        with mock.patch('pyperf._manager.Manager.spawn_worker', fake_spawn):
            bench_a = self.run_bench(runner, 'A')
            self.assertIsNotNone(bench_a)
            # With fixed settings the failure happens in a value worker.
            with self.assertRaises(WorkerBenchmarkError):
                self.run_bench(runner, 'B')
            runner.abort_benchmark()

        self.assertIn('A', runner.get_benchmarks())
        self.assertNotIn('B', runner.get_benchmarks())

    def test_retry_resumes_failed_phase_and_reuses_loops(self):
        runner = self.create_runner(['-p1', '-n2', '--quiet'], auto_warmup=True)
        fake_spawn, commands, fail_warmups, _ = self.make_spawn(
            fail_warmup_names=('B',))

        with mock.patch('pyperf._manager.Manager.spawn_worker', fake_spawn):
            with self.assertRaises(WorkerBenchmarkError):
                self.run_bench(runner, 'B')

            calibrated_loops = runner.args.loops
            self.assertGreater(calibrated_loops, 0)

            # The retry gets a healthy worker and completes.
            fail_warmups.discard('B')
            with tests.capture_stdout() as stdout:
                bench_b = runner.retry_benchmark()

        self.assertIsNotNone(bench_b)
        text = stdout.getvalue()
        self.assertIn('Retry benchmark B', text)
        self.assertIn('reuse %s' % calibrated_loops, text)
        self.assertIn('calibration', text)
        self.assertIn('warmup', text)

        # The retry restarts the warmup worker with the confirmed loops and
        # does not calibrate the loops again.
        retry_cmd = commands[-2]
        self.assertNotIn('--calibrate-loops', retry_cmd)
        self.assertNotIn('--recalibrate-loops', retry_cmd)
        self.assertIn('--loops', retry_cmd)
        self.assertIn(str(calibrated_loops), retry_cmd)
        self.assertIn('--calibrate-warmups', retry_cmd)

        # B now succeeded and A was kept.
        self.assertIn('B', runner.get_benchmarks())

    def test_retry_uses_same_worker_task_identifier(self):
        runner = self.create_runner(['-p1', '-n2', '--quiet'], auto_warmup=True)
        fake_spawn, commands, fail_warmups, _ = self.make_spawn(
            fail_warmup_names=('B',))

        with mock.patch('pyperf._manager.Manager.spawn_worker', fake_spawn):
            with self.assertRaises(WorkerBenchmarkError):
                self.run_bench(runner, 'B')
            failed_task = self.task_arg(commands[-1])
            fail_warmups.discard('B')
            runner.retry_benchmark()
            retry_task = self.task_arg(commands[-2])
            self.assertEqual(failed_task, retry_task)

    def test_abort_frees_worker_task_identifier(self):
        runner = self.create_runner(['-p1', '-n2', '--quiet'], auto_warmup=True)
        fake_spawn, commands, _, _ = self.make_spawn(fail_warmup_names=('B',))

        with mock.patch('pyperf._manager.Manager.spawn_worker', fake_spawn):
            with self.assertRaises(WorkerBenchmarkError):
                self.run_bench(runner, 'B')
            failed_task = self.task_arg(commands[-1])
            runner.abort_benchmark()
            self.run_bench(runner, 'C')
            c_task = self.task_arg(commands[-1])
            self.assertNotEqual(failed_task, c_task)

    def test_explicit_settings_are_not_reset_by_abort(self):
        # loops and warmups given explicitly must stay fixed values and never
        # become values to measure automatically again.
        runner = self.create_runner(
            ['-p1', '-n2', '--loops=7', '--warmups=3', '--quiet'])
        fake_spawn, commands, _, fail_values = self.make_spawn(
            fail_value_names=('B',))

        with mock.patch('pyperf._manager.Manager.spawn_worker', fake_spawn):
            with self.assertRaises(WorkerBenchmarkError):
                self.run_bench(runner, 'B')
            runner.abort_benchmark()

            self.assertEqual(runner.args.loops, 7)
            self.assertEqual(runner.args.warmups, 3)

            self.run_bench(runner, 'C')
            first_c_cmd = commands[-1]
            self.assertIn('--loops', first_c_cmd)
            self.assertIn('7', first_c_cmd)
            self.assertNotIn('--calibrate-loops', first_c_cmd)
            self.assertNotIn('--calibrate-warmups', first_c_cmd)

    def test_cannot_retry_or_abort_without_failure(self):
        runner = self.create_runner(['-p1', '-n2', '--quiet'], auto_warmup=True)
        with self.assertRaises(RuntimeError):
            runner.retry_benchmark()
        with self.assertRaises(RuntimeError):
            runner.abort_benchmark()

    def test_cannot_start_new_benchmark_before_resolving_failure(self):
        runner = self.create_runner(['-p1', '-n2', '--quiet'], auto_warmup=True)
        fake_spawn, commands, _, _ = self.make_spawn(fail_warmup_names=('B',))
        with mock.patch('pyperf._manager.Manager.spawn_worker', fake_spawn):
            with self.assertRaises(WorkerBenchmarkError):
                self.run_bench(runner, 'B')
            with self.assertRaises(RuntimeError):
                self.run_bench(runner, 'C')


class InProcessRetryTest(unittest.TestCase):
    def create_runner(self, args):
        pyperf.Runner._created.clear()
        runner = pyperf.Runner()
        runner._cpu_affinity = lambda: None
        runner.parse_args(list(args))
        return runner

    def test_inprocess_failure_can_be_aborted_and_retried(self):
        runner = self.create_runner(['--in-process', '-p1', '-l1', '-w0',
                                     '-n1', '--quiet'])
        attempts = {'count': 0}

        def flaky(loops):
            attempts['count'] += 1
            if attempts['count'] == 1:
                raise RuntimeError("worker boom")
            return 1.0

        with tests.capture_stdout():
            with self.assertRaises(WorkerBenchmarkError):
                runner.bench_time_func('flaky', flaky)
            runner.abort_benchmark()
            self.assertNotIn('flaky', runner.get_benchmarks())

        attempts['count'] = 0
        runner2 = self.create_runner(['--in-process', '-p1', '-l1', '-w0',
                                      '-n1', '--quiet'])
        with tests.capture_stdout():
            with self.assertRaises(WorkerBenchmarkError):
                runner2.bench_time_func('flaky', flaky)
            bench = runner2.retry_benchmark()

        self.assertIn('flaky', runner2.get_benchmarks())
        self.assertEqual(bench.get_name(), 'flaky')


if __name__ == "__main__":
    unittest.main()

