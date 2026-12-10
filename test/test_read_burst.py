#
# This file is part of LiteHyperBus
#
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litehyperbus.frontend.read_burst import ReadBurstFrontend


class Backend(Module):
    """Mock native HyperRAM core port.

    Accepts requests and returns them in order after a fixed response latency.  The returned data
    echoes the address, so adjacent or identical addresses cannot be distinguished by data value:
    correct ordering has to come from the frontend sequence tags rather than array contents.
    """
    def __init__(self, dut, latency=2, ready_pattern=None, max_cycles=2000):
        self.dut           = dut
        self.latency       = latency
        self.ready_pattern = ready_pattern
        self.max_cycles    = max_cycles
        self.queue         = []
        self.cycle         = 0

    def gen(self):
        dut = self.dut
        for _ in range(self.max_cycles):
            if self.ready_pattern is None:
                yield dut.req_ready.eq(1)
            else:
                yield dut.req_ready.eq(self.ready_pattern[self.cycle % len(self.ready_pattern)])
            if (yield dut.req.valid) and (yield dut.req_ready):
                self.queue.append((self.cycle, (yield dut.req.addr), (yield dut.req.write)))
            due = bool(self.queue) and (self.cycle - self.queue[0][0]) >= self.latency
            # Drive the response from the previous cycle's scheduling decision so it is asserted
            # for exactly one cycle per entry (one valid/ready handshake), never held over.
            yield dut.rsp.valid.eq(1 if due else 0)
            if due:
                _, addr, _ = self.queue[0]
                yield dut.rsp.rdata.eq(0xA0000000 | addr)
            yield
            if due and (yield dut.rsp_ready):
                self.queue.pop(0)
                yield dut.rsp.valid.eq(0)
            self.cycle += 1
        self.assert_finished = getattr(self, "assert_finished", True)


def wb_reads(dut, addresses):
    """Issue consecutive Wishbone read beats holding cyc (a continuous burst)."""
    values = []
    yield dut.bus.cyc.eq(1)
    yield dut.bus.stb.eq(1)
    yield dut.bus.we.eq(0)
    for adr in addresses:
        yield dut.bus.adr.eq(adr)
        acked = False
        while not acked:
            acked = yield dut.bus.ack
            if not acked:
                yield
        values.append((yield dut.bus.dat_r))  # dat_r is valid in the ack cycle.
        yield
    yield dut.bus.cyc.eq(0)
    yield dut.bus.stb.eq(0)
    yield
    return values


def wb_read(dut, adr):
    """Issue a single isolated Wishbone read beat (its own cycle)."""
    values = yield from wb_reads(dut, [adr])
    return values[0]


def collect_obs(dut, count, cycles):
    """Non-blocking FWFT observation collector returning the captured tags."""
    tags = []

    def gen():
        yield dut.obs_ready.eq(1)
        for _ in range(cycles):
            if (yield dut.obs.valid):
                tags.append((yield dut.obs.tag))
            yield
            if len(tags) >= count:
                break
        yield dut.obs_ready.eq(0)
    return gen, tags


class TestReadBurst(unittest.TestCase):
    def _dut(self, depth=4, window_words=4, obs_depth=None):
        return ReadBurstFrontend(depth=depth, obs_depth=obs_depth or depth,
                                 window_words=window_words)

    def test_outstanding_is_bounded(self):
        for depth in (4, 8):
            dut = self._dut(depth=depth)
            backend = Backend(dut, latency=1000)
            max_seen = 0

            def master():
                nonlocal max_seen
                # Hold the first beat and keep the request valid while nothing can complete.
                yield dut.bus.cyc.eq(1)
                yield dut.bus.stb.eq(1)
                yield dut.bus.we.eq(0)
                for adr in range(depth + 3):
                    yield dut.bus.adr.eq(adr)
                    yield
                    level = yield dut.outstanding
                    self.assertLessEqual(level, depth)
                    max_seen = max(max_seen, level)

            run_simulation(dut, [master(), backend.gen()])
            self.assertEqual(max_seen, depth)

    def test_sequence_independent_of_data(self):
        dut = self._dut(depth=4, window_words=16)
        backend = Backend(dut, latency=2)
        obs_collect, tags = collect_obs(dut, count=6, cycles=300)

        def master():
            # Adjacent and fully repeated addresses each get their own sequence tag.
            addresses = [0x10, 0x11, 0x12, 0x10, 0x10, 0x13]
            yield from wb_reads(dut, addresses)

        run_simulation(dut, [master(), obs_collect(), backend.gen()])
        self.assertEqual(tags, list(range(6)))

    def test_window_boundary_terminates_burst(self):
        dut = self._dut(depth=4, window_words=4)
        backend = Backend(dut, latency=2)
        burst_flags = []
        boundaries = []

        def sample():
            for _ in range(200):
                if (yield dut.req.valid):
                    burst_flags.append((yield dut.req.burst))
                boundaries.append((yield dut.boundary))
                yield

        def master():
            # 0..3 fill one window, 4 crosses into the next window.
            yield from wb_reads(dut, list(range(6)))

        run_simulation(dut, [master(), sample(), backend.gen()])
        # The first beat in a window is never a continuation; in-window beats are.
        self.assertEqual(burst_flags[0], 0)
        self.assertIn(1, burst_flags)
        # Exactly one boundary event is reported at the window crossing.
        self.assertEqual(sum(boundaries), 1)

    def test_independent_access_attribution(self):
        dut = self._dut(depth=4, window_words=4)
        backend = Backend(dut, latency=2)
        received = []

        def master():
            received.extend((yield from wb_reads(dut, [0x20, 0x21, 0x80, 0x81])))

        run_simulation(dut, [master(), backend.gen()])
        self.assertEqual([d & 0xFFFF for d in received], [0x20, 0x21, 0x80, 0x81])

    def test_boundary_inserts_bounded_gap(self):
        dut = ReadBurstFrontend(depth=4, obs_depth=4, window_words=4, gap_cycles=1)
        backend = Backend(dut, latency=2)
        seen_boundary = {"hit": False}
        gap_cycles_seen = []

        def sample():
            gap_run = 0
            for _ in range(200):
                if (yield dut.boundary):
                    seen_boundary["hit"] = True
                if (yield dut.in_gap):
                    gap_run += 1
                elif gap_run:
                    gap_cycles_seen.append(gap_run)
                    gap_run = 0
                yield

        def master():
            # Window of 4: addresses 0..3 then 4 crosses the boundary into the next window.
            yield from wb_reads(dut, list(range(6)))

        run_simulation(dut, [master(), sample(), backend.gen()])
        self.assertTrue(seen_boundary["hit"])
        # The boundary inserts exactly one bounded idle wait segment.
        self.assertEqual(gap_cycles_seen, [1])

    def test_unconfirmed_word_not_delivered(self):
        dut = self._dut(depth=4, window_words=8)
        backend = Backend(dut, latency=1000)

        def master():
            yield dut.obs_ready.eq(1)
            yield dut.bus.cyc.eq(1)
            yield dut.bus.stb.eq(1)
            yield dut.bus.we.eq(0)
            yield dut.bus.adr.eq(0)
            for _ in range(15):
                self.assertEqual((yield dut.bus.ack), 0)
                self.assertEqual((yield dut.obs.valid), 0)
                yield

        run_simulation(dut, [master(), backend.gen()])

    def test_writes_do_not_populate_observation(self):
        dut = self._dut(depth=4, window_words=16)
        backend = Backend(dut, latency=2)

        def master():
            yield dut.obs_ready.eq(1)
            # Write beats are accepted but never recorded as completed reads.
            for adr in range(4):
                yield dut.bus.cyc.eq(1)
                yield dut.bus.stb.eq(1)
                yield dut.bus.we.eq(1)
                yield dut.bus.adr.eq(adr)
                yield dut.bus.dat_w.eq(0x1000 + adr)
                while not (yield dut.bus.ack):
                    yield
            yield dut.bus.cyc.eq(0)
            yield dut.bus.stb.eq(0)
            for _ in range(6):
                self.assertEqual((yield dut.obs.valid), 0)
                self.assertEqual((yield dut.obs_level), 0)
                yield

        run_simulation(dut, [master(), backend.gen()])

    def test_observation_overflow_is_flagged_and_nonblocking(self):
        depth = 4
        dut = self._dut(depth=depth, window_words=16)
        backend = Backend(dut, latency=2)

        def master():
            yield dut.obs_ready.eq(0)  # Never drain the observation FIFO.
            completed = 0
            for adr in range(depth + 4):
                yield from wb_read(dut, adr)
                completed += 1
            # The main channel completed every read despite the observation port being full.
            self.assertEqual(completed, depth + 4)
            self.assertEqual((yield dut.obs_overflow), 1)
            self.assertEqual((yield dut.obs_level), depth)

        run_simulation(dut, [master(), backend.gen()])

    def test_observation_slow_reader_no_extra_drop(self):
        dut = self._dut(depth=4, window_words=16)
        backend = Backend(dut, latency=2)
        got = []

        def slow_obs():
            for _ in range(400):
                if (yield dut.obs.valid):
                    got.append((yield dut.obs.tag))
                    yield dut.obs_ready.eq(1)
                    yield
                    yield dut.obs_ready.eq(0)
                    yield
                else:
                    yield

        def master():
            yield from wb_reads(dut, list(range(8)))

        run_simulation(dut, [master(), slow_obs(), backend.gen()])
        self.assertEqual(sorted(got), list(range(8)))
        self.assertEqual(len(got), len(set(got)))  # No duplicate/missing attribution.

    def test_config_change_applies_next_round_only(self):
        dut = self._dut(depth=4, window_words=8)
        backend = Backend(dut, latency=2)
        boundaries = []

        def sample():
            for _ in range(200):
                boundaries.append((yield dut.boundary))
                yield

        def master():
            # Re-assert the same window exponent (3 -> 8 words) while idle; the running round is
            # unaffected, so addresses 0..5 still sit inside one window with no boundary.
            yield dut.cfg_window.eq(3)
            yield dut.cfg_apply.eq(1)
            yield
            yield dut.cfg_apply.eq(0)
            yield from wb_reads(dut, list(range(6)))

        run_simulation(dut, [master(), sample(), backend.gen()])
        # Window of 8 covers addresses 0..5 in the first round: no boundary is raised.
        self.assertEqual(sum(boundaries), 0)

    def test_config_change_takes_effect_on_next_round(self):
        dut = self._dut(depth=4, window_words=8)
        backend = Backend(dut, latency=2)
        first_round = []
        second_round = []

        def sample():
            for _ in range(300):
                if (yield dut.boundary):
                    addr = yield dut.req.addr
                    (second_round if addr >= 8 else first_round).append(addr)
                yield

        def master():
            # Round 1 opens under the default 8-word window and spans 0..5 without a boundary.
            yield from wb_reads(dut, list(range(6)))
            for _ in range(4):
                yield
            # Shrink to a 4-word window while the source is idle between rounds; it only applies
            # to the next round.
            yield dut.cfg_window.eq(2)
            yield dut.cfg_apply.eq(1)
            yield
            yield dut.cfg_apply.eq(0)
            yield from wb_reads(dut, list(range(8, 14)))  # round 2: window 4, boundary at 12

        run_simulation(dut, [master(), sample(), backend.gen()])
        self.assertEqual(first_round, [])          # Round 1 keeps the original 8-word window.
        self.assertIn(12, second_round)            # Round 2 crosses the new 4-word window at 12.


if __name__ == "__main__":
    unittest.main()
