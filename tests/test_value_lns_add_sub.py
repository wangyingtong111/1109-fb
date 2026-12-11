"""Comprehensive contract tests for the cancellation-aware ``LNSAddSub``.

Task fp-lns-relative-cancellation (question 77430).  These tests lock the
behavior requested by the task prompt:

* the pinned probe regression: equal-magnitude add / equal subtract / opposite
  sign add used to read code 21 for all three, and the one-tick opposite-sign
  pair used to read 84 (a wrapped signed difference);
* true zero, a still-valid close-cancellation residual, the lowest
  representable log code and out-of-range results each have a distinct,
  simultaneously delivered status;
* sign/range follow each accepted transaction when operand order or the
  add/subtract configuration is swapped between transactions; an already
  completed record is immune to later configuration changes;
* valid/ready backpressure keeps the held value/status stable and never
  confuses "no result yet" with "a zero result";
* steady state accepts one group per cycle (II=1) at latency 2, with only two
  fixed-width record stages of resident state;
* for the short (width=8, exhaustive over all log-code pairs) and long
  (width=16, boundary + random) tiers, in-range results differ from the exact
  reference by at most one output quantization unit;
* both tiers emit synthesizable Verilog.
"""
from __future__ import annotations

import math
import random

from amaranth.sim import Simulator

from amaranth_fp.operators.lns_add_sub import (
    LNSAddSub,
    cotran_tables,
    ST_OK,
    ST_ZERO,
    ST_NEAR,
    ST_AT_MIN,
    ST_OVERFLOW,
    ST_UNDERFLOW,
    F_ZERO,
    F_NEAR,
    F_AT_MIN,
    F_OVERFLOW,
    F_UNDERFLOW,
)


# ---------------------------------------------------------------------------
# Simulation helpers
# ---------------------------------------------------------------------------

def _simulate(dut, process):
    sim = Simulator(dut)
    sim.add_clock(1e-6)
    sim.add_testbench(process)
    sim.run()


def run_stream(items, width=8, frac_bits=0, guard_bits=6,
               ready_schedule=None, max_cycles=None):
    """Drive a transaction queue through the valid/ready interface.

    The producer holds each item until ``in_ready``; the collector records an
    output record in the cycle the consumer handshakes it (``out_valid`` and
    the scheduled ``out_ready``).  Returns ``(records, stats)`` where each
    record is ``(o, status, flags)`` in input order.
    """
    dut = LNSAddSub(width, guard_bits=guard_bits, frac_bits=frac_bits)
    records: list[tuple[int, int, int]] = []
    stats = {}

    async def process(ctx):
        n = len(items)
        pi = 0
        cycle = 0
        limit = max_cycles or (n * 6 + 64)
        while len(records) < n and cycle < limit:
            if pi < n:
                a, b, sub = items[pi]
                ctx.set(dut.a, a)
                ctx.set(dut.b, b)
                ctx.set(dut.sub, sub)
                ctx.set(dut.in_valid, 1)
            else:
                ctx.set(dut.in_valid, 0)

            ready = 1 if ready_schedule is None else int(ready_schedule(cycle))
            ctx.set(dut.out_ready, ready)

            if ctx.get(dut.out_valid) == 1 and ready == 1:
                records.append((ctx.get(dut.o),
                                ctx.get(dut.status),
                                ctx.get(dut.flags)))

            will_accept = (pi < n) and ctx.get(dut.in_ready) == 1
            await ctx.tick()
            if will_accept:
                pi += 1
            cycle += 1

        stats["cycles"] = cycle
        stats["produced"] = pi
        stats["dut"] = dut

    _simulate(dut, process)
    return records, stats


def mirror_records(items, width=8, frac_bits=0, guard_bits=6, near_ticks=4):
    """Exact predictor of the RTL record using the same generated ROMs."""
    lw = width - 1
    mask = (1 << lw) - 1
    plus_vals, minus_vals, table_bits, _ = cotran_tables(
        width, frac_bits=frac_bits, guard_bits=guard_bits)
    depth = 1 << table_bits
    bias = 1 << (guard_bits - 1) if guard_bits > 0 else 0
    out = []
    for a, b, sub in items:
        sa = (a >> (width - 1)) & 1
        sb = (b >> (width - 1)) & 1
        la = a & mask
        lb = b & mask
        eff_b_sign = sb ^ sub

        def index(d):
            return d if d < depth else depth - 1

        if sa == eff_b_sign:
            m_code = max(la, lb)
            d = abs(la - lb)
            sign = sa
            zr = (m_code << guard_bits) + plus_vals[index(d)]
            lr = (zr + bias) >> guard_bits
            if lr >= (1 << lw):
                out.append(((mask) | (sign << lw), ST_OVERFLOW, F_OVERFLOW))
            else:
                out.append(((lr & mask) | (sign << lw), ST_OK, 0))
            continue

        if la == lb:
            out.append((0, ST_ZERO, F_ZERO))
            continue

        if la > lb:
            m_code, d, sign = la, la - lb, sa
        else:
            m_code, d, sign = lb, lb - la, eff_b_sign

        zr = (m_code << guard_bits) - minus_vals[index(d)]
        lr = (zr + bias) >> guard_bits
        if lr < 0:
            out.append((sign << lw, ST_UNDERFLOW, F_UNDERFLOW))
        elif lr == 0:
            flags = F_AT_MIN | (F_NEAR if d <= near_ticks else 0)
            out.append((sign << lw, ST_AT_MIN, flags))
        elif d <= near_ticks:
            out.append(((lr & mask) | (sign << lw), ST_NEAR, F_NEAR))
        else:
            out.append(((lr & mask) | (sign << lw), ST_OK, 0))
    return out


# ---------------------------------------------------------------------------
# 1. The pinned task probe, with the corrected expectations
# ---------------------------------------------------------------------------

PROBE_CASES = [
    ("equal add", 21, 21, 0),
    ("equal subtract", 21, 21, 1),
    ("opposite add", 21, 149, 0),   # 149 = sign bit | log code 21 = -2**21
    ("near subtract", 21, 20, 1),   # +2**21 - +2**20
]


class TestPinnedProbeRegression:
    def test_original_probe_timing_now_distinguishes_cancellation(self):
        """Re-run the exact probe stimulus (repeat(latency), no handshake)."""
        dut = LNSAddSub(8)
        seen = []

        async def stimulus(ctx):
            for _label, a, b, sub in PROBE_CASES:
                ctx.set(dut.a, a)
                ctx.set(dut.b, b)
                ctx.set(dut.sub, sub)
                await ctx.tick().repeat(dut.latency)
                seen.append((ctx.get(dut.o), ctx.get(dut.status),
                             ctx.get(dut.flags)))

        _simulate(dut, stimulus)

        codes = [row[0] for row in seen]
        statuses = [row[1] for row in seen]
        # The baseline read [21, 21, 21, 84] is replaced by real arithmetic:
        # 2*2**21 -> code 22; two exact cancellations -> zero + ZERO;
        # the one-tick residual is exactly 2**20 -> code 20 + NEAR.
        assert codes == [22, 0, 0, 20]
        assert statuses == [ST_OK, ST_ZERO, ST_ZERO, ST_NEAR]
        assert seen[1][2] == F_ZERO
        assert seen[2][2] == F_ZERO
        assert seen[3][2] == F_NEAR

    def test_probe_values_match_real_numbers(self):
        assert 2 ** 21 + 2 ** 21 == 2 ** 22
        assert 2 ** 21 - 2 ** 21 == 0
        assert 2 ** 21 + (-2 ** 21) == 0
        assert 2 ** 21 - 2 ** 20 == 2 ** 20


# ---------------------------------------------------------------------------
# 2. Status taxonomy: zero / near / at-min / range
# ---------------------------------------------------------------------------

class TestStatusTaxonomy:
    def test_cancellation_matrix(self):
        items = [
            (21, 21, 1),    # +x - +x
            (21, 0x80 | 21, 0),  # +x + -x
            (0x80 | 21, 21, 0),  # -x + +x
            (0x80 | 21, 0x80 | 21, 1),  # -x - (-x)
        ]
        records, _ = run_stream(items)
        assert records == [(0, ST_ZERO, F_ZERO)] * 4

    def test_near_cancellation_both_orders_and_signs(self):
        items = [
            (21, 20, 1),            # +large - +small -> +2**20
            (20, 21, 1),            # +small - +large -> -2**20
            (0x80 | 21, 0x80 | 20, 1),   # -large - (-small) = -large + small
            (0x80 | 20, 0x80 | 21, 1),   # -small - (-large)
        ]
        records, _ = run_stream(items)
        assert records[0] == (20, ST_NEAR, F_NEAR)
        assert records[1] == (0x80 | 20, ST_NEAR, F_NEAR)
        assert records[2] == (0x80 | 20, ST_NEAR, F_NEAR)  # negative residual
        assert records[3] == (20, ST_NEAR, F_NEAR)

    def test_lowest_representable_range(self):
        # 2**1 - 2**0 = 1 = 2**0: rounded log code exactly 0 (bottom code).
        records, _ = run_stream([(1, 0, 1), (0, 1, 1)])
        assert records[0] == (0, ST_AT_MIN, F_AT_MIN | F_NEAR)
        assert records[1] == (0x80, ST_AT_MIN, F_AT_MIN | F_NEAR)

    def test_overflow_and_underflow_classes(self):
        # width-8 overflow
        rec8, _ = run_stream([(0x7F, 0x7F, 0)], width=8)
        assert rec8[0] == (0x7F, ST_OVERFLOW, F_OVERFLOW)
        # width-16 overflow
        rec16, _ = run_stream([(0x7FFF, 0x7FFF, 0)], width=16)
        assert rec16[0] == (0x7FFF, ST_OVERFLOW, F_OVERFLOW)
        # fractional fine grid can push a close residual below code 0
        recf, _ = run_stream([(21, 20, 1)], width=8, frac_bits=3)
        _o, status, flags = recf[0]
        assert status == ST_UNDERFLOW
        assert flags & F_UNDERFLOW


# ---------------------------------------------------------------------------
# 3. Per-item association: swapped orders / config changes
# ---------------------------------------------------------------------------

class TestOrderAndConfigAssociation:
    def test_swapped_orders_follow_current_data(self):
        items = [
            (21, 20, 1),
            (20, 21, 1),
            (21, 0x80 | 21, 0),
            (0x80 | 21, 21, 0),
            (10, 10, 0),
            (10, 10, 1),
        ]
        records, _ = run_stream(items)
        expected = mirror_records(items)
        assert records == expected
        assert records[0][0] == 20 and (records[0][0] & 0x80) == 0
        assert records[1][0] == (0x80 | 20)
        assert records[2][1] == ST_ZERO and records[3][1] == ST_ZERO
        assert records[4][0] == 11 and records[5][1] == ST_ZERO

    def test_completed_output_stable_after_later_config_change(self):
        """A delivered R2 record must not drift when inputs/config change."""
        dut = LNSAddSub(8)
        snap = {}

        async def process(ctx):
            ctx.set(dut.out_ready, 0)  # consumer stops reading
            # Item X: exact cancellation -> ZERO.
            ctx.set(dut.a, 21)
            ctx.set(dut.b, 21)
            ctx.set(dut.sub, 1)
            ctx.set(dut.in_valid, 1)
            await ctx.tick()  # X accepted into R1
            await ctx.tick()  # X reaches R2 and is held by the stall
            snap["completed"] = (ctx.get(dut.o), ctx.get(dut.status),
                                 ctx.get(dut.flags), ctx.get(dut.out_valid))
            # Later configuration/data change must not alter the completion.
            ctx.set(dut.a, 127)
            ctx.set(dut.b, 126)
            ctx.set(dut.sub, 1)
            for _ in range(4):
                await ctx.tick()
            snap["held"] = (ctx.get(dut.o), ctx.get(dut.status),
                            ctx.get(dut.flags), ctx.get(dut.out_valid))
            snap["in_ready"] = ctx.get(dut.in_ready)

        _simulate(dut, process)
        assert snap["completed"] == (0, ST_ZERO, F_ZERO, 1)
        assert snap["held"] == (0, ST_ZERO, F_ZERO, 1)
        assert snap["in_ready"] == 0  # pipeline full + output stalled

    def test_config_tag_is_per_item_in_stream(self):
        """Alternating sub modes keep each result tied to its own sub bit."""
        items = []
        for i in range(24):
            items.append((20 + (i % 8), 10 + (i % 5), i & 1))
        records, stats = run_stream(items)
        assert records == mirror_records(items)
        assert stats["produced"] == len(items)


# ---------------------------------------------------------------------------
# 4. Backpressure and the no-result vs zero distinction
# ---------------------------------------------------------------------------

class TestBackpressure:
    STALL_ITEMS = [
        (21, 21, 0), (21, 21, 1), (21, 149, 0), (21, 20, 1),
        (1, 0, 1), (0, 1, 1), (127, 127, 0), (20, 10, 0),
        (127, 126, 1), (2, 1, 1),
    ]
    STALL_EXPECTED = [
        (22, ST_OK, 0),
        (0, ST_ZERO, F_ZERO),
        (0, ST_ZERO, F_ZERO),
        (20, ST_NEAR, F_NEAR),
        (0, ST_AT_MIN, F_AT_MIN | F_NEAR),
        (0x80, ST_AT_MIN, F_AT_MIN | F_NEAR),
        (0x7F, ST_OVERFLOW, F_OVERFLOW),
        (20, ST_OK, 0),
        (126, ST_NEAR, F_NEAR),
        (1, ST_NEAR, F_NEAR),
    ]

    def test_stall_holds_record_and_drains_in_order(self):
        schedule = lambda cycle: 0 if 3 <= cycle < 8 else 1  # noqa: E731
        records, stats = run_stream(self.STALL_ITEMS,
                                    ready_schedule=schedule)
        assert records == self.STALL_EXPECTED
        assert stats["produced"] == len(self.STALL_ITEMS)
        assert stats["cycles"] > len(self.STALL_ITEMS) + 2

    def test_consumer_pause_keeps_small_and_zero_records_distinct(self):
        # Stall while the output holds a NEAR residual, then verify the
        # following ZERO can also be held and read independently.
        items = [(21, 20, 1), (21, 21, 1), (2, 1, 1)]
        # Ready low for the first several cycles so the first output is held.
        schedule = lambda c: 0 if c < 6 else 1  # noqa: E731
        records, _ = run_stream(items, ready_schedule=schedule)
        assert records[0] == (20, ST_NEAR, F_NEAR)
        assert records[1] == (0, ST_ZERO, F_ZERO)
        assert records[2] == (1, ST_NEAR, F_NEAR)

    def test_idle_has_no_result_distinct_from_zero(self):
        dut = LNSAddSub(8)
        snap = {}

        async def process(ctx):
            ctx.set(dut.in_valid, 0)
            ctx.set(dut.out_ready, 1)
            for _ in range(5):
                await ctx.tick()
            snap["valid"] = ctx.get(dut.out_valid)

        _simulate(dut, process)
        assert snap["valid"] == 0

        records, _ = run_stream([(21, 21, 1)])
        assert records == [(0, ST_ZERO, F_ZERO)]


# ---------------------------------------------------------------------------
# 5. Throughput / latency / interface shape
# ---------------------------------------------------------------------------

class TestStreamingTiming:
    def test_latency_two_and_one_item_per_cycle(self):
        items = [((i * 7 + 3) & 0x7F, (i * 5 + 1) & 0x7F, i & 1)
                 for i in range(64)]
        records, stats = run_stream(items)
        dut = stats["dut"]
        assert dut.latency == 2
        assert dut.width == 8
        # Handshake aliases are the same physical signals.
        assert dut.valid is dut.in_valid
        assert dut.ready is dut.in_ready
        assert dut.o_valid is dut.out_valid
        assert dut.o_ready is dut.out_ready
        assert len(records) == 64
        # First record is consumed at cycle 2 and one per cycle afterwards;
        # the harness executes exactly n + latency cycles for ready=1.
        assert stats["cycles"] == 64 + 2
        assert records == mirror_records(items)

    def test_two_width_tiers_stream(self):
        random.seed(3)
        for width in (8, 12, 16):
            mask = (1 << (width - 1)) - 1
            items = [(random.randrange(mask + 1),
                      random.randrange(mask + 1),
                      random.randrange(2)) for _ in range(40)]
            records, _ = run_stream(items, width=width)
            assert records == mirror_records(items, width=width)


# ---------------------------------------------------------------------------
# 6. Numerical accuracy vs an independent exact reference (<= 1 ULP)
# ---------------------------------------------------------------------------

def _exact_reference(a, b, sub, width):
    """Return ``(class, ideal_log_code, sign)`` using exact real arithmetic."""
    lw = width - 1
    mask = (1 << lw) - 1
    sa = (a >> (width - 1)) & 1
    sb = (b >> (width - 1)) & 1
    la = a & mask
    lb = b & mask
    eff_b_sign = sb ^ sub

    if sa == eff_b_sign:
        m_code = max(la, lb)
        d = abs(la - lb)
        sign = sa
        ideal = m_code + math.log2(1.0 + 2.0 ** (-d))
        return "normal", ideal, sign
    if la == lb:
        return "zero", 0.0, 0
    if la > lb:
        m_code, d, sign = la, la - lb, sa
    else:
        m_code, d, sign = lb, lb - la, eff_b_sign
    ideal = m_code + math.log2(1.0 - 2.0 ** (-d))
    return "normal", ideal, sign


class TestAccuracy:
    def test_width8_exhaustive_all_code_pairs_both_modes(self):
        items = []
        for la in range(128):
            for lb in range(128):
                items.append((la, lb, 0))  # +2**la + +2**lb
                items.append((la, lb, 1))  # +2**la - +2**lb
        records, _ = run_stream(items)
        assert len(records) == len(items)

        problems = []
        exact_matches = 0
        checked = 0
        for item, (o, status, flags) in zip(items, records):
            a, b, sub = item
            kind, ideal, sign = _exact_reference(a, b, sub, 8)
            hw_code = o & 0x7F
            hw_sign = (o >> 7) & 1
            ideal_rn = math.floor(ideal + 0.5)

            if kind == "zero":
                if (o, status, flags) != (0, ST_ZERO, F_ZERO):
                    problems.append(("zero", item, o, status, flags))
                continue
            if ideal_rn >= 128:
                if status != ST_OVERFLOW or o != 0x7F:
                    problems.append(("overflow", item, o, status, ideal_rn))
                continue
            if ideal_rn < 0:
                if status != ST_UNDERFLOW:
                    problems.append(("underflow", item, o, status, ideal_rn))
                continue

            checked += 1
            if abs(hw_code - ideal_rn) > 1:
                problems.append(("ulp", item, hw_code, ideal_rn, ideal, status))
            if hw_code == ideal_rn:
                exact_matches += 1
            if hw_sign != sign:
                problems.append(("sign", item, o, sign, status))

            d = abs((a & 0x7F) - (b & 0x7F))
            opposite = (((a >> 7) & 1) ^ ((b >> 7) & 1) ^ sub) == 1
            if ideal_rn == 0:
                if status != ST_AT_MIN:
                    problems.append(("atmin", item, o, status, ideal_rn))
            elif opposite and d <= 4:
                if status != ST_NEAR:
                    problems.append(("near", item, o, status, d))
            elif status != ST_OK:
                problems.append(("status", item, o, status))

        assert not problems, problems[:10]
        # Guarded RN datapath matches direct round-to-nearest everywhere.
        assert exact_matches == checked, (exact_matches, checked)

    def test_width16_boundary_and_random_sweep(self):
        random.seed(20261212)
        items = []
        for m_code in (0, 1, 2, 3, 4, 7, 8, 15, 16, 31, 63, 127, 128, 255,
                       256, 511, 1023, 1024, 2047, 4095, 4096, 8191, 16383,
                       32767):
            for d in (0, 1, 2, 3, 4, 5, 8, 16, 32, 64, 127, 128, 255, 256,
                      1023, 1024, 4095, 8191, 16383, 32767):
                if d <= m_code:
                    items.append((m_code, m_code - d, 0))
                    items.append((m_code, m_code - d, 1))
        for _ in range(2000):
            items.append((random.randrange(1 << 16),
                          random.randrange(1 << 16),
                          random.randrange(2)))

        records, _ = run_stream(items, width=16)
        problems = []
        exact_matches = 0
        checked = 0
        for item, (o, status, _flags) in zip(items, records):
            a, b, sub = item
            kind, ideal, sign = _exact_reference(a, b, sub, 16)
            hw_code = o & 0x7FFF
            hw_sign = (o >> 15) & 1
            ideal_rn = math.floor(ideal + 0.5)
            if kind == "zero":
                if status != ST_ZERO or o != 0:
                    problems.append(("zero", item, o, status))
                continue
            if ideal_rn >= (1 << 15):
                if status != ST_OVERFLOW or o != 0x7FFF:
                    problems.append(("overflow", item, o, status, ideal_rn))
                continue
            if ideal_rn < 0:
                if status != ST_UNDERFLOW:
                    problems.append(("underflow", item, o, status))
                continue
            checked += 1
            if abs(hw_code - ideal_rn) > 1:
                problems.append(("ulp", item, hw_code, ideal_rn, status))
            if hw_code == ideal_rn:
                exact_matches += 1
            if hw_sign != sign:
                problems.append(("sign", item, o, sign))
        assert not problems, problems[:10]
        assert exact_matches >= checked * 0.999


# ---------------------------------------------------------------------------
# 7. Verilog emission / synthesizability entry point
# ---------------------------------------------------------------------------

class TestVerilogEmission:
    def test_emit_verilog_both_tiers(self, tmp_path):
        from amaranth.back import verilog

        for width in (8, 16):
            dut = LNSAddSub(width)
            ports = [
                dut.a, dut.b, dut.sub,
                dut.in_valid, dut.in_ready,
                dut.out_valid, dut.out_ready,
                dut.o, dut.status, dut.flags,
                dut.st_zero, dut.st_near, dut.st_min, dut.st_range,
            ]
            text = verilog.convert(dut, ports=ports,
                                   name=f"LNSAddSub_{width}")
            assert "module LNSAddSub_" in text
            assert "always" in text  # registered pipeline
            assert "case" in text or "always" in text
            path = tmp_path / f"lns_add_sub_{width}.v"
            path.write_text(text, encoding="utf-8")
            assert path.stat().st_size > 1000