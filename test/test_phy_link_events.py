#
# This file is part of LiteSATA.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import Module, Signal, run_simulation

from litesata.phy.ctrl import (LiteSATAPHYLinkEventLogger, LiteSATAPHYLinkMonitor,
    LINK_EVENT_TRANSIENT, LINK_EVENT_DISCONNECT, LINK_EVENT_RECOVERY)


class EventLoggerDUT(Module):
    def __init__(self, threshold=8, depth=4, seq_width=8):
        self.ready     = Signal()
        self.threshold = Signal(32, reset=threshold)
        self.submodules.logger = LiteSATAPHYLinkEventLogger(
            self.ready, self.threshold, depth=depth, seq_width=seq_width)


def run(dut, generator):
    run_simulation(dut, generator())


def drive(ready, value, cycles):
    yield ready.eq(value)
    for _ in range(cycles):
        yield


def settle(logger, cycles=8):
    """Let the one-cycle-deep pending event queue drain."""
    for _ in range(cycles):
        yield


def drain(logger):
    """Pop every record; software never has to poll at a specific cycle."""
    records = []
    while (yield logger.head_valid):
        records.append({
            "seq":       (yield logger.head_seq),
            "type":      (yield logger.head_type),
            "ready":     (yield logger.head_ready),
            "link_up":   (yield logger.head_link),
            "duration":  (yield logger.head_cycles),
            "threshold": (yield logger.head_limit),
            "overflow":  (yield logger.head_ovf),
        })
        yield logger.pop.eq(1)
        yield
        yield logger.pop.eq(0)
        # Wait arbitrarily long between pops: the FWFT head must stay stable.
        for _ in range(3):
            yield
    return records


class TestLinkEventLogger(unittest.TestCase):
    def test_transient_and_disconnect_both_kept_with_stable_semantics(self):
        """The spec scenario: a 2-cycle transient (no debounced event) and a long outage
        (disconnect/connect). Both end with ready=1 and the same polled link state, but the history
        keeps them as distinct events with the ready/link_up levels they were emitted with."""
        dut    = EventLoggerDUT(threshold=8, depth=8)
        logger = dut.logger
        pulses = []

        def generator():
            def drive_and_collect(value, cycles):
                yield dut.ready.eq(value)
                for _ in range(cycles):
                    yield
                    if (yield logger.connect):
                        pulses.append("connect")
                    if (yield logger.disconnect):
                        pulses.append("disconnect")

            yield from drive_and_collect(1, 6)
            self.assertEqual((yield logger.link_up), 1)
            pulses.clear()  # Ignore the connect pulse of the initial link establishment.

            # Short transient: two cycles, link_up stays asserted the whole time, no pulse.
            yield from drive_and_collect(0, 2)
            yield from drive_and_collect(1, 4)
            self.assertEqual((yield logger.link_up), 1)

            # Long outage: well over the 8-cycle threshold, debounced link goes down and back up.
            yield from drive_and_collect(0, 12)
            for _ in range(8):
                yield
                if (yield logger.link_up) == 0:
                    break
            self.assertEqual((yield logger.link_up), 0)
            yield from drive_and_collect(1, 8)
            self.assertEqual((yield logger.link_up), 1)
            yield from settle(logger)

            # Stable semantics untouched: only the real unplug produced connect/disconnect pulses.
            self.assertEqual(pulses, ["disconnect", "connect"])

            records = yield from drain(logger)
            self.assertEqual([r["type"] for r in records],
                [LINK_EVENT_TRANSIENT, LINK_EVENT_DISCONNECT, LINK_EVENT_RECOVERY])
            transient, disconnect, recovery = records

            # Monotonic sequence, one identity per event.
            self.assertEqual([r["seq"] for r in records], [0, 1, 2])

            # Transient: emitted with ready high again, link_up had never fallen, exact 2-cycle length.
            self.assertEqual(transient["ready"], 1)
            self.assertEqual(transient["link_up"], 1)
            self.assertEqual(transient["duration"], 2)

            # Disconnect: emitted while ready was still low; the debounced link had just been up.
            self.assertEqual(disconnect["ready"], 0)
            self.assertEqual(disconnect["link_up"], 1)
            self.assertGreaterEqual(disconnect["duration"], 8)

            # Recovery: ready high again after a confirmed disconnect. Its duration spans the whole
            # outage (the 12 low cycles plus the few cycles the event takes to leave the queue).
            self.assertEqual(recovery["ready"], 1)
            self.assertEqual(recovery["link_up"], 0)
            self.assertGreaterEqual(recovery["duration"], 12)
            self.assertGreater(recovery["duration"], disconnect["duration"])

            for r in records:
                self.assertEqual(r["threshold"], 8)
                self.assertEqual(r["overflow"], 0)
            self.assertEqual((yield logger.event_count), 3)
            self.assertEqual((yield logger.dropped), 0)

        run(dut, generator)

    def test_pulses_align_with_the_debounced_monitor(self):
        """The logger's connect/disconnect pulses and link_up match the standalone monitor cycle
        for cycle, so the existing upper-layer notification semantics are preserved."""
        class DUT(Module):
            def __init__(self):
                self.ready = Signal()
                self.submodules.monitor = LiteSATAPHYLinkMonitor(self.ready, down_cycles=8)
                self.submodules.logger  = LiteSATAPHYLinkEventLogger(self.ready,
                    Signal(32, reset=8), depth=8)

        dut = DUT()
        out = []

        def generator():
            yield dut.ready.eq(1)
            for _ in range(6):
                yield
            yield dut.ready.eq(0)
            for _ in range(14):
                yield
                self.assertEqual((yield dut.monitor.disconnect), (yield dut.logger.disconnect))
                self.assertEqual((yield dut.monitor.link_up),    (yield dut.logger.link_up))
                if (yield dut.logger.disconnect):
                    out.append("disconnect")
            yield dut.ready.eq(1)
            for _ in range(8):
                yield
                self.assertEqual((yield dut.monitor.connect), (yield dut.logger.connect))
                if (yield dut.logger.connect):
                    out.append("connect")
            self.assertEqual(out, ["disconnect", "connect"])

        run(dut, generator)

    def test_adjacent_episodes_keep_distinct_identities(self):
        """Two same-length back-to-back outages produce independent, ordered DISCONNECT/RECOVERY
        pairs, each with its own sequence number."""
        dut    = EventLoggerDUT(threshold=4, depth=8)
        logger = dut.logger

        def generator():
            yield from drive(dut.ready, 1, 4)
            for _ in range(2):
                yield from drive(dut.ready, 0, 5)
                yield from drive(dut.ready, 1, 6)
            yield from settle(logger)
            records = yield from drain(logger)
            self.assertEqual(len(records), 4)
            self.assertEqual([r["type"] for r in records],
                [LINK_EVENT_DISCONNECT, LINK_EVENT_RECOVERY] * 2)
            self.assertEqual([r["seq"] for r in records], [0, 1, 2, 3])
            self.assertEqual([r["threshold"] for r in records], [4, 4, 4, 4])
            # Every RECOVERY carries the full 5-cycle outage; identities are kept apart by seq.
            self.assertEqual([r["duration"] for r in records if r["type"] == LINK_EVENT_RECOVERY],
                [5, 5])

        run(dut, generator)

    def test_threshold_boundary_is_off_by_one_exact(self):
        """An episode strictly shorter than the threshold is a TRANSIENT; one that reaches it is a
        DISCONNECT followed by a RECOVERY."""
        for low_cycles, expected in [(3, LINK_EVENT_TRANSIENT), (4, LINK_EVENT_DISCONNECT)]:
            with self.subTest(low_cycles=low_cycles):
                dut    = EventLoggerDUT(threshold=4, depth=4)
                logger = dut.logger

                def generator():
                    yield from drive(dut.ready, 1, 3)
                    yield from drive(dut.ready, 0, low_cycles)
                    yield from drive(dut.ready, 1, 4)
                    yield from settle(logger)
                    records = yield from drain(logger)
                    self.assertEqual(records[0]["type"], expected)
                    if expected == LINK_EVENT_TRANSIENT:
                        self.assertEqual(records[0]["duration"], low_cycles)
                        self.assertEqual(len(records), 1)
                        self.assertEqual((yield logger.link_up), 1)
                    else:
                        self.assertEqual([r["type"] for r in records],
                            [LINK_EVENT_DISCONNECT, LINK_EVENT_RECOVERY])
                        # The RECOVERY records the exact outage length, at the threshold.
                        self.assertEqual(records[1]["duration"], low_cycles)

                run(dut, generator)

    def test_threshold_change_during_an_outage_uses_the_latched_value(self):
        """The conditions of the round are captured on the falling edge: reconfiguring the threshold
        while ready is low does not retroactively change the running episode; the new value applies
        to the next episode."""
        dut    = EventLoggerDUT(threshold=8, depth=4)
        logger = dut.logger

        def generator():
            yield from drive(dut.ready, 1, 4)
            # Start an episode under threshold=8, then tighten it to 2 while ready is low.
            yield dut.ready.eq(0)
            for _ in range(2):
                yield
            yield dut.threshold.eq(2)
            for _ in range(3):
                yield
            yield dut.ready.eq(1)
            for _ in range(4):
                yield
            records = yield from drain(logger)
            # Judged against the latched 8, the 5-cycle outage is a transient.
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["type"], LINK_EVENT_TRANSIENT)
            self.assertEqual(records[0]["threshold"], 8)
            self.assertEqual(records[0]["duration"], 5)
            # The new threshold applies to the next episode: 3 low cycles now disconnect.
            yield from drive(dut.ready, 0, 3)
            yield from drive(dut.ready, 1, 4)
            yield from settle(logger)
            records = yield from drain(logger)
            self.assertEqual(records[0]["type"], LINK_EVENT_DISCONNECT)
            self.assertEqual(records[0]["threshold"], 2)

        run(dut, generator)

    def test_fifo_overflow_drops_new_events_and_reports_the_missing_range(self):
        """Retention is bounded by depth: overflow is counted, the sequence numbers show the missing
        range, a later record flags the loss, and reading never blocks."""
        dut    = EventLoggerDUT(threshold=4, depth=2, seq_width=8)
        logger = dut.logger

        def generator():
            yield from drive(dut.ready, 1, 3)
            # Four sub-threshold outages -> four TRANSIENT events, the FIFO only holds two.
            for _ in range(4):
                yield from drive(dut.ready, 0, 3)
                yield from drive(dut.ready, 1, 3)
            yield from settle(logger)
            self.assertEqual((yield logger.level), 2)
            self.assertEqual((yield logger.event_count), 4)
            self.assertEqual((yield logger.dropped), 2)
            records = yield from drain(logger)
            self.assertEqual(len(records), 2)
            # The two oldest survived; the gap is readable from the counters and sequence numbers.
            self.assertEqual([r["seq"] for r in records], [0, 1])
            self.assertTrue(all(r["overflow"] == 0 for r in records))
            # A new event after the overflow gets the next sequence (4) and marks the lost history.
            yield from drive(dut.ready, 0, 3)
            yield from drive(dut.ready, 1, 3)
            yield from settle(logger)
            records = yield from drain(logger)
            self.assertEqual(records[0]["seq"], 4)
            self.assertEqual(records[0]["overflow"], 1)
            self.assertEqual((yield logger.dropped), 2)

        run(dut, generator)

    def test_clear_flushes_the_fifo_and_counters_but_keeps_the_cycle_counter(self):
        dut    = EventLoggerDUT(threshold=4, depth=4)
        logger = dut.logger

        def generator():
            yield from drive(dut.ready, 1, 3)
            yield from drive(dut.ready, 0, 2)
            yield from drive(dut.ready, 1, 3)
            yield from settle(logger)
            self.assertEqual((yield logger.level), 1)
            cycle_before = (yield logger.cycle)
            yield logger.clear.eq(1)
            for _ in range(2):
                yield
            yield logger.clear.eq(0)
            for _ in range(2):
                yield
            self.assertEqual((yield logger.head_valid), 0)
            self.assertEqual((yield logger.level), 0)
            self.assertEqual((yield logger.event_count), 0)
            self.assertEqual((yield logger.dropped), 0)
            self.assertGreater((yield logger.cycle), cycle_before)
            # History restarts cleanly with sequence number 0.
            yield from drive(dut.ready, 0, 2)
            yield from drive(dut.ready, 1, 3)
            yield from settle(logger)
            records = yield from drain(logger)
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["seq"], 0)

        run(dut, generator)

    def test_head_is_stable_while_unread_and_does_not_block(self):
        """A slow reader observes an unchanged head for as long as it does not pop."""
        dut    = EventLoggerDUT(threshold=4, depth=4)
        logger = dut.logger

        def generator():
            yield from drive(dut.ready, 1, 3)
            yield from drive(dut.ready, 0, 2)
            yield from drive(dut.ready, 1, 3)
            yield from settle(logger)
            snapshot = None
            for _ in range(20):
                current = (
                    (yield logger.head_seq), (yield logger.head_type),
                    (yield logger.head_cycles), (yield logger.head_limit))
                if snapshot is None:
                    snapshot = current
                else:
                    self.assertEqual(current, snapshot)
                yield
            records = yield from drain(logger)
            self.assertEqual(records[0]["seq"], snapshot[0])

        run(dut, generator)

    def test_power_up_wait_is_not_logged_as_a_disconnect(self):
        """Before the first ready rise, the device simply has not come up yet: no event."""
        dut    = EventLoggerDUT(threshold=4, depth=4)
        logger = dut.logger

        def generator():
            yield from drive(dut.ready, 0, 20)
            self.assertEqual((yield logger.head_valid), 0)
            self.assertEqual((yield logger.event_count), 0)
            yield from drive(dut.ready, 1, 4)
            yield from settle(logger)
            self.assertEqual((yield logger.link_up), 1)
            self.assertEqual((yield logger.head_valid), 0)

        run(dut, generator)

    def test_exact_threshold_outage_emits_both_disconnect_and_recovery(self):
        """An outage that recovers on its exact threshold cycle is neither merged nor lost: both the
        DISCONNECT and the RECOVERY are queued with consecutive sequence numbers."""
        dut    = EventLoggerDUT(threshold=4, depth=4)
        logger = dut.logger

        def generator():
            yield from drive(dut.ready, 1, 4)
            yield from drive(dut.ready, 0, 4)  # Exactly the threshold.
            yield from drive(dut.ready, 1, 6)
            yield from settle(logger)
            records = yield from drain(logger)
            self.assertEqual([r["type"] for r in records],
                [LINK_EVENT_DISCONNECT, LINK_EVENT_RECOVERY])
            self.assertEqual([r["seq"] for r in records], [0, 1])
            self.assertEqual(records[1]["duration"], 4)
            self.assertTrue(all(r["threshold"] == 4 for r in records))

        run(dut, generator)


if __name__ == "__main__":
    unittest.main()
