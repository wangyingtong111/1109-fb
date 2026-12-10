import unittest

from amaranth import *
from amaranth.sim import *

from ..gateware.shift import ShiftUnit


class ShiftUnitHarness:
    def __init__(self, width=16, tag_width=4, max_cycles=2000):
        self.width      = width
        self.tag_width  = tag_width
        self.max_cycles = max_cycles
        self.dut        = ShiftUnit(width=width, tag_width=tag_width)
        self.queue      = []
        self.stall_from = None
        self.stall_to   = None
        self.outputs    = []
        self.events     = []
        self.accepts    = []
        self.drain_cycles = []
        self.cycle      = 0
        self.expected   = 0

    def reference(self, data, shamt, direction):
        amount = min(shamt, self.width)
        if direction == ShiftUnit.Dir.L:
            return (data << amount) & ((1 << self.width) - 1)
        return data >> amount

    def schedule(self, jobs):
        self.queue.extend(jobs)
        self.expected += len(jobs)

    def run(self):
        dut = self.dut
        sim = Simulator(dut)
        sim.add_clock(1e-6)

        def driver():
            yield dut.i_valid.eq(0)
            yield
            while self.cycle < self.max_cycles:
                if not self.queue:
                    yield
                    continue
                data, shamt, direction, tag = self.queue[0]
                yield dut.i_data.eq(data)
                yield dut.i_shamt.eq(shamt)
                yield dut.i_dir.eq(direction)
                yield dut.i_tag.eq(tag)
                yield dut.i_valid.eq(1)
                yield
                while not (yield dut.o_ready):
                    yield
                self.accepts.append(self.cycle)
                self.queue.pop(0)
                yield dut.i_valid.eq(0)

        def consumer():
            yield dut.i_ready.eq(0)
            yield
            while self.cycle < self.max_cycles:
                stalled = (self.stall_from is not None and
                           self.stall_from <= self.cycle < self.stall_to)
                yield dut.i_ready.eq(0 if stalled else 1)
                if not stalled and (yield dut.o_valid):
                    self.outputs.append((
                        (yield dut.o_data),
                        (yield dut.o_tag),
                    ))
                    self.drain_cycles.append(self.cycle)
                yield

        def monitor():
            yield
            while self.cycle < self.max_cycles:
                if (yield dut.o_progress):
                    self.events.append(("progress", self.cycle))
                if (yield dut.o_done):
                    self.events.append(("done", self.cycle))
                yield

        def ticker():
            yield
            for _ in range(self.max_cycles):
                self.cycle += 1
                yield

        sim.add_sync_process(driver)
        sim.add_sync_process(consumer)
        sim.add_sync_process(monitor)
        sim.add_sync_process(ticker)
        sim.run()
        return self


class ShiftUnitTestCase(unittest.TestCase):
    def _job(self, data, shamt, direction=ShiftUnit.Dir.L, tag=0):
        return (data, shamt, direction, tag)

    def test_zero_normal_and_oversized_distances(self):
        for width in (4, 8, 16):
            harness = ShiftUnitHarness(width=width)
            cases = [
                (0xA5, 0,             ShiftUnit.Dir.L, 1),
                (0xA5, 1,             ShiftUnit.Dir.L, 2),
                (0xA5, width - 1,     ShiftUnit.Dir.L, 3),
                (0xA5, width,         ShiftUnit.Dir.L, 4),
                (0xA5, width + 7,     ShiftUnit.Dir.L, 5),
                (0xA5, 0,             ShiftUnit.Dir.R, 6),
                (0xA5, 1,             ShiftUnit.Dir.R, 7),
                (0xA5, width - 1,     ShiftUnit.Dir.R, 8),
                (0xA5, width,         ShiftUnit.Dir.R, 9),
                (0xA5, 2 * width + 3, ShiftUnit.Dir.R, 10),
            ]
            mask = (1 << width) - 1
            harness.schedule([
                (data & mask, shamt, direction, tag)
                for data, shamt, direction, tag in cases
            ])
            harness.run()

            self.assertEqual(len(harness.outputs), len(cases))
            for (data, shamt, direction, tag), (result, out_tag) in zip(
                    cases, harness.outputs):
                expected = harness.reference(data & mask, shamt, direction)
                self.assertEqual(result, expected,
                    msg=f"width={width} data={data:x} shamt={shamt} dir={direction}")
                self.assertEqual(out_tag, tag)

    def test_progress_and_done_pulses_match_clamped_distance(self):
        harness = ShiftUnitHarness(width=16)
        jobs = [
            self._job(0x1234, 0,  tag=1),
            self._job(0x1234, 1,  tag=2),
            self._job(0x1234, 5,  tag=3),
            self._job(0x1234, 16, tag=4),
            self._job(0x1234, 31, tag=5),
        ]
        harness.schedule(jobs)
        harness.run()

        progress = [cycle for kind, cycle in harness.events if kind == "progress"]
        done     = [cycle for kind, cycle in harness.events if kind == "done"]
        self.assertEqual(len(done), len(jobs))
        self.assertEqual(len(progress), 0 + 1 + 5 + 16 + 16)

        cursor = 0
        for index, (data, shamt, direction, tag) in enumerate(jobs):
            count      = min(shamt, 16)
            own        = progress[cursor:cursor + count]
            cursor    += count
            done_cycle = done[index]
            self.assertEqual(len(set(own)), count)
            self.assertTrue(all(cycle < done_cycle for cycle in own))

    def test_backpressure_holds_result_and_identity_without_replay(self):
        harness = ShiftUnitHarness(width=16)
        harness.schedule([
            self._job(0xABCD, 3, ShiftUnit.Dir.L, tag=7),
            self._job(0x0F0F, 4, ShiftUnit.Dir.R, tag=9),
        ])
        # Pause the consumer for a long window while work is in flight. The
        # pipeline must hold both jobs in its fixed registers, preserve their
        # results and tags, and only drain them in order after the pause ends.
        harness.stall_from = 4
        harness.stall_to   = 40
        harness.run()

        done_cycles     = [cycle for kind, cycle in harness.events
                           if kind == "done"]
        progress_cycles = [cycle for kind, cycle in harness.events
                           if kind == "progress"]

        # Exactly one completion per job, never replayed before or after the
        # stall, and each distinct cycle.
        self.assertEqual(len(done_cycles), 2)
        self.assertEqual(len(set(done_cycles)), 2)
        # Each job keeps its exact number of shifts; a long-distance request
        # during the pause cannot restart already completed work.
        self.assertEqual(len(progress_cycles), 3 + 4)
        self.assertEqual(len(set(progress_cycles)), 3 + 4)

        # No result is consumed while the consumer is paused.
        self.assertTrue(all(cycle >= harness.stall_to
                            for cycle in harness.drain_cycles))

        # Order, value and identity are preserved end to end.
        self.assertEqual(harness.outputs[0],
            (harness.reference(0xABCD, 3, ShiftUnit.Dir.L), 7))
        self.assertEqual(harness.outputs[1],
            (harness.reference(0x0F0F, 4, ShiftUnit.Dir.R), 9))

    def test_zero_distance_accepts_one_per_cycle(self):
        harness = ShiftUnitHarness(width=16)
        jobs = [self._job(0x1000 + i, 0, ShiftUnit.Dir.L, tag=i & 0xF)
                for i in range(8)]
        harness.schedule(jobs)
        harness.run()

        self.assertEqual(len(harness.accepts), len(jobs))
        gaps = [b - a for a, b in zip(harness.accepts, harness.accepts[1:])]
        self.assertEqual(gaps, [1] * (len(jobs) - 1))
        self.assertEqual([data for data, _ in harness.outputs],
                         [0x1000 + i for i in range(8)])

    def test_short_distance_keeps_baseline_throughput_and_latency_bound(self):
        harness = ShiftUnitHarness(width=16)
        jobs = [self._job(0x8001, 1, ShiftUnit.Dir.L, tag=i & 0xF)
                for i in range(8)]
        harness.schedule(jobs)
        harness.run()

        self.assertEqual(len(harness.accepts), len(jobs))
        # The serial engine occupies at most two cycles per distance-1 job, so
        # acceptance never stalls longer than the original serial shift path.
        gaps = [b - a for a, b in zip(harness.accepts, harness.accepts[1:])]
        self.assertTrue(all(gap <= 3 for gap in gaps))

        done_cycles = [cycle for kind, cycle in harness.events if kind == "done"]
        self.assertEqual(len(done_cycles), len(jobs))
        # The original serial path needs a load cycle, one shift and a
        # completion for a distance-1 job; the added skid/output stages add no
        # more than two clocks on top of that, and the first job meets the tight
        # bound because no pipeline bubble precedes it.
        self.assertTrue(all(done - accept <= 5
                            for done, accept in zip(done_cycles, harness.accepts)))
        self.assertLessEqual(done_cycles[0] - harness.accepts[0], 4)
        for result, tag in harness.outputs:
            self.assertEqual(result, (0x8001 << 1) & 0xFFFF)

    def test_oversized_distance_has_no_proportional_wait(self):
        harness = ShiftUnitHarness(width=16)
        harness.schedule([
            self._job(0xDEAD, 16,   tag=1),
            self._job(0xBEEF, 1000, tag=2),
        ])
        harness.run()

        done_cycles = [cycle for kind, cycle in harness.events if kind == "done"]
        progress    = [cycle for kind, cycle in harness.events if kind == "progress"]
        self.assertEqual(len(progress), 16 * 2)
        # Both jobs take exactly the clamped 16 shifts regardless of the
        # 1000-vs-16 excess distance, so their completion spacing is identical.
        self.assertEqual(done_cycles[1] - done_cycles[0], 18)
        self.assertEqual(harness.outputs[0][0], 0)
        self.assertEqual(harness.outputs[1][0], 0)

    def test_next_job_starts_only_after_handshake(self):
        harness = ShiftUnitHarness(width=8)
        harness.schedule([
            self._job(0x55, 2, ShiftUnit.Dir.L, tag=1),
            self._job(0x33, 3, ShiftUnit.Dir.R, tag=2),
        ])
        harness.run()

        self.assertEqual([tag for _, tag in harness.outputs], [1, 2])
        self.assertEqual(harness.outputs[0][0],
            harness.reference(0x55, 2, ShiftUnit.Dir.L))
        self.assertEqual(harness.outputs[1][0],
            harness.reference(0x33, 3, ShiftUnit.Dir.R))


if __name__ == "__main__":
    unittest.main()
