"""Streaming statistics for fixed-length sample segments.

The module accepts one sample per clock while ``sample_valid`` is asserted.
It keeps only scalar accumulation/min/max state, so increasing
``max_samples`` widens counters and sums but does not add per-sample storage.

Protocol:

* Pulse ``segment_start`` to clear and explicitly begin a segment.  It is also
  valid to omit it: after reset or a previous segment end, every accepted
  ``sample_valid`` beat accumulates into the next segment.
* Present the final sample with ``sample_valid`` and pulse ``segment_end`` in
  the same cycle when the last sample and segment boundary coincide.
* On the ending clock edge the complete batch, including a same-cycle sample,
  is copied to the report registers and ``report_valid`` is asserted.
* Pulse ``report_read`` to acknowledge and clear ``report_valid``.  Report
  registers remain frozen until the next segment end.

Sample values are unsigned 12-bit bit patterns by default.  A two's-complement
encoding can be decoded by the testbench/software reference using the same
width.
"""

from gateforge.dsl import _else, _if, always, const, wire, reg

STATUS_EMPTY = 1 << 0
STATUS_SINGLE = 1 << 1
STATUS_FULL_SCALE = 1 << 2
STATUS_OVERFLOW = 1 << 3


def SampleStatisticsModule(data_width: int = 12, max_samples: int = 256):
    if data_width < 1:
        raise ValueError("data_width must be positive")
    if max_samples < 1:
        raise ValueError("max_samples must be positive")

    count_width = max(1, max_samples.bit_length())
    sum_width = data_width + (max_samples - 1).bit_length()
    status_width = 4
    full_scale_value = (1 << data_width) - 1

    clk = wire("clk").input.port
    rst = wire("rst").input.port
    sample = wire("sample", data_width).input.port
    sample_valid = wire("sample_valid").input.port
    segment_start = wire("segment_start").input.port
    segment_end = wire("segment_end").input.port
    report_read = wire("report_read").input.port

    report_valid = reg("report_valid").output.port
    report_count = reg("report_count", count_width).output.port
    report_sum = reg("report_sum", sum_width).output.port
    report_min = reg("report_min", data_width).output.port
    report_max = reg("report_max", data_width).output.port
    report_range = reg("report_range", data_width).output.port
    report_status = reg("report_status", status_width).output.port
    segment_active = reg("segment_active").output.port

    live_count = reg("live_count", count_width)
    live_sum = reg("live_sum", sum_width)
    live_min = reg("live_min", data_width)
    live_max = reg("live_max", data_width)
    live_full_scale = reg("live_full_scale")
    live_overflow = reg("live_overflow")

    zero_count = const(0, count_width)
    one_count = const(1, count_width)
    max_count = const(max_samples, count_width)
    zero_data = const(0, data_width)
    full_data = const(full_scale_value, data_width)
    one_bit = const(1, 1)

    sample_wide = sample
    if sum_width != data_width:
        sample_wide = const(0, sum_width - data_width) % sample

    base_count = segment_start.cond(zero_count, live_count)
    base_sum = segment_start.cond(const(0, sum_width), live_sum)
    base_min = segment_start.cond(full_data, live_min)
    base_max = segment_start.cond(zero_data, live_max)

    count_at_capacity = base_count == max_count
    accept_sample = sample_valid & ~count_at_capacity
    overflow_hit = sample_valid & (base_count == max_count)

    next_count = wire("next_count", count_width)
    next_count <<= accept_sample.cond(base_count + one_count, base_count)

    next_sum = wire("next_sum", sum_width)
    next_sum <<= accept_sample.cond(base_sum + sample_wide, base_sum)

    sample_below_min = sample < base_min
    sample_above_max = sample > base_max
    next_min = wire("next_min", data_width)
    next_min <<= accept_sample.cond(sample_below_min.cond(sample, base_min), base_min)
    next_max = wire("next_max", data_width)
    next_max <<= accept_sample.cond(sample_above_max.cond(sample, base_max), base_max)

    next_full_scale = wire("next_full_scale")
    next_full_scale <<= live_full_scale | (accept_sample & (sample == full_data))

    next_overflow = wire("next_overflow")
    next_overflow <<= segment_start.cond(
        const(0, 1), live_overflow | overflow_hit)

    next_active = wire("next_active")
    next_active <<= segment_end.cond(
        const(0, 1),
        (segment_start | accept_sample).cond(one_bit, segment_active))

    is_empty = next_count == zero_count
    is_single = next_count == one_count
    status_empty_value = is_empty.cond(
        const(STATUS_EMPTY, status_width), const(0, status_width))
    status_single_value = is_single.cond(
        const(STATUS_SINGLE, status_width), const(0, status_width))
    status_full_scale_value = next_full_scale.cond(
        const(STATUS_FULL_SCALE, status_width), const(0, status_width))
    status_overflow_value = next_overflow.cond(
        const(STATUS_OVERFLOW, status_width), const(0, status_width))
    next_status = wire("next_status", status_width)
    next_status <<= (
        status_empty_value | status_single_value
        | status_full_scale_value | status_overflow_value)

    snap_min = wire("snap_min", data_width)
    snap_min <<= is_empty.cond(zero_data, next_min)
    snap_max = wire("snap_max", data_width)
    snap_max <<= is_empty.cond(zero_data, next_max)
    snap_range = wire("snap_range", data_width)
    snap_range <<= is_empty.cond(zero_data, next_max - next_min)

    with always(clk.posedge):
        with _if(rst):
            report_valid <<= 0
            report_count <<= 0
            report_sum <<= 0
            report_min <<= 0
            report_max <<= 0
            report_range <<= 0
            report_status <<= 0
            segment_active <<= 0

            live_count <<= 0
            live_sum <<= 0
            live_min <<= full_data
            live_max <<= 0
            live_full_scale <<= 0
            live_overflow <<= 0
        with _else():
            with _if(segment_end):
                report_valid <<= 1
                report_count <<= next_count
                report_sum <<= next_sum
                report_min <<= snap_min
                report_max <<= snap_max
                report_range <<= snap_range
                report_status <<= next_status

                segment_active <<= 0
                live_count <<= 0
                live_sum <<= 0
                live_min <<= full_data
                live_max <<= 0
                live_full_scale <<= 0
                live_overflow <<= 0
            with _else():
                segment_active <<= next_active
                live_count <<= next_count
                live_sum <<= next_sum
                live_min <<= next_min
                live_max <<= next_max
                live_full_scale <<= next_full_scale
                live_overflow <<= next_overflow

                with _if(report_read):
                    report_valid <<= 0


def SampleStatisticsModule256():
    return SampleStatisticsModule(data_width=12, max_samples=256)


def SampleStatisticsModule512():
    return SampleStatisticsModule(data_width=12, max_samples=512)


if __name__ == "__main__":
    from gateforge.compiler import CompileModuleToString

    print(CompileModuleToString(SampleStatisticsModule256))
