"""Tests for the robust angle locator and bounded observation FIFO."""

from __future__ import annotations

import math
import random

import pytest
from amaranth.sim import Simulator

from amaranth_fp.operators.angle_locator import (
    ANGLE_STATUS_AXIS_X_NEG,
    ANGLE_STATUS_AXIS_X_POS,
    ANGLE_STATUS_AXIS_Y_NEG,
    ANGLE_STATUS_AXIS_Y_POS,
    ANGLE_STATUS_UNDEFINED,
    AngleLocator,
    ObservationRecorder,
    reference_full_circle_angle,
)
from amaranth_fp.operators.fix_atan2 import FixAtan2


def _run_sim(dut, process):
    sim = Simulator(dut)
    sim.add_clock(1e-6)
    sim.add_testbench(process)
    sim.run()


def _signed(value: int, width: int) -> int:
    sign_bit = 1 << (width - 1)
    return value - (1 << width) if value & sign_bit else value


def _unpack_record(raw: int, width: int, tag_width: int):
    position = 0
    tag = raw & ((1 << tag_width) - 1)
    position += tag_width
    angle = (raw >> position) & ((1 << width) - 1)
    position += width
    quadrant = (raw >> position) & 0x3
    position += 2
    status = (raw >> position) & 0x7
    position += 3
    x_raw = (raw >> position) & ((1 << width) - 1)
    position += width
    y_raw = (raw >> position) & ((1 << width) - 1)
    return {
        "tag": tag,
        "angle": angle,
        "quadrant": quadrant,
        "status": status,
        "x": _signed(x_raw, width),
        "y": _signed(y_raw, width),
    }


def _circular_error(actual: int, reference: float, width: int) -> float:
    modulus = 1 << width
    half = 1 << (width - 1)
    return abs((actual - reference + half) % modulus - half)


def _stream_records(width: int, cases, *, depth: int | None = None,
                    tag_width: int = 8, pause_cycles=()):
    """Feed cases one per cycle and return FIFO records in order."""
    count = len(cases)
    if depth is None:
        depth = 1 << max(1, (count - 1).bit_length())
    dut = AngleLocator(
        width=width,
        record_depth=depth,
        tag_width=tag_width,
        counter_width=max(16, tag_width),
    )
    records = []

    async def process(ctx):
        pause_at = set(pause_cycles)
        for tag, (x, y) in enumerate(cases):
            ctx.set(dut.x, x)
            ctx.set(dut.y, y)
            ctx.set(dut.tag_in, tag)
            ctx.set(dut.in_valid, 1)
            ctx.set(dut.pause, 1 if tag in pause_at else 0)
            ctx.set(dut.obs_pop, 0)
            await ctx.tick()

        ctx.set(dut.in_valid, 0)
        ctx.set(dut.pause, 0)
        for _ in range(dut.latency + 10):
            if ctx.get(dut.obs_written_count) == count:
                break
            await ctx.tick()

        for _ in range(count):
            if not ctx.get(dut.obs_valid):
                break
            records.append(_unpack_record(
                ctx.get(dut.obs_data), width, tag_width))
            ctx.set(dut.obs_pop, 1)
            await ctx.tick()
            ctx.set(dut.obs_pop, 0)

    _run_sim(dut, process)
    return dut, records


def _seam_cases(width: int):
    x_max = (1 << (width - 1)) - 1
    y_values = range(-16, 17) if width == 8 else range(-64, 65)
    cases = [(x_max, y) for y in y_values]
    cases.extend([
        (x_max, 0), (-x_max, 0), (0, x_max), (0, -x_max),
        (1, 0), (-1, 0), (0, 1), (0, -1),
        (x_max, x_max), (-x_max, x_max),
        (-x_max, -x_max), (x_max, -x_max),
        (2, -4), (4, -2), (-2, 4), (-4, 2),
    ])
    return cases


@pytest.mark.parametrize("width", [8, 16])
def test_seam_and_quadrant_accuracy_within_one_tick(width):
    cases = _seam_cases(width)
    _, records = _stream_records(width, cases, tag_width=8)

    assert len(records) == len(cases)
    assert [record["tag"] for record in records] == list(range(len(cases)))

    scale = (1 << width) / (2.0 * math.pi)
    max_error = 0.0
    for case, record in zip(cases, records):
        x, y = case
        assert record["x"] == x
        assert record["y"] == y
        if x == 0 and y == 0:
            assert record["status"] == ANGLE_STATUS_UNDEFINED
            continue
        reference = (math.atan2(y, x) * scale) % (1 << width)
        error = _circular_error(record["angle"], reference, width)
        max_error = max(max_error, error)
        assert error <= 1.0 + 1e-9, (width, case, record, reference, error)

    assert max_error < 0.9


@pytest.mark.parametrize("width", [8, 16])
def test_random_coordinate_grid_accuracy(width):
    rng = random.Random(0x145 + width)
    limit = 1 << (width - 1)
    cases = [(0, 0)]
    for _ in range(120):
        cases.append((rng.randint(-limit, limit - 1),
                      rng.randint(-limit, limit - 1)))
    cases.extend(_seam_cases(width)[:20])

    tag_width = max(8, (len(cases) - 1).bit_length())
    _, records = _stream_records(width, cases, tag_width=tag_width)
    assert len(records) == len(cases)

    scale = (1 << width) / (2.0 * math.pi)
    for case, record in zip(cases, records):
        x, y = case
        if x == 0 and y == 0:
            assert record["status"] == ANGLE_STATUS_UNDEFINED
            assert record["angle"] == 0
            continue
        reference = (math.atan2(y, x) * scale) % (1 << width)
        assert _circular_error(record["angle"], reference, width) <= 1.0 + 1e-9


def test_negative_seam_does_not_jump_to_opposite_half_circle():
    width = 8
    x = 127
    cases = [(x, y) for y in (-8, -4, -3, -2, -1, 0, 1, 2, 3, 4, 8)]
    _, records = _stream_records(width, cases)

    by_y = {case[1]: record for case, record in zip(cases, records)}
    for y in (-8, -4, -3, -2):
        angle = by_y[y]["angle"]
        assert angle >= 192, (y, angle)
        reference = reference_full_circle_angle(x, y, width)
        assert abs(angle - reference) <= 1 or min(
            abs(angle - reference), 256 - abs(angle - reference)) <= 1
    assert by_y[-1]["angle"] in (0, 255)
    for y in (1, 2, 3, 4, 8):
        angle = by_y[y]["angle"]
        assert angle <= 16, (y, angle)
    assert by_y[0]["angle"] == 0
    assert by_y[0]["status"] == ANGLE_STATUS_AXIS_X_POS


@pytest.mark.parametrize("width", [8, 16])
def test_exact_axes_and_undefined_have_separate_results(width):
    positive = (1 << (width - 1)) - 1
    cases = [
        (0, 0),
        (positive, 0),
        (0, positive),
        (-positive, 0),
        (0, -positive),
        (positive, 1),
        (0, 0),
        (positive, -1),
    ]
    _, records = _stream_records(width, cases, depth=16)

    assert records[0]["status"] == ANGLE_STATUS_UNDEFINED
    assert records[0]["angle"] == 0
    assert records[1]["status"] == ANGLE_STATUS_AXIS_X_POS
    assert records[1]["angle"] == 0
    assert records[2]["status"] == ANGLE_STATUS_AXIS_Y_POS
    assert records[2]["angle"] == 1 << (width - 2)
    assert records[3]["status"] == ANGLE_STATUS_AXIS_X_NEG
    assert records[3]["angle"] == 1 << (width - 1)
    assert records[4]["status"] == ANGLE_STATUS_AXIS_Y_NEG
    assert records[4]["angle"] == (3 << (width - 2)) & ((1 << width) - 1)
    assert records[6]["status"] == ANGLE_STATUS_UNDEFINED
    assert records[7]["status"] == 0


def test_later_legal_data_completes_after_undefined_input():
    cases = [(0, 0), (127, 0), (127, 8), (-64, 64), (0, -128)]
    dut, records = _stream_records(8, cases, depth=8)
    assert len(records) == len(cases)
    assert [r["tag"] for r in records] == [0, 1, 2, 3, 4]
    assert dut.obs_written_count.shape().width == 16


def test_pause_holds_sign_value_status_and_time_tag():
    dut = AngleLocator(width=8, record_depth=8, tag_width=8)
    captured = {}

    async def process(ctx):
        ctx.set(dut.x, 127)
        ctx.set(dut.y, -4)
        ctx.set(dut.tag_in, 7)
        ctx.set(dut.in_valid, 1)
        ctx.set(dut.pause, 1)
        for _ in range(6):
            await ctx.tick()
        assert ctx.get(dut.tag_out) == 0
        assert ctx.get(dut.out_valid) == 0
        assert ctx.get(dut.angle) == 0

        ctx.set(dut.pause, 0)
        for _ in range(dut.latency + 6):
            if ctx.get(dut.tag_out) == 7 and ctx.get(dut.out_valid):
                break
            await ctx.tick()

        assert ctx.get(dut.tag_out) == 7
        assert ctx.get(dut.out_valid) == 1
        before = {
            "angle": ctx.get(dut.angle),
            "signed": ctx.get(dut.signed_angle),
            "quadrant": ctx.get(dut.quadrant),
            "status": ctx.get(dut.status),
            "tag": ctx.get(dut.tag_out),
            "valid": ctx.get(dut.out_valid),
            "count": ctx.get(dut.obs_written_count),
            "level": ctx.get(dut.obs_count),
        }
        ctx.set(dut.pause, 1)
        held = []
        for _ in range(8):
            await ctx.tick()
            held.append({
                "angle": ctx.get(dut.angle),
                "signed": ctx.get(dut.signed_angle),
                "quadrant": ctx.get(dut.quadrant),
                "status": ctx.get(dut.status),
                "tag": ctx.get(dut.tag_out),
                "valid": ctx.get(dut.out_valid),
                "count": ctx.get(dut.obs_written_count),
                "level": ctx.get(dut.obs_count),
            })
        captured["before"] = before
        captured["held"] = held

    _run_sim(dut, process)
    assert all(row == captured["before"] for row in captured["held"])
    assert captured["before"]["status"] == 0
    assert captured["before"]["quadrant"] == 3
    assert captured["before"]["angle"] in (254, 255)


def test_continuous_stream_has_one_output_per_cycle_and_bounded_latency():
    width = 8
    count = 24
    dut = AngleLocator(width=width, record_depth=32, tag_width=8)
    trace = []

    async def process(ctx):
        cases = [(127 - (i % 8), (i % 17) - 8) for i in range(count)]
        total_cycles = count + dut.latency + 4
        for cycle in range(total_cycles):
            if cycle < count:
                x, y = cases[cycle]
                ctx.set(dut.x, x)
                ctx.set(dut.y, y)
                ctx.set(dut.tag_in, cycle)
                ctx.set(dut.in_valid, 1)
            else:
                ctx.set(dut.in_valid, 0)
            ctx.set(dut.pause, 0)
            await ctx.tick()
            trace.append((
                ctx.get(dut.out_valid),
                ctx.get(dut.tag_out),
                ctx.get(dut.angle),
                ctx.get(dut.status),
            ))

    _run_sim(dut, process)
    valid_tags = [tag for valid, tag, _, _ in trace if valid]
    assert valid_tags == list(range(count))
    valid_cycles = [index for index, (valid, *_ ) in enumerate(trace) if valid]
    assert valid_cycles == list(range(valid_cycles[0], valid_cycles[-1] + 1))
    assert dut.latency <= FixAtan2(width=width).latency + 2
    assert dut.latency == width + 2


def test_observation_fifo_stores_duplicates_independently():
    dut = ObservationRecorder(data_width=8, depth=8, counter_width=16)
    seen = []

    async def process(ctx):
        writes = [0x5A] * 4 + [0x5A, 0x5B, 0x5C]
        for value in writes:
            ctx.set(dut.write_data, value)
            ctx.set(dut.write_valid, 1)
            await ctx.tick()
        ctx.set(dut.write_valid, 0)
        assert ctx.get(dut.level) == 7
        assert ctx.get(dut.written_count) == 7
        assert ctx.get(dut.full) == 0

        for expected in writes:
            assert ctx.get(dut.read_valid) == 1
            assert ctx.get(dut.read_data) == expected
            seen.append(ctx.get(dut.read_data))
            ctx.set(dut.read_pop, 1)
            await ctx.tick()
            ctx.set(dut.read_pop, 0)

    _run_sim(dut, process)
    assert seen == [0x5A, 0x5A, 0x5A, 0x5A, 0x5A, 0x5B, 0x5C]


def test_observation_overflow_is_deterministic_and_does_not_stop_main():
    width = 8
    count = 12
    dut = AngleLocator(width=width, record_depth=4, tag_width=8,
                       counter_width=16)
    trace = []
    result = {}

    async def process(ctx):
        cases = [(127, i - 6) for i in range(count)]
        total_cycles = count + dut.latency + 8
        for cycle in range(total_cycles):
            if cycle < count:
                x, y = cases[cycle]
                ctx.set(dut.x, x)
                ctx.set(dut.y, y)
                ctx.set(dut.tag_in, cycle)
                ctx.set(dut.in_valid, 1)
            else:
                ctx.set(dut.in_valid, 0)
            ctx.set(dut.pause, 0)
            ctx.set(dut.obs_pop, 0)
            await ctx.tick()
            trace.append((ctx.get(dut.out_valid), ctx.get(dut.tag_out)))

        for _ in range(10):
            if ctx.get(dut.obs_written_count) == count:
                break
            await ctx.tick()

        result["written"] = ctx.get(dut.obs_written_count)
        result["overflow_count"] = ctx.get(dut.obs_overflow_count)
        result["overflow"] = ctx.get(dut.obs_overflow)
        result["level"] = ctx.get(dut.obs_count)
        result["full"] = ctx.get(dut.obs_full)
        result["first_records"] = []
        for _ in range(4):
            result["first_records"].append(_unpack_record(
                ctx.get(dut.obs_data), width, 8))
            ctx.set(dut.obs_pop, 1)
            await ctx.tick()
            ctx.set(dut.obs_pop, 0)

    _run_sim(dut, process)

    assert result["written"] == count
    assert result["overflow_count"] == count - 4
    assert result["overflow"] == 1
    assert result["level"] == 4
    assert result["full"] == 1
    assert [record["tag"] for record in result["first_records"]] == [0, 1, 2, 3]
    valid_tags = [tag for valid, tag in trace if valid]
    assert valid_tags == list(range(count))


def test_overflow_flag_can_be_cleared():
    dut = ObservationRecorder(data_width=4, depth=2, counter_width=8)

    async def process(ctx):
        for value in (1, 2, 3, 4):
            ctx.set(dut.write_data, value)
            ctx.set(dut.write_valid, 1)
            await ctx.tick()
        ctx.set(dut.write_valid, 0)
        assert ctx.get(dut.overflow) == 1
        assert ctx.get(dut.overflow_count) == 2
        ctx.set(dut.clear_overflow, 1)
        await ctx.tick()
        ctx.set(dut.clear_overflow, 0)
        assert ctx.get(dut.overflow) == 0
        assert ctx.get(dut.overflow_count) == 2

    _run_sim(dut, process)


def test_fifo_accepts_simultaneous_push_and_pop_when_full():
    dut = ObservationRecorder(data_width=8, depth=2, counter_width=8)

    async def process(ctx):
        for value in (1, 2):
            ctx.set(dut.write_data, value)
            ctx.set(dut.write_valid, 1)
            ctx.set(dut.read_pop, 0)
            await ctx.tick()
        ctx.set(dut.write_data, 3)
        ctx.set(dut.write_valid, 1)
        ctx.set(dut.read_pop, 1)
        await ctx.tick()

        assert ctx.get(dut.level) == 2
        assert ctx.get(dut.read_data) == 2
        assert ctx.get(dut.overflow) == 0
        assert ctx.get(dut.overflow_count) == 0
        assert ctx.get(dut.written_count) == 3
        assert ctx.get(dut.popped_count) == 1

        ctx.set(dut.write_valid, 0)
        ctx.set(dut.read_pop, 1)
        await ctx.tick()
        assert ctx.get(dut.level) == 1
        assert ctx.get(dut.read_data) == 3

    _run_sim(dut, process)


def test_observation_state_is_bounded_by_configured_depth():
    dut = AngleLocator(width=8, record_depth=8, tag_width=8)

    async def process(ctx):
        for tag in range(64):
            ctx.set(dut.x, 127)
            ctx.set(dut.y, tag % 17 - 8)
            ctx.set(dut.tag_in, tag & 0xFF)
            ctx.set(dut.in_valid, 1)
            await ctx.tick()
        ctx.set(dut.in_valid, 0)
        for _ in range(dut.latency + 12):
            if ctx.get(dut.obs_written_count) == 64:
                break
            await ctx.tick()
        assert ctx.get(dut.obs_count) == 8
        assert ctx.get(dut.obs_full) == 1
        assert ctx.get(dut.obs_overflow_count) == 56

    _run_sim(dut, process)
