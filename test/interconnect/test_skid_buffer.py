#
# This file is part of LiteX.
#
# SPDX-License-Identifier: BSD-2-Clause

import unittest
import random

from migen import *

from litex.gen import *

from litex.soc.interconnect import stream


LAYOUT = [("data", 32), ("be", 4)]


def _run(dut, inputs, ready_pattern=None, observe=None, seed=1, qualifier="be"):
    """Drive sink beats and drain the source; return the beats observed at the source."""
    prng    = random.Random(seed)
    results = []
    driven  = [False]

    def producer():
        for data, qualifier_value in inputs:
            yield dut.sink.valid.eq(1)
            yield dut.sink.data.eq(data)
            if qualifier is not None:
                yield getattr(dut.sink, qualifier).eq(qualifier_value)
            yield
            while not (yield dut.sink.ready):
                yield
            yield dut.sink.valid.eq(0)
        driven[0] = True

    def consumer():
        for step in range(20000):
            if ready_pattern is not None:
                ready = ready_pattern[min(step, len(ready_pattern) - 1)]
            else:
                ready = prng.randrange(2)
            yield dut.source.ready.eq(ready)
            yield
            if observe is not None:
                observe(step)
            if (yield dut.source.valid) and (yield dut.source.ready):
                item = (yield dut.source.data)
                if qualifier is not None:
                    item = (item, (yield getattr(dut.source, qualifier)))
                results.append(item)
                if len(results) == len(inputs):
                    return
        raise AssertionError("SkidBuffer did not drain")

    run_simulation(dut, [producer(), consumer()])
    assert driven[0]
    return results


class TestSkidBufferDataPath(unittest.TestCase):
    def test_partial_masks_survive_backpressure_without_adjacent_writes(self):
        # Every byte lane carries a distinct value: a wrongly enabled adjacent lane would show up
        # as a changed beat at the source even though the byte qualifier was partial/sparse.
        data   = 0x44332211
        masks  = [0b0001, 0b0010, 0b0100, 0b1000, 0b0110, 0b1001, 0b1010, 0b0011, 0b1100, 0b0000]
        inputs = [(data, mask) for mask in masks]
        # Long initial stall so the buffer fills while the first beats are already presented.
        ready  = [0] * 12 + [1, 0, 0, 1, 1, 0, 1]
        dut    = stream.SkidBuffer(LAYOUT)
        result = _run(dut, inputs, ready_pattern=ready)
        self.assertEqual(result, inputs)

    def test_output_beat_is_stable_while_stalled(self):
        dut    = stream.SkidBuffer(LAYOUT)
        inputs = [(0xDEADBEEF, 0b0010), (0xCAFEBABE, 0b1000)]
        seen   = []

        def observe(step):
            if (yield dut.source.valid):
                seen.append(((yield dut.source.data), (yield dut.source.be)))

        _run(dut, inputs, ready_pattern=[0] * 20 + [1] * 4, observe=observe)
        # The first beat must read identically on every stalled cycle before it is accepted.
        self.assertTrue(all(item == inputs[0] for item in seen[:-2]))

    def test_ordering_and_ownership_under_random_stalls(self):
        prng   = random.Random(7)
        inputs = [(prng.getrandbits(32), prng.getrandbits(4)) for _ in range(64)]
        dut    = stream.SkidBuffer(LAYOUT)
        result = _run(dut, inputs, seed=11)
        self.assertEqual(result, inputs)

    def test_keep_qualifier_behaves_like_be(self):
        layout = [("data", 16), ("keep", 2)]
        inputs = [(0x6677, 0b10), (0x8899, 0b01), (0xABCD, 0b11)]
        dut    = stream.SkidBuffer(layout)
        result = _run(dut, inputs, qualifier="keep")
        self.assertEqual(result, inputs)

    def test_aligned_continuous_flow_keeps_one_beat_per_cycle(self):
        n   = 16
        dut    = stream.SkidBuffer(LAYOUT)
        result   = []
        cycles   = []

        def producer():
            for i in range(n):
                yield dut.sink.valid.eq(1)
                yield dut.sink.data.eq(0x10 + i)
                yield dut.sink.be.eq(0b1111)
                yield
                while not (yield dut.sink.ready):
                    yield
            yield dut.sink.valid.eq(0)

        def consumer():
            yield dut.source.ready.eq(1)
            for cycle in range(100):
                yield
                if (yield dut.source.valid) and (yield dut.source.ready):
                    result.append(((yield dut.source.data), (yield dut.source.be)))
                    cycles.append(cycle)
                    if len(result) == n:
                        return
            raise AssertionError("drain failed")

        run_simulation(dut, [producer(), consumer()])
        self.assertEqual(result, [(0x10 + i, 0b1111) for i in range(n)])
        # After the first beat, consecutive source handshakes are exactly one cycle apart.
        gaps = [b - a for a, b in zip(cycles, cycles[1:])]
        self.assertTrue(all(gap == 1 for gap in gaps))


class TestSkidBufferObservation(unittest.TestCase):
    def test_level_full_empty_and_counters(self):
        inputs = [(0x11223344, m) for m in (0b1111, 0b0001, 0b0011, 0b1000)]
        dut     = stream.SkidBuffer(LAYOUT)
        samples = []
        final   = {}

        def producer():
            for data, be in inputs:
                yield dut.sink.valid.eq(1)
                yield dut.sink.data.eq(data)
                yield dut.sink.be.eq(be)
                yield
                while not (yield dut.sink.ready):
                    yield
                yield dut.sink.valid.eq(0)

        def consumer():
            yield dut.source.ready.eq(0)
            for _ in range(10):
                yield
                samples.append(((yield dut.level), (yield dut.full), (yield dut.empty)))
            yield dut.source.ready.eq(1)
            drained = 0
            idle = 0
            for _ in range(120):
                yield
                samples.append(((yield dut.level), (yield dut.full), (yield dut.empty)))
                if (yield dut.source.valid) and (yield dut.source.ready):
                    drained += 1
                    idle = 0
                    if drained == len(inputs):
                        idle = 1
                elif idle:
                    idle += 1
                    if idle > 2:
                        final["accepted"] = yield dut.accepted
                        final["drained"]  = yield dut.drained
                        final["bytes"]    = yield dut.bytes
                        final["overflow"] = yield dut.overflow
                        return
            raise AssertionError("drain failed")

        run_simulation(dut, [producer(), consumer()])
        self.assertLessEqual(max(level for level, _, _ in samples), 2)
        for level, full, empty in samples:
            self.assertEqual(full,  level == 2)
            self.assertEqual(empty, level == 0)
        self.assertEqual(final["accepted"], len(inputs))
        self.assertEqual(final["drained"], len(inputs))
        self.assertEqual(final["bytes"], sum(bin(m).count("1") for _, m in inputs))
        self.assertEqual(final["overflow"], 0)

    def test_level_reads_back_within_two_cycles(self):
        dut   = stream.SkidBuffer(LAYOUT)
        probe = []

        def driver():
            yield dut.source.ready.eq(0)
            yield dut.sink.valid.eq(1)
            yield dut.sink.data.eq(0x1)
            yield dut.sink.be.eq(0b1111)
            yield  # request presented (cycle 1)
            yield  # accepted into output at the edge (cycle 2)
            probe.append((yield dut.level))
            yield dut.sink.data.eq(0x2)
            yield  # second beat parks in the skid register (cycle 3)
            yield  # level reflects the second occupancy (cycle 4)
            probe.append((yield dut.level))
            yield dut.sink.valid.eq(0)

        run_simulation(dut, [driver()])
        # The occupancy is registered; the second entry is readable within two sample cycles.
        self.assertEqual(probe, [1, 2])

    def test_backpressure_at_capacity_does_not_flag_overflow(self):
        dut    = stream.SkidBuffer(LAYOUT)
        events = {}

        def driver():
            yield dut.source.ready.eq(0)
            # Fill both entries, then keep presenting while ready stays low: this is normal
            # back-pressure, the producer waits, no data is lost and no overflow is reported.
            for data in (0x1, 0x2, 0x3):
                yield dut.sink.valid.eq(1)
                yield dut.sink.data.eq(data)
                yield dut.sink.be.eq(0b1111)
                yield
            for _ in range(4):
                yield
            yield dut.sink.valid.eq(0)
            for _ in range(2):
                yield
            events["overflow_while_full"] = yield dut.overflow
            # Drain the two buffered beats; observation never blocked the main channel handshake.
            yield dut.source.ready.eq(1)
            for _ in range(8):
                yield
            events["accepted"] = yield dut.accepted
            events["drained"]  = yield dut.drained
            events["overflow"] = yield dut.overflow

        run_simulation(dut, [driver()])
        self.assertEqual(events["overflow_while_full"], 0)
        self.assertEqual(events["overflow"], 0)
        self.assertEqual(events["accepted"], 2)
        self.assertEqual(events["drained"], 2)

    def test_overflow_input_latches_without_touching_the_data_path(self):
        dut = stream.SkidBuffer(LAYOUT)
        observed = {}

        def driver():
            yield dut.source.ready.eq(1)
            # An observation overflow pulse only sets the sticky flag; the handshake and the
            # byte/beat counters for the single beat moving through are unaffected.
            yield dut.sink.valid.eq(1)
            yield dut.sink.data.eq(0x1)
            yield dut.sink.be.eq(0b0001)
            yield dut.overflow_in.eq(1)
            yield
            yield dut.sink.valid.eq(0)
            yield dut.overflow_in.eq(0)
            for _ in range(4):
                yield
            observed["overflow"] = yield dut.overflow
            observed["accepted"] = yield dut.accepted
            observed["drained"]  = yield dut.drained
            observed["bytes"]    = yield dut.bytes

        run_simulation(dut, [driver()])
        self.assertEqual(observed, {"overflow": 1, "accepted": 1, "drained": 1, "bytes": 1})

    def test_identical_and_adjacent_beats_count_independently(self):
        dut    = stream.SkidBuffer(LAYOUT)
        inputs = [(0x0, 0b1111)] * 5
        result = _run(dut, inputs, ready_pattern=[0, 0, 1, 1, 0, 1])
        self.assertEqual(len(result), 5)

    def test_observation_counters_reset(self):
        dut = stream.SkidBuffer(LAYOUT)
        values = {}

        def driver():
            yield dut.source.ready.eq(1)
            yield dut.sink.valid.eq(1)
            yield dut.sink.data.eq(0x55)
            yield dut.sink.be.eq(0b0011)
            for _ in range(4):
                yield
            yield dut.sink.valid.eq(0)
            for _ in range(4):
                yield
            yield dut.reset_obs.eq(1)
            yield
            yield dut.reset_obs.eq(0)
            yield
            values["accepted"] = yield dut.accepted
            values["drained"]  = yield dut.drained
            values["bytes"]    = yield dut.bytes
            values["overflow"] = yield dut.overflow

        run_simulation(dut, [driver()])
        self.assertEqual(values, {"accepted": 0, "drained": 0, "bytes": 0, "overflow": 0})

    def test_unqualified_layout_has_zero_byte_increment(self):
        # A single simulation run both drains the beats and reads the counters back.
        dut    = stream.SkidBuffer([("data", 8)])
        final = {}

        def producer():
            for i in range(4):
                yield dut.sink.valid.eq(1)
                yield dut.sink.data.eq(i)
                yield
                while not (yield dut.sink.ready):
                    yield
                yield dut.sink.valid.eq(0)

        def consumer():
            yield dut.source.ready.eq(1)
            got = 0
            for _ in range(100):
                yield
                if (yield dut.source.valid) and (yield dut.source.ready):
                    got += 1
                    if got == 4:
                        final["bytes"]    = yield dut.bytes
                        final["accepted"] = yield dut.accepted
                        return
            raise AssertionError("drain failed")

        run_simulation(dut, [producer(), consumer()])
        self.assertEqual(final, {"bytes": 0, "accepted": 4})


class TestSkidBufferSynthesis(unittest.TestCase):
    def test_verilog_generation(self):
        from litex.gen.fhdl import verilog
        for layout in ([("data", 32), ("be", 4)], [("data", 8)]):
            with self.subTest(layout=layout):
                dut = stream.SkidBuffer(layout)
                dut.clock_domains.cd_sys = ClockDomain("sys")
                verilog.convert(dut, ios=set(dut.sink.flatten() + dut.source.flatten()))


if __name__ == "__main__":
    unittest.main()
