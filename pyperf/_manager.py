import sys
import subprocess

from pyperf._bench import _load_suite_from_pipe
from pyperf._cli import format_run
from pyperf._formatter import format_number
from pyperf._utils import MS_WINDOWS, create_environ, create_pipe, popen_killer


EXIT_TIMEOUT = 60

# Limit to 5 calibration processes
# (10 if calibration is needed for loops and warmups)
MAX_CALIBRATION = 5


class WorkerBenchmarkError(RuntimeError):
    """A benchmark worker process failed.

    The runner keeps the calibration state of the failed benchmark so the
    caller can either retry it (reusing the calibration already confirmed) or
    abandon it and start the next benchmark from a clean state.

    It inherits from RuntimeError for backward compatibility.
    """

    def __init__(self, message, cmd=None, exitcode=None):
        super().__init__(message)
        self.cmd = cmd
        self.exitcode = exitcode


class Manager:
    """
    Manager process which spawns worker processes to:
    - calibrate warmups
    - calibrate loops
    - compute values

    It uses a state machine with next_run attribute and the choose_next_run()
    method.
    """
    def __init__(self, runner, python=None):
        self.runner = runner
        self.args = runner.args
        if python:
            self.python = python
        else:
            self.python = self.args.python
        self.bench = None
        self.need_nprocess = self.args.processes
        self.nprocess = 0
        self.next_run = 'loops'
        # Snapshot of the settings requested before any calibration or
        # defaulting. Abandoning a failed benchmark restores them so the next
        # benchmark starts from a clean state: automatically measured values
        # are reset, while values given explicitly by the user are untouched.
        self.original_loops = self.args.loops
        self.original_warmups = self.args.warmups
        self.calibrate_loops = int(not self.args.loops)
        self.calibrate_warmups = int(self.args.warmups is None)
        # Whether the number of warmups must be discovered automatically
        # (warmups was unset), as opposed to fixed by the caller.
        self.auto_warmups = self.args.warmups is None
        # Default the number of warmups after deciding whether warmups have to
        # be calibrated: warmups == None means "calibrate warmups", whereas
        # an integer (including the default of 1) is a fixed value.
        if self.args.warmups is None:
            self.args.warmups = 1

        # Number of times the number of loops has been (re)calibrated and
        # confirmed by a worker. Used to report the calibration round a
        # retry relies on.
        self.loops_round = 0

        # Last worker command line, kept for error reporting and debugging.
        self.last_cmd = None

    def worker_cmd(self, calibrate_loops, calibrate_warmups, wpipe):
        args = self.args

        cmd = [self.python]
        cmd.extend(self.runner._program_args)
        cmd.extend(('--worker', '--pipe', str(wpipe),
                    '--worker-task=%s' % self.runner._worker_task,
                    '--values', str(args.values),
                    '--min-time', str(args.min_time)))
        if calibrate_loops == 1:
            cmd.append('--calibrate-loops')
        else:
            cmd.extend(('--loops', str(args.loops)))
            if calibrate_loops > 1:
                cmd.append('--recalibrate-loops')
        if calibrate_warmups == 1:
            cmd.append('--calibrate-warmups')
        else:
            cmd.extend(('--warmups', str(args.warmups)))
            if calibrate_warmups > 1:
                cmd.append('--recalibrate-warmups')
        if args.verbose:
            cmd.append('-' + 'v' * args.verbose)
        if args.affinity:
            cmd.append('--affinity=%s' % args.affinity)
        if args.tracemalloc:
            cmd.append('--tracemalloc')
        if args.track_memory:
            cmd.append('--track-memory')

        if args.profile:
            cmd.extend(['--profile', args.profile])

        if args.timeout:
            cmd.extend(['--timeout', str(args.timeout)])

        if args.hook:
            for hook in args.hook:
                cmd.extend(['--hook', hook])

        if self.runner._add_cmdline_args:
            self.runner._add_cmdline_args(cmd, args)

        self.last_cmd = cmd
        return cmd

    def spawn_worker(self, calibrate_loops, calibrate_warmups):
        env = create_environ(self.args.inherit_environ,
                             self.args.locale,
                             self.args.copy_env)

        rpipe, wpipe = create_pipe()
        with rpipe:
            with wpipe:
                warg = wpipe.to_subprocess()
                cmd = self.worker_cmd(calibrate_loops,
                                      calibrate_warmups, warg)

                kw = {}
                if MS_WINDOWS:
                    # Set close_fds to False to call CreateProcess() with
                    # bInheritHandles=True. For pass_handles, see
                    # http://bugs.python.org/issue19764
                    kw['close_fds'] = False
                else:
                    kw['pass_fds'] = [wpipe.fd]

                proc = subprocess.Popen(cmd, env=env, **kw)

            with popen_killer(proc):
                try:
                    bench_json = rpipe.read_text(timeout=self.args.timeout)
                    exitcode = proc.wait(timeout=EXIT_TIMEOUT)
                except TimeoutError as exc:
                    print(exc)
                    sys.exit(124)

        if exitcode:
            raise WorkerBenchmarkError("%s failed with exit code %s"
                                       % (cmd[0], exitcode),
                                       cmd=cmd, exitcode=exitcode)

        return _load_suite_from_pipe(bench_json)

    def create_suite(self):
        # decide which kind of run must be computed
        if self.next_run == 'loops' and not self.calibrate_loops:
            self.next_run = 'warmups'
        if self.next_run == 'warmups' and not self.calibrate_warmups:
            self.next_run = 'values'

        # compute the run
        if self.next_run == 'loops':
            suite = self.spawn_worker(self.calibrate_loops, 0)
        elif self.next_run == 'warmups':
            suite = self.spawn_worker(0, self.calibrate_warmups)
        else:
            suite = self.spawn_worker(0, 0)
        if suite is None:
            raise RuntimeError("pyperf worker process didn't produce JSON result")
        return suite

    def create_worker_bench(self):
        suite = self.create_suite()

        # get the run
        benchmarks = suite._benchmarks
        if len(benchmarks) != 1:
            raise ValueError("worker produced %s benchmarks instead of 1"
                             % len(benchmarks))
        worker_bench = benchmarks[0]
        if len(worker_bench._runs) != 1:
            raise ValueError("worker produced %s runs, only 1 run expected"
                             % len(worker_bench._runs))
        run = worker_bench._runs[0]

        # save the run into bench
        if self.bench is not None:
            self.bench.add_runs(worker_bench)
        else:
            self.bench = worker_bench
        if not worker_bench._only_calibration():
            self.nprocess += 1

        return (worker_bench, run)

    def display_run(self, bench, run):
        if self.args.verbose:
            for line in format_run(bench, len(self.bench._runs), run):
                print(line)
            sys.stdout.flush()
        elif not self.args.quiet:
            print(".", end='')
            sys.stdout.flush()

    def calibration_done(self):
        if self.args.verbose:
            print("Calibration: %s, %s"
                  % (format_number(self.args.warmups, 'warmup'),
                     format_number(self.args.loops, 'loop')))
        self.calibrate_loops = 0
        self.calibrate_warmups = 0

    def handle_calibration(self, run):
        args = self.args

        if run._is_calibration_loops() or run._is_recalibration_loops():
            old_loops = args.loops
            args.loops = run._get_calibration_loops()
            self.calibrate_loops += 1
            self.loops_round += 1

            if args.loops == old_loops and not self.auto_warmups:
                self.calibration_done()
            elif args.loops != old_loops and self.calibrate_warmups > 1:
                # number of loops increased and warmup already
                # calibrated: need to restart the warmup calibration
                # (less warmup may be needed with more loops)
                self.calibrate_warmups = 1

            if self.calibrate_loops and not self.calibrate_warmups:
                self.calibration_done()

            if self.calibrate_loops > MAX_CALIBRATION:
                print("ERROR: calibration failed, the number of loops "
                      "is not stable after %s calibrations"
                      % (self.calibrate_loops - 1))
                sys.exit(1)

        elif run._is_calibration_warmups() or run._is_recalibration_warmups():
            old_warmups = args.warmups
            args.warmups = run._get_calibration_warmups()
            self.calibrate_warmups += 1

            if old_warmups is not None and args.warmups <= old_warmups:
                # loops calibrated with old_warmups > warmups, no
                # need to recalibrate
                self.calibration_done()
            elif args.warmups == old_warmups:
                # the number of warmup is stable: the calibration is done
                self.calibration_done()

            if self.calibrate_warmups and not self.calibrate_loops:
                self.calibration_done()

            if self.calibrate_warmups > MAX_CALIBRATION:
                print("ERROR: calibration failed, the number of warmups "
                      "is not stable after %s calibrations"
                      % (self.calibrate_warmups - 1))
                sys.exit(1)

    def choose_next_run(self):
        if self.next_run == 'loops':
            self.next_run = 'warmups'
        elif self.next_run == 'warmups':
            self.next_run = 'loops'
        # else: keep action 'values'

    def restore_settings(self):
        # Restore the settings the benchmark started with. Automatically
        # measured values go back to their "needs calibration" state so the
        # next benchmark is calibrated from scratch, while values provided
        # explicitly by the user are preserved as-is.
        self.args.loops = self.original_loops
        self.args.warmups = self.original_warmups

    def calibration_status(self):
        # Human readable description of the calibration already confirmed for
        # this benchmark, used to explain what a retry relies on.
        parts = []
        if self.loops_round:
            loops = format_number(self.args.loops, 'loop')
            if self.loops_round == 1:
                round_text = 'calibration'
            else:
                round_text = ('recalibration round %s'
                              % (self.loops_round - 1))
            parts.append("reuse %s (loops confirmed by %s)"
                         % (loops, round_text))
        else:
            parts.append("loops not confirmed yet: calibrating from scratch")

        if self.next_run == 'warmups':
            parts.append("restarting warmup calibration")
        elif self.next_run == 'loops':
            parts.append("restarting loop calibration")
        else:
            parts.append("restarting value runs")
        return "; ".join(parts)

    def create_bench(self):
        if self.args.warmups is None:
            self.args.warmups = 1

        while self.nprocess < self.need_nprocess:
            worker_bench, run = self.create_worker_bench()
            self.display_run(worker_bench, run)
            self.handle_calibration(run)
            self.choose_next_run()

        # Restore the settings the benchmark started with, so the next
        # benchmark function is calibrated again if needed.
        self.restore_settings()
        return self.bench
