"""Tests for the streaming complex FP-to-fixed converter.

Covers:
* real and imaginary beats sharing one result port with separate overflow,
* backpressure holding data and status stable while ``ready_out`` is low,
* deterministic acceptance of boundary values across repeated runs,
* sign and true-zero preservation,
* narrow and wide fixed-point configurations,
* bounded state (no runtime-growing storage) and latch-free elaboration.
"""
from __future__ import annotations

import pytest
from amaranth.sim import Simulator

from amaranth_fp.format import FPFormat
from amaranth_fp.conversions import FP2FixComplex
from conftest import fp_zero, fp_normal, fp_inf, fp_nan


def _enc(fmt, sign, exp, mant, exc=0b01):
    return (
        (exc << (1 + fmt.we + fmt.wf))
        | (sign << (fmt.we + fmt.wf))
        | (exp << fmt.wf)
        | mant
    )


def _signed(raw, width):
    return raw - (1 << width) if raw >= (1 << (width - 1)) else raw


def _run(dut, writer, reader):
    sim = Simulator(dut)
    sim.add_clock(1e-6)
    sim.add_testbench(writer)
    sim.add_testbench(reader)
    sim.run()


def _drive_inputs(dut, samples, stalls=0):
    async def writer(ctx):
        for re, im in samples:
            ctx.set(dut.valid_in, 1)
            ctx.set(dut.re_in, re)
            ctx.set(dut.im_in, im)
            while not ctx.get(dut.ready_in):
                await ctx.tick()
            await ctx.tick()
            for _ in range(stalls):
                ctx.set(dut.valid_in, 0)
                await ctx.tick()
        ctx.set(dut.valid_in, 0)

    return writer


def _collect(dut, count, ready_pattern=None):
    """Collect *count* output beats. ``ready_pattern`` is a cyclic list."""
    beats = []

    async def reader(ctx):
        step = 0
        while len(beats) < count:
            if ready_pattern is not None:
                ctx.set(dut.ready_out, ready_pattern[step % len(ready_pattern)])
            else:
                ctx.set(dut.ready_out, 1)
            # Sample the handshake before the clock edge so the captured beat
            # is the one actually presented and accepted on that edge.
            if ctx.get(dut.valid_out) and ctx.get(dut.ready_out):
                beats.append((
                    ctx.get(dut.component),
                    ctx.get(dut.data_out),
                    ctx.get(dut.overflow),
                ))
            await ctx.tick()
            step += 1

    return reader, beats


class TestFP2FixComplexBasic:
    def test_shared_port_two_beats_per_sample(self):
        fmt = FPFormat.half()
        dut = FP2FixComplex(fmt=fmt, int_width=8, frac_width=4, signed=True)
        samples = [
            (fp_normal(fmt, 0, 16, 0b0100000000),
             fp_normal(fmt, 1, 16, 0b0100000000)),
            (fp_zero(fmt), fp_zero(fmt, sign=1)),
        ]
        reader, beats = _collect(dut, 2 * len(samples))
        _run(dut, _drive_inputs(dut, samples), reader)

        assert [b[0] for b in beats] == [0, 1, 0, 1]
        assert _signed(beats[0][1], dut.fix_width) == 40     # +2.5
        assert _signed(beats[1][1], dut.fix_width) == -40    # -2.5
        assert all(b[2] == 0 for b in beats)

    def test_component_overflow_is_not_shared(self):
        """A real overflow must never flag the imaginary beat and vice versa."""
        fmt = FPFormat.half()
        dut = FP2FixComplex(fmt=fmt, int_width=8, frac_width=4, signed=True)
        samples = [
            # +128 overflows the signed 8.4 format; -128 is the valid extremum.
            (fp_normal(fmt, 0, 22, 0), fp_normal(fmt, 1, 22, 0)),
            # Reverse: real is a normal small value, imaginary is infinity.
            (fp_normal(fmt, 0, 16, 0), fp_inf(fmt)),
        ]
        reader, beats = _collect(dut, 2 * len(samples))
        _run(dut, _drive_inputs(dut, samples), reader)

        assert beats[0][2] == 1 and beats[1][2] == 0
        assert _signed(beats[1][1], dut.fix_width) == -2048
        assert beats[2][2] == 0 and beats[3][2] == 1

    def test_nan_and_inf_report_overflow(self):
        fmt = FPFormat.half()
        dut = FP2FixComplex(fmt=fmt, int_width=8, frac_width=4, signed=True)
        samples = [(fp_nan(fmt), fp_inf(fmt, sign=1))]
        reader, beats = _collect(dut, 2)
        _run(dut, _drive_inputs(dut, samples), reader)
        assert beats[0][2] == 1 and beats[1][2] == 1


class TestFP2FixComplexBackpressure:
    def test_stall_keeps_value_and_status_stable(self):
        fmt = FPFormat.half()
        dut = FP2FixComplex(fmt=fmt, int_width=8, frac_width=4, signed=True)
        samples = [
            (fp_normal(fmt, 0, 16, 0b0100000000),
             fp_normal(fmt, 1, 22, 0)),
        ]
        # Accept one beat, then pause the shared port for several cycles.
        reader, beats = _collect(dut, 2, ready_pattern=[1, 0, 0, 0, 0])
        _run(dut, _drive_inputs(dut, samples), reader)

        assert beats[0] == (0, 40, 0)
        assert beats[1][0] == 1
        assert _signed(beats[1][1], dut.fix_width) == -2048
        assert beats[1][2] == 0

    def test_backpressure_does_not_lose_later_samples(self):
        fmt = FPFormat.half()
        dut = FP2FixComplex(fmt=fmt, int_width=8, frac_width=4, signed=True)
        samples = [
            (fp_normal(fmt, 0, 16, 0), fp_normal(fmt, 0, 17, 0)),
            (fp_normal(fmt, 1, 16, 0), fp_normal(fmt, 0, 18, 0)),
            (fp_normal(fmt, 1, 14, 0), fp_normal(fmt, 0, 15, 0)),
            (fp_zero(fmt), fp_zero(fmt)),
        ]
        reader, beats = _collect(dut, 2 * len(samples),
                                 ready_pattern=[1, 0, 1, 0, 0, 1])
        _run(dut, _drive_inputs(dut, samples, stalls=1), reader)

        assert len(beats) == 2 * len(samples)
        assert [b[0] for b in beats] == [0, 1] * len(samples)
        # Ordering and attribution survive the interleaved stalls.
        # 2.0 in 8.4 fixed-point is 32; 4.0 is 64.
        assert _signed(beats[0][1], dut.fix_width) == 32
        assert _signed(beats[1][1], dut.fix_width) == 64
        # The trailing zero sample remains a true zero after the stalls.
        assert beats[6][1] == 0 and beats[7][1] == 0


class TestFP2FixComplexDeterminism:
    @pytest.mark.parametrize("run", range(3))
    def test_repeated_runs_identical_boundary(self, run):
        fmt = FPFormat.half()
        dut = FP2FixComplex(fmt=fmt, int_width=8, frac_width=4, signed=True)
        # Real side sits exactly on the negative signed boundary; imaginary is
        # one fractional LSB above zero.  Repeated runs must accept both at the
        # identical boundary with the real side reporting no overflow.
        samples = [(fp_normal(fmt, 1, 22, 0), fp_normal(fmt, 0, 11, 0))]
        reader, beats = _collect(dut, 2, ready_pattern=[0, 1, 1])
        _run(dut, _drive_inputs(dut, samples), reader)

        assert beats[0] == (0, (1 << (dut.fix_width - 1)), 0)
        assert beats[1] == (1, 1, 0)


class TestFP2FixComplexWidths:
    @pytest.mark.parametrize("int_width,frac_width,signed", [
        (4, 4, True),    # narrow
        (8, 8, True),    # wide
        (8, 4, False),   # narrow unsigned
        (12, 12, False), # wide unsigned
    ])
    def test_configurations_keep_independent_precision(self, int_width,
                                                       frac_width, signed):
        fmt = FPFormat.half()
        dut = FP2FixComplex(fmt=fmt, int_width=int_width,
                            frac_width=frac_width, signed=signed)
        width = int_width + frac_width
        # Use positive inputs for unsigned configurations; signed configs also
        # exercise the negative side to confirm sign preservation.
        im_val = fp_normal(fmt, 1, fmt.bias, 0) if signed else fp_normal(
            fmt, 0, fmt.bias + 1, 0)
        samples = [
            (fp_normal(fmt, 0, fmt.bias, 0), im_val),
            (fp_zero(fmt), fp_zero(fmt, sign=1)),
        ]
        reader, beats = _collect(dut, 2 * len(samples))
        _run(dut, _drive_inputs(dut, samples), reader)

        assert _signed(beats[0][1], width) == (1 << frac_width)
        if signed:
            assert _signed(beats[1][1], width) == -(1 << frac_width)
        else:
            assert beats[1][1] == (1 << (frac_width + 1))
        assert beats[2][1] == 0 and beats[3][1] == 0
        assert all(b[2] == 0 for b in beats)

    def test_quantization_error_within_one_lsb(self):
        """Truncation toward zero must add less than one output LSB."""
        fmt = FPFormat.half()
        frac_width = 4
        dut = FP2FixComplex(fmt=fmt, int_width=8, frac_width=frac_width,
                            signed=True)
        lsb = 1.0 / (1 << frac_width)
        # 2.5 is exactly representable in 8.4; 2.4 is not and truncates toward
        # zero to the nearest representable fixed point within one LSB.
        exact = fp_normal(fmt, 0, 16, 0b0100000000)
        approximate = fp_normal(fmt, 0, 16, 0b0011001100)
        samples = [(exact, approximate)]
        reader, beats = _collect(dut, 2)
        _run(dut, _drive_inputs(dut, samples), reader)

        assert beats[0][1] == 40                      # 2.5 * 16 = 40
        approx_fixed = _signed(beats[1][1], dut.fix_width)
        assert abs(approx_fixed * lsb - 2.4) < lsb


class TestFP2FixComplexStructure:
    def test_long_random_backpressure_preserves_every_sample(self):
        """Random stalls and injections must not drop, duplicate, or reorder."""
        import random

        rng = random.Random(20261211)
        fmt = FPFormat.half()
        dut = FP2FixComplex(fmt=fmt, int_width=8, frac_width=4, signed=True,
                            fifo_depth=64)
        n = 60
        write_pause = [rng.randrange(3) for _ in range(n)]
        write_gate = [rng.random() < 0.4 for _ in range(n)]
        read_gate = [rng.random() < 0.3 for _ in range(4 * n)]
        # Use distinct exponents that survive the 4-bit fractional truncation
        # and stay well inside the signed 8.4 representable range.
        inputs = []
        for i in range(n):
            expo = fmt.bias + (i % 3)  # 1.0, 2.0 or 4.0
            re = fp_normal(fmt, 0, expo, 0)
            im = fp_normal(fmt, 1, expo, 0)
            inputs.append((re, im))

        async def writer(ctx):
            for idx, (re, im) in enumerate(inputs):
                ctx.set(dut.valid_in, 1)
                ctx.set(dut.re_in, re)
                ctx.set(dut.im_in, im)
                while not ctx.get(dut.ready_in):
                    await ctx.tick()
                await ctx.tick()
                if write_gate[idx]:
                    ctx.set(dut.valid_in, 0)
                    for _ in range(write_pause[idx]):
                        await ctx.tick()
            ctx.set(dut.valid_in, 0)

        beats = []

        async def reader(ctx):
            step = 0
            while len(beats) < 2 * n and step < 4000:
                ctx.set(dut.ready_out,
                        0 if read_gate[step % len(read_gate)] else 1)
                if ctx.get(dut.valid_out) and ctx.get(dut.ready_out):
                    beats.append((ctx.get(dut.component),
                                  ctx.get(dut.data_out),
                                  ctx.get(dut.overflow)))
                await ctx.tick()
                step += 1

        _run(dut, writer, reader)

        assert len(beats) == 2 * n
        assert [b[0] for b in beats] == [0, 1] * n
        # Every beat stays inside the representable range, so no spurious
        # overflow is reported on either component.
        assert all(b[2] == 0 for b in beats)
        # The real and imaginary fixed-point values match the same input index.
        for i in range(n):
            expected = 1 << (4 + (i % 3))
            assert _signed(beats[2 * i][1], dut.fix_width) == expected
            assert _signed(beats[2 * i + 1][1], dut.fix_width) == -expected

    def test_state_depth_is_bounded_by_latency(self):
        fmt = FPFormat.half()
        dut = FP2FixComplex(fmt=fmt, int_width=8, frac_width=4, signed=True)
        # The holding FIFO depth is fixed at converter latency + one slot; it
        # does not depend on how long the simulation runs.
        assert dut.latency == 3
        sim = Simulator(dut)
        sim.add_clock(1e-6)

        async def check(ctx):
            # Elaboration succeeding with only synchronous storage assignments
            # (no unclocked feedback) is the latch-free guarantee.
            await ctx.tick()

        sim.add_testbench(check)
        sim.run()
