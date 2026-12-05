from collections import namedtuple


# An observation selected by a time window.
#
# - run_index: zero-based index of the original Run in the Benchmark
# - value_index: zero-based index of the value inside the original Run
# - start: elapsed time (in the run unit) at which the observation starts
# - duration: real elapsed time of the observation (raw, not normalized)
# - value: normalized value kept in its original sample unit
TimeWindowSample = namedtuple('TimeWindowSample',
                              ('run_index', 'value_index',
                               'start', 'duration', 'value'))


class TimeWindowError(ValueError):
    pass


def _observation_duration(run, total_loops, value):
    # A stored value is normalized per loop iteration: multiply it back by
    # the number of loops which were actually used to get the real elapsed
    # time of the observation.
    return value * total_loops


def _validate_window(start, end):
    if start < 0:
        raise TimeWindowError("window start must be >= 0.0, got %r" % start)
    if end is not None and end < start:
        raise TimeWindowError("window end (%r) must be greater than or "
                              "equal to start (%r)" % (end, start))


def iter_window_samples(benchmark, start=0.0, end=None):
    """Yield measured observations intersecting the [start, end) window.

    Time is measured as elapsed time relative to the beginning of the
    benchmark, expressed in the benchmark unit (seconds for timings). The
    window is half-open: an observation starting exactly at ``end`` is
    excluded, whereas an observation starting exactly at ``start`` is
    included.

    Calibration runs and warmup observations only advance the elapsed time:
    they are never yielded, so their normalized values cannot enter the
    stable-phase statistics. No observation is ever synthesized, so a
    calibration-only run spanning the window does not produce zero values.
    """
    _validate_window(start, end)
    if benchmark.get_unit() != 'second':
        raise TimeWindowError("time windows only apply to benchmarks "
                              "measured in seconds")

    elapsed = 0.0
    for run_index, run in enumerate(benchmark.get_runs()):
        inner_loops = run.get_inner_loops()

        # Warmups (including calibration runs) consume real time but are not
        # part of the measured values.
        for loops, value in run.warmups:
            elapsed += value * loops * inner_loops

        if run._is_calibration():
            continue

        total_loops = run.get_total_loops()
        for value_index, value in enumerate(run.values):
            duration = _observation_duration(run, total_loops, value)
            observation_start = elapsed
            elapsed = observation_start + duration

            if observation_start >= start and (
                    end is None or observation_start < end):
                yield TimeWindowSample(run_index, value_index,
                                       observation_start, duration, value)
            elif end is not None and observation_start >= end:
                return


def filter_benchmark_by_time(benchmark, start=0.0, end=None):
    """Return ``(benchmark, samples)`` restricted to the [start, end) window.

    The returned benchmark reuses the original :class:`Run` objects (and their
    metadata) trimmed to the measured values intersecting the window, rather
    than creating new observations. ``samples`` is the tuple of
    :class:`TimeWindowSample` used to build it and keeps the original run
    positions so that every retained value remains traceable.

    Calibration runs and warmup values are excluded from the result but still
    advance the elapsed time. Raise :class:`TimeWindowError` if the window
    intersects no measured value.
    """
    samples = tuple(iter_window_samples(benchmark, start, end))
    if not samples:
        raise TimeWindowError("the time window [%r, %r) intersects no "
                              "measured value" % (start, end))

    # Group the selected value indexes by run while preserving run order.
    selected = {}
    for sample in samples:
        selected.setdefault(sample.run_index, []).append(sample.value_index)

    runs = []
    for run_index, run in enumerate(benchmark.get_runs()):
        value_indexes = selected.get(run_index)
        if not value_indexes:
            continue
        values = tuple(run.values[index] for index in value_indexes)
        # Drop warmups: they belong to the crossed pre-stable region and must
        # not be used for the stable-phase statistics.
        runs.append(run._replace(values=values, warmups=False))

    filtered = type(benchmark)(runs)
    return filtered, samples


def parse_time_window(spec):
    """Parse a ``START[:END]`` window specification into a float pair.

    ``END`` is optional and means "up to the last observation". Times are
    seconds and may use a decimal point.
    """
    if spec is None:
        return None

    parts = spec.split(':', 1)
    try:
        start = float(parts[0])
        end = float(parts[1]) if len(parts) == 2 else None
    except ValueError:
        raise TimeWindowError("invalid time window %r: expected START[:END] "
                              "in seconds" % spec)

    _validate_window(start, end)
    return start, end


def format_window_report(benchmark, samples, start, end):
    """Build a human-readable, traceable report of a time-window selection."""
    lines = []
    unit = benchmark.get_unit()
    end_text = "end" if end is None else ("%g" % end)
    lines.append("Time window: [%g, %s) (%s)"
                 % (start, end_text, unit))
    lines.append("Selected %s measured value(s):" % len(samples))
    for sample in samples:
        # Runs and values are displayed one-based to match pyperf dump output.
        lines.append(
            "- Run %s value %s: start=%g %s, duration=%g %s, value=%s"
            % (sample.run_index + 1,
               sample.value_index + 1,
               sample.start,
               unit,
               sample.duration,
               unit,
               benchmark.format_value(sample.value)))
    return lines
