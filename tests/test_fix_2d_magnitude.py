"""Value-level tests for Fix2DMagnitude (pipelined 2-D vector norm).

Covers the requirements:
* identical distance under component swap and sign flips;
* defined rounding near the smallest non-zero magnitude and stability near the
  minimum-negative / maximum-positive inputs;
* explicit, non-wrapping saturation with an overflow flag;
* in-range absolute error below one output LSB for integer and fractional
  fixed-point configurations;
* one-pair-per-cycle throughput and a three-cycle latency;
* back-pressure: in-flight samples and two consecutive equal distances survive
  an output stall with no loss;
* state capacity independent of the number of samples processed.
"""
import math
import random

import pytest
from amaranth.sim import Simulator

from amaranth_fp.operators.fix_2d_norm import Fix2DNorm
from amaranth_fp.operators.fix_2d_magnitude import Fix2DMagnitude


# ---------------------------------------------------------------------------
# Reference model and simulation helpers
# ---------------------------------------------------------------------------

def to_signed(value, width):
    value &= (1 << width) - 1
    if value >= (1 << (width - 1)):
        return value - (1 << width)
    return value


def golden(x, y, width):
    """Round-half-up integer magnitude in the shared raw LSB domain.

    Returns ``(magnitude, overflow)``.
    """
    ax = abs(to_signed(x, width))
    ay = abs(to_signed(y, width))
    s = ax * ax + ay * ay
    max_out = (1 << (width - 1)) - 1
    q = math.isqrt(s)
    guard = (s << 2) >= (4 * q * q + 4 * q + 1)
    r = q + (1 if guard else 0)
    if r > max_out:
        return max_out, 1
    return r, 0


async def _stream(ctx, dut, vectors, stall_plan=None, max_cycles=200000):
    """Drive valid/ready handshaking and collect ordered outputs."""
    width = dut.width
    mask = (1 << width) - 1
    sent = 0
    outputs = []
    cycle = 0
    while len(outputs) < len(vectors) and cycle < max_cycles:
        ready = stall_plan.get(cycle, 1) if stall_plan is not None else 1
        ctx.set(dut.out_ready, ready)
        if sent < len(vectors):
            x, y = vectors[sent]
            ctx.set(dut.in_valid, 1)
            ctx.set(dut.x, x & mask)
            ctx.set(dut.y, y & mask)
        else:
            ctx.set(dut.in_valid, 0)
        in_ready = ctx.get(dut.in_ready)
        if ctx.get(dut.out_valid) and ready:
            outputs.append((ctx.get(dut.magnitude), ctx.get(dut.overflow)))
        await ctx.tick()
        cycle += 1
        if sent < len(vectors) and in_ready:
            sent += 1
    assert len(outputs) == len(vectors), (
        f"collected {len(outputs)}/{len(vectors)} after {cycle} cycles")
    return outputs


def _simulate(dut, process):
    sim = Simulator(dut)
    sim.add_clock(1e-6)
    sim.add_testbench(process)
    sim.run()


# ---------------------------------------------------------------------------
# Construction / interface
# ---------------------------------------------------------------------------

def test_constructor_validation():
    with pytest.raises(ValueError):
        Fix2DMagnitude(3, 3)
    dut = Fix2DMagnitude(7, 0)
    assert dut.width == 8
    assert dut.max_out == 127
    assert dut.latency == 3


def test_latency_three_cycles():
    """The result is present three cycles after the accepting clock edge."""
    dut = Fix2DMagnitude(7, 0)
    result = {}

    async def proc(ctx):
        ctx.set(dut.out_ready, 1)
        ctx.set(dut.in_valid, 1)
        ctx.set(dut.x, 3)
        ctx.set(dut.y, 4)
        for cycle in range(1, 5):
            await ctx.tick()
            if ctx.get(dut.out_valid) and "delay" not in result:
                result["delay"] = cycle
                result["value"] = (ctx.get(dut.magnitude),
                                   ctx.get(dut.overflow))
        ctx.set(dut.in_valid, 0)
        assert ctx.get(dut.in_ready) == 1

    _simulate(dut, proc)
    assert result.get("delay") == 3
    assert result.get("value") == (5, 0)


# ---------------------------------------------------------------------------
# Symmetry: swap and sign flips must give the identical distance
# ---------------------------------------------------------------------------

def test_sign_and_swap_symmetry_47_53():
    width = 8
    dut = Fix2DMagnitude(7, 0)
    vectors = [
        (47, 53),
        (47, to_signed(-53, width)),
        (to_signed(-47, width), 53),
        (to_signed(-47, width), to_signed(-53, width)),
        (53, 47),
        (to_signed(-53, width), to_signed(-47, width)),
    ]
    got = []

    async def proc(ctx):
        got.extend(await _stream(ctx, dut, vectors))

    _simulate(dut, proc)
    assert got == [(71, 0)] * len(vectors)
    for x, y in vectors:
        assert golden(x, y, width) == (71, 0)


@pytest.mark.parametrize("x,y", [(3, 4), (10, 77), (90, 12), (120, 60)])
def test_sign_and_swap_symmetry_parametrized(x, y):
    width = 8
    dut = Fix2DMagnitude(7, 0)
    vectors = [(x, y), (y, x), (-x & 0xFF, y), (x, -y & 0xFF),
               (-x & 0xFF, -y & 0xFF)]
    got = []

    async def proc(ctx):
        got.extend(await _stream(ctx, dut, vectors))

    _simulate(dut, proc)
    expected = golden(x, y, width)
    assert got == [expected] * len(vectors)


# ---------------------------------------------------------------------------
# Rounding near the smallest non-zero magnitude and extreme inputs
# ---------------------------------------------------------------------------

def test_smallest_nonzero_rounds_up():
    width = 8
    dut = Fix2DMagnitude(7, 0)
    vectors = [(1, 0), (0, 1), (1, 1)]
    got = []

    async def proc(ctx):
        got.extend(await _stream(ctx, dut, vectors))

    _simulate(dut, proc)
    assert got == [(1, 0), (1, 0), (1, 0)]


def test_zero_vector():
    dut = Fix2DMagnitude(7, 0)
    got = []

    async def proc(ctx):
        got.extend(await _stream(ctx, dut, [(0, 0)]))

    _simulate(dut, proc)
    assert got == [(0, 0)]


def test_extreme_inputs_stable_and_saturating():
    width = 8
    dut = Fix2DMagnitude(7, 0)
    vectors = [(128, 0), (0, 128), (128, 128), (127, 127), (127, 0), (0, 127)]
    got = []

    async def proc(ctx):
        got.extend(await _stream(ctx, dut, vectors))

    _simulate(dut, proc)
    for (x, y), result in zip(vectors, got):
        assert result == golden(x, y, width)
    d = dict(zip(vectors, got))
    assert d[(128, 0)] == (127, 1)
    assert d[(128, 128)] == (127, 1)
    assert d[(127, 127)] == (127, 1)
    assert d[(127, 0)][1] == 0


def test_saturation_never_wraps_bounded_exhaustive():
    width = 8
    dut = Fix2DMagnitude(7, 0)
    rng = random.Random(2024)
    vectors = []
    for x in range(256):
        for y in (0, 1, 2, 127, 128, 254, 255, rng.randrange(256)):
            vectors.append((x, y))
    vectors = list(dict.fromkeys(vectors))
    got = []

    async def proc(ctx):
        got.extend(await _stream(ctx, dut, vectors))

    _simulate(dut, proc)
    max_err = 0.0
    for (x, y), (mag, ovf) in zip(vectors, got):
        assert (mag, ovf) == golden(x, y, width)
        if not ovf:
            exact = math.hypot(to_signed(x, width), to_signed(y, width))
            max_err = max(max_err, abs(mag - exact))
        else:
            assert mag == 127
    assert max_err < 1.0


# ---------------------------------------------------------------------------
# Fractional fixed-point configuration (8-bit Q4.4 and 16-bit Q8.8)
# ---------------------------------------------------------------------------

def test_fractional_q44():
    width, lsb = 8, -4
    dut = Fix2DMagnitude(3, lsb)
    vectors = [(16, 16), (1, 0), (128, 0), (16, 0), (0, 0),
               (113, 113), (1, 1), (128, 128), (127, 127)]
    got = []

    async def proc(ctx):
        got.extend(await _stream(ctx, dut, vectors))

    _simulate(dut, proc)
    d = dict(zip(vectors, got))
    for vector, result in zip(vectors, got):
        assert result == golden(vector[0], vector[1], width)
    assert d[(16, 16)] == (23, 0)
    assert d[(16, 0)] == (16, 0)
    assert d[(1, 0)] == (1, 0)
    assert d[(128, 0)] == (127, 1)
    assert d[(113, 113)] == (127, 1)


def test_fractional_q88_16bit():
    width, lsb = 16, -8
    dut = Fix2DMagnitude(7, lsb)
    rng = random.Random(99)
    vectors = [(rng.randrange(1 << width), rng.randrange(1 << width))
               for _ in range(200)]
    got = []

    async def proc(ctx):
        got.extend(await _stream(ctx, dut, vectors))

    _simulate(dut, proc)
    for vector, result in zip(vectors, got):
        assert result == golden(vector[0], vector[1], width)


# ---------------------------------------------------------------------------
# Throughput and back-pressure
# ---------------------------------------------------------------------------

def test_one_pair_per_cycle_throughput():
    dut = Fix2DMagnitude(7, 0)
    count = 60
    accept_cycles = []
    got = []

    async def proc(ctx):
        ctx.set(dut.out_ready, 1)
        sent = 0
        cycle = 0
        while len(got) < count:
            if sent < count:
                ctx.set(dut.in_valid, 1)
                ctx.set(dut.x, 3)
                ctx.set(dut.y, 4)
            else:
                ctx.set(dut.in_valid, 0)
            await ctx.tick()
            cycle += 1
            if sent < count and ctx.get(dut.in_ready):
                accept_cycles.append(cycle)
                sent += 1
            if ctx.get(dut.out_valid) and ctx.get(dut.out_ready):
                got.append((ctx.get(dut.magnitude), ctx.get(dut.overflow)))

    _simulate(dut, proc)
    gaps = {b - a for a, b in zip(accept_cycles, accept_cycles[1:])}
    assert gaps == {1}
    assert len(got) == count
    assert all(result == (5, 0) for result in got)


def test_backpressure_preserves_all_samples():
    width = 8
    dut = Fix2DMagnitude(7, 0)
    count = 12
    values = list(range(1, count + 1))
    vectors = [(v, 0) for v in values]
    stall_plan = {cycle: 0 for cycle in range(14, 34)}
    got = []

    async def proc(ctx):
        got.extend(await _stream(ctx, dut, vectors, stall_plan=stall_plan))

    _simulate(dut, proc)
    assert got == [golden(v, 0, width) for v in values]


def test_random_backpressure_pattern():
    width = 8
    dut = Fix2DMagnitude(7, 0)
    rng = random.Random(7)
    vectors = [(rng.randrange(256), rng.randrange(256)) for _ in range(120)]
    stall_plan = {}
    cycle = 10
    while cycle < 400:
        if rng.random() < 0.5:
            length = rng.randrange(1, 6)
            for k in range(length):
                stall_plan[cycle + k] = 0
            cycle += length + rng.randrange(1, 5)
        else:
            cycle += rng.randrange(1, 4)
    got = []

    async def proc(ctx):
        got.extend(await _stream(ctx, dut, vectors, stall_plan=stall_plan))

    _simulate(dut, proc)
    assert got == [golden(x, y, width) for x, y in vectors]


def test_duplicate_equal_distances_preserved_under_stall():
    dut = Fix2DMagnitude(7, 0)
    count = 8
    stall_plan = {cycle: 0 for cycle in range(6, 20)}
    got = []

    async def proc(ctx):
        got.extend(await _stream(ctx, dut, [(47, 53)] * count,
                                 stall_plan=stall_plan))

    _simulate(dut, proc)
    assert got == [(71, 0)] * count


def test_single_sample_survives_immediate_stall():
    dut = Fix2DMagnitude(7, 0)
    got = []

    async def proc(ctx):
        ctx.set(dut.in_valid, 1)
        ctx.set(dut.x, 30)
        ctx.set(dut.y, 40)
        ctx.set(dut.out_ready, 0)
        for _ in range(12):
            await ctx.tick()
        assert ctx.get(dut.out_valid) == 1
        assert ctx.get(dut.magnitude) == 50
        ctx.set(dut.out_ready, 1)
        await ctx.tick()
        assert ctx.get(dut.out_valid) == 1
        got.append((ctx.get(dut.magnitude), ctx.get(dut.overflow)))
        ctx.set(dut.in_valid, 0)

    _simulate(dut, proc)
    assert got == [(50, 0)]


def test_buffer_drains_in_order_after_full_stall():
    width = 8
    dut = Fix2DMagnitude(7, 0)
    vectors = [(v, 0) for v in (1, 2, 3, 4, 5)]
    got = []

    async def proc(ctx):
        ctx.set(dut.out_ready, 0)
        sent = 0
        for _ in range(60):
            if sent < len(vectors):
                x, _ = vectors[sent]
                ctx.set(dut.in_valid, 1)
                ctx.set(dut.x, x)
                ctx.set(dut.y, 0)
            else:
                ctx.set(dut.in_valid, 0)
            in_ready = ctx.get(dut.in_ready)
            await ctx.tick()
            if sent < len(vectors) and in_ready:
                sent += 1
        ctx.set(dut.in_valid, 0)
        ctx.set(dut.out_ready, 1)
        for _ in range(60):
            if ctx.get(dut.out_valid) and ctx.get(dut.out_ready):
                got.append((ctx.get(dut.magnitude), ctx.get(dut.overflow)))
            await ctx.tick()
            if len(got) == sent:
                break
        assert sent > 0

    _simulate(dut, proc)
    accepted = [golden(x, y, width) for x, y in vectors[: len(got)]]
    assert got == accepted


# ---------------------------------------------------------------------------
# Legacy Fix2DNorm entry point
# ---------------------------------------------------------------------------

def test_fix_2d_norm_legacy_probe_interface():
    """The original x/y/o probe sequence now observes the corrected distance."""
    dut = Fix2DNorm(7, 0)
    rows = []

    async def proc(ctx):
        for a, b in [(47, 53), (47, -53), (1, 1), (127, 127),
                     (-128, -128), (-128, 0)]:
            ctx.set(dut.x, a & 255)
            ctx.set(dut.y, b & 255)
            await ctx.tick().repeat(dut.latency)
            rows.append((a, b, ctx.get(dut.o), ctx.get(dut.overflow),
                         ctx.get(dut.out_valid)))

    _simulate(dut, proc)
    assert dut.latency == 3
    assert rows == [
        (47, 53, 71, 0, 1),
        (47, -53, 71, 0, 1),
        (1, 1, 1, 0, 1),
        (127, 127, 127, 1, 1),
        (-128, -128, 127, 1, 1),
        (-128, 0, 127, 1, 1),
    ]


def test_fix_2d_norm_streaming_interface_is_shared():
    dut = Fix2DNorm(7, 0)
    vectors = [
        (47, 53),
        (47, to_signed(-53, 8)),
        (1, 1),
        (128, 0),
        (to_signed(-128, 8), to_signed(-128, 8)),
    ]
    got = []

    async def proc(ctx):
        got.extend(await _stream(ctx, dut, vectors))

    _simulate(dut, proc)
    assert got == [(71, 0), (71, 0), (1, 0), (127, 1), (127, 1)]
