#
# This file is part of LiteX.
#
# SPDX-License-Identifier: BSD-2-Clause

import os
import unittest

from migen import *

from litex.soc.cores.timer import Timer

FORCE_EXPIRE = 1 << 0
EV_AUTO      = 1 << 0
EV_MANUAL    = 1 << 1
EV_PAUSED    = 1 << 2
EV_COLLISION = 1 << 3


def wait_for(signal, expected, cycles=120):
    for _ in range(cycles):
        if (yield signal) == expected:
            return
        yield
    raise AssertionError(f"timed out waiting for value {expected}")


def run_race_point(point):
    """Run the calibrated near-zero race sequence.

    The setup uses load=4/reload=8.  The recorder samples the same cycle-accurate state used by
    the hardware simulator; the drive point is aligned to the cycle before the natural expiry edge.
    """
    dut = Timer(width=8)
    trace = []
    early = {}

    def generator():
        yield from dut._en.write(0)
        yield from dut._load.write(4)
        yield from dut._reload.write(8)
        yield from dut._en.write(1)

        drive_cycle = None
        for cycle in range(12):
            count  = (yield dut._count)
            tick   = (yield dut._tick)
            auto   = (yield dut._auto_ticks.status)
            manual = (yield dut._manual_ticks.status)
            events = (yield dut._event_status.status)
            trace.append((cycle, count, tick, auto, manual, events))

            if cycle == 6:
                early.update(count=count, tick=tick, auto=auto,
                             manual=manual, events=events)

            if point == "before":
                fire = count == 2
            elif point == "same":
                fire = count == 1
            else:
                fire = count == 0 and tick == 1

            if fire and drive_cycle is None:
                drive_cycle = cycle
                yield dut._force_expire.storage.eq(1)
                yield dut._force_expire.wr_stb.eq(1)

            yield

            if drive_cycle == cycle:
                yield dut._force_expire.wr_stb.eq(0)
                yield dut._force_expire.storage.eq(0)

        yield

    run_simulation(dut, generator())
    return trace, early


def record_tick_indices(load, reload, cycles=24, pending_depth=0):
    dut = Timer(width=8, pending_depth=pending_depth)
    indices = []
    final_auto = {}

    def generator():
        yield from dut._en.write(0)
        yield from dut._load.write(load)
        yield from dut._reload.write(reload)
        yield from dut._en.write(1)
        for cycle in range(cycles):
            if (yield dut._tick):
                indices.append(cycle)
            yield
        yield
        final_auto["value"] = (yield dut._auto_ticks.status)

    run_simulation(dut, generator())
    return indices, final_auto["value"]


def run_next_period_point(point):
    """Schedule a next-period write before or on the natural-expiry edge.

    The helper uses the CSR ``write`` helper so the resulting strobe is sampled on the edge at the
    end of the cycle in which the write is issued.  ``before`` is issued while the countdown is
    still 2 (one beat before the zero edge); ``same`` is issued while it is 1 (sampled on the zero
    edge itself).
    """
    dut = Timer(width=8, pending_depth=2)
    rows = []

    def generator():
        yield from dut._en.write(0)
        yield from dut._load.write(4)
        yield from dut._reload.write(8)
        yield from dut._en.write(1)
        written = False
        for cycle in range(18):
            count   = (yield dut._count)
            tick    = (yield dut._tick)
            auto    = (yield dut._auto_ticks.status)
            pending = (yield dut._pending_count.status)
            rows.append((cycle, count, tick, auto, pending))

            if not written:
                fire = {
                    "before": count == 2,
                    "same"  : count == 1,
                }[point]
                if fire:
                    yield from dut._reload_next.write(3)
                    written = True
                    continue
            yield

    run_simulation(dut, generator())
    return rows


class TestTimerObservability(unittest.TestCase):
    def test_control_writes_one_cycle_before_same_and_after_expiry(self):
        before_trace, before = run_race_point("before")
        same_trace, same = run_race_point("same")
        after_trace, after = run_race_point("after")

        self.assertEqual([row[0] for row in before_trace if row[2]], [3])
        self.assertEqual(before["auto"], 0)
        self.assertEqual(before["manual"], 1)
        self.assertEqual(before["events"], EV_MANUAL)
        self.assertEqual(next(row[1] for row in before_trace if row[0] == 4), 8)

        self.assertEqual([row[0] for row in same_trace if row[2]], [4])
        self.assertEqual(same["auto"], 1)
        self.assertEqual(same["manual"], 0)
        self.assertEqual(same["events"], EV_AUTO | EV_COLLISION)
        self.assertEqual(next(row[1] for row in same_trace if row[0] == 5), 8)

        self.assertEqual([row[0] for row in after_trace if row[2]], [4, 5])
        self.assertEqual(after["auto"], 1)
        self.assertEqual(after["manual"], 1)
        self.assertEqual(after["events"], EV_AUTO | EV_MANUAL)
        self.assertEqual(next(row[1] for row in after_trace if row[0] == 5), 8)

    def test_natural_and_manual_counters_are_independent_and_clearable(self):
        dut = Timer(width=8)

        def generator():
            yield from dut._en.write(0)
            yield from dut._load.write(10)
            yield from dut._reload.write(10)
            yield from dut._en.write(1)

            yield from dut._force_expire.write(FORCE_EXPIRE)
            yield from wait_for(dut._manual_ticks.status, 1)
            self.assertEqual((yield dut._auto_ticks.status), 0)
            self.assertEqual((yield dut._event_status.status) & EV_MANUAL, EV_MANUAL)

            yield from dut._event_clear.write(EV_MANUAL)
            yield
            self.assertEqual((yield dut._manual_ticks.status), 0)
            self.assertEqual((yield dut._event_status.status) & EV_MANUAL, 0)

            yield from dut._force_expire.write(FORCE_EXPIRE)
            yield from wait_for(dut._manual_ticks.status, 1)
            yield from wait_for(dut._auto_ticks.status, 1, cycles=160)
            self.assertGreaterEqual((yield dut._auto_ticks.status), 1)
            self.assertEqual((yield dut._manual_ticks.status), 1)

            yield from dut._event_clear.write(EV_AUTO | EV_MANUAL | EV_PAUSED | EV_COLLISION)
            yield
            self.assertEqual((yield dut._auto_ticks.status), 0)
            self.assertEqual((yield dut._manual_ticks.status), 0)
            self.assertEqual((yield dut._event_status.status), 0)

        run_simulation(dut, generator())

    def test_force_is_ignored_when_disabled_or_parked_at_zero(self):
        dut = Timer(width=8)

        def generator():
            yield from dut._en.write(0)
            yield from dut._force_expire.write(FORCE_EXPIRE)
            yield
            self.assertEqual((yield dut._manual_ticks.status), 0)

            yield from dut._load.write(2)
            yield from dut._reload.write(0)
            yield from dut._en.write(1)
            yield from wait_for(dut._auto_ticks.status, 1)
            yield from dut._update_value.write(1)
            yield
            self.assertEqual((yield dut._value.status), 0)

            yield from dut._force_expire.write(FORCE_EXPIRE)
            for _ in range(4):
                yield
            self.assertEqual((yield dut._manual_ticks.status), 0)
            self.assertEqual((yield dut._auto_ticks.status), 1)
            # A force on an already parked zero must not pretend that a collision happened.
            self.assertEqual((yield dut._event_status.status) & EV_COLLISION, 0)

        run_simulation(dut, generator())

    def test_pause_masks_delivery_but_keeps_real_beat_accounting(self):
        dut = Timer(width=8)

        def generator():
            yield from dut._en.write(0)
            yield from dut._load.write(2)
            yield from dut._reload.write(3)
            yield from dut.ev.enable.write(1)
            yield from dut._event_pause.write(1)
            yield from dut._en.write(1)

            previous = 0
            delivered_edges = 0
            for _ in range(30):
                current = (yield dut.ev.zero.trigger)
                if previous == 0 and current == 1:
                    delivered_edges += 1
                previous = current
                yield

            self.assertEqual(delivered_edges, 0)
            self.assertEqual((yield dut.ev.zero.pending), 0)
            self.assertGreaterEqual((yield dut._auto_ticks.status), 2)
            self.assertTrue((yield dut._event_status.status) & EV_PAUSED)

            yield from dut._event_pause.write(0)
            previous = (yield dut.ev.zero.trigger)
            saw_edge_after_resume = False
            for _ in range(24):
                current = (yield dut.ev.zero.trigger)
                if previous == 0 and current == 1:
                    saw_edge_after_resume = True
                previous = current
                yield
            self.assertTrue(saw_edge_after_resume)
            self.assertTrue((yield dut._event_status.status) & EV_PAUSED)

        run_simulation(dut, generator())

    def test_resume_delivers_exactly_one_pulse_per_subsequent_real_beat(self):
        dut = Timer(width=8)

        def generator():
            yield from dut._en.write(0)
            yield from dut._load.write(2)
            yield from dut._reload.write(4)
            yield from dut._event_pause.write(1)
            yield from dut._en.write(1)

            for _ in range(24):
                self.assertEqual((yield dut.ev.zero.trigger), 0)
                yield
            paused_ticks = (yield dut._auto_ticks.status)
            self.assertGreater(paused_ticks, 1)
            self.assertEqual((yield dut.ev.zero.pending), 0)

            yield from dut._event_pause.write(0)
            yield

            previous_trigger = (yield dut.ev.zero.trigger)
            delivered_edges  = 0
            real_ticks       = 0
            for _ in range(32):
                trigger = (yield dut.ev.zero.trigger)
                tick    = (yield dut._tick)
                delivered_edges += int(previous_trigger == 0 and trigger == 1)
                real_ticks      += int(tick == 1)
                previous_trigger = trigger
                yield

            # trigger is tick & ~pause, so after resume every real beat must be delivered once
            # and no extra recovery pulse may be synthesized by the pause release.
            self.assertEqual(delivered_edges, real_ticks)
            self.assertGreater(real_ticks, 0)

        run_simulation(dut, generator())

    def test_real_beat_has_priority_over_clear(self):
        dut = Timer(width=8)

        def generator():
            yield from dut._en.write(0)
            yield from dut._load.write(3)
            yield from dut._reload.write(3)
            yield from dut._en.write(1)

            # Wait for a first real beat so the auto counter starts from a non-zero value.
            for _ in range(12):
                if (yield dut._tick) == 1:
                    yield
                    break
                yield
            first_count = (yield dut._auto_ticks.status)
            self.assertEqual(first_count, 1)

            # Acknowledge the auto group in the exact cycle of the next real beat.  The beat must
            # still be counted; losing it would leave the counter at zero.  The testbench drives
            # the CSR strobe one cycle ahead so it is sampled on the same edge as the new beat.
            cleared_on_beat = False
            for _ in range(12):
                if (yield dut._count) == 1:
                    yield dut._event_clear.storage.eq(EV_AUTO)
                    yield dut._event_clear.wr_stb.eq(1)
                    cleared_on_beat = True
                    yield
                    self.assertEqual((yield dut._tick), 1)
                    yield dut._event_clear.wr_stb.eq(0)
                    yield dut._event_clear.storage.eq(0)
                    yield
                    break
                yield

            self.assertTrue(cleared_on_beat)
            self.assertGreaterEqual((yield dut._auto_ticks.status), 2)
            self.assertEqual((yield dut._event_status.status) & EV_AUTO, EV_AUTO)

        run_simulation(dut, generator())

    def test_unacknowledged_expiry_is_latched_without_extra_pulses(self):
        dut = Timer(width=8)

        def generator():
            yield from dut._en.write(0)
            yield from dut._load.write(1)
            yield from dut._reload.write(4)
            yield from dut.ev.enable.write(1)
            yield from dut._en.write(1)

            yield from wait_for(dut.ev.zero.pending, 1)
            auto_at_first = (yield dut._auto_ticks.status)
            self.assertGreaterEqual(auto_at_first, 1)

            for _ in range(30):
                yield
            self.assertEqual((yield dut.ev.zero.pending), 1)
            self.assertGreater((yield dut._auto_ticks.status), auto_at_first)

            # Software acknowledges the single EventManager pending bit.
            yield dut.ev.pending.wr_data.eq(1)
            yield dut.ev.pending.wr_stb.eq(1)
            yield
            yield dut.ev.pending.wr_stb.eq(0)
            yield dut.ev.pending.wr_data.eq(0)
            yield
            self.assertEqual((yield dut.ev.zero.pending), 0)

            yield from wait_for(dut.ev.zero.pending, 1, cycles=40)

        run_simulation(dut, generator())

    def test_zero_period_is_silent_and_one_period_is_regular(self):
        zero_dut = Timer(width=8)

        def zero_generator():
            yield from zero_dut._en.write(0)
            yield from zero_dut._load.write(0)
            yield from zero_dut._reload.write(0)
            yield from zero_dut._en.write(1)
            for _ in range(20):
                yield
            self.assertEqual((yield zero_dut._auto_ticks.status), 0)
            self.assertEqual((yield zero_dut._manual_ticks.status), 0)
            self.assertEqual((yield zero_dut._event_status.status), 0)

            yield from zero_dut._force_expire.write(FORCE_EXPIRE)
            for _ in range(4):
                yield
            self.assertEqual((yield zero_dut._manual_ticks.status), 0)

        run_simulation(zero_dut, zero_generator())

        indices, auto_count = record_tick_indices(1, 1, cycles=24)
        self.assertGreaterEqual(len(indices), 8)
        self.assertTrue(all(b - a == 2 for a, b in zip(indices, indices[1:])))
        self.assertGreaterEqual(auto_count, len(indices) - 1)

    def test_pending_reload_queue_applies_without_bubble(self):
        dut = Timer(width=8)
        dut.add_pending_reload(depth=2)
        indices = []

        def generator():
            yield from dut._en.write(0)
            yield from dut._load.write(6)
            yield from dut._reload.write(6)
            yield from dut._reload_next.write(3)
            yield from dut._en.write(1)
            for cycle in range(30):
                if (yield dut._tick):
                    indices.append(cycle)
                yield
            yield
            self.assertEqual((yield dut._pending_count.status), 0)

        run_simulation(dut, generator())
        self.assertEqual(indices[:3], [6, 10, 17])
        self.assertEqual(indices[1] - indices[0], 4)
        self.assertEqual(indices[2] - indices[1], 7)

    def test_next_period_write_before_and_same_as_expiry(self):
        before_rows = run_next_period_point("before")
        same_rows   = run_next_period_point("same")

        # One beat before the expiry: the queued period is the active reload at that expiry.
        before_tick = next(index for index, row in enumerate(before_rows) if row[2] == 1)
        before_after = before_rows[before_tick + 1]
        self.assertEqual(before_after[1], 3)
        self.assertEqual(before_after[3], 1)
        self.assertEqual(before_after[4], 0)

        # Same edge as the expiry: the tick uses the old reload and the write waits one period.
        same_tick = next(index for index, row in enumerate(same_rows) if row[2] == 1)
        same_after = same_rows[same_tick + 1]
        self.assertEqual(same_after[1], 8)
        self.assertEqual(same_after[3], 1)
        self.assertEqual(same_after[4], 1)

        # The queued write is then consumed at the following expiry, not at the collision edge.
        next_tick = next(index for index, row in enumerate(same_rows)
                         if index > same_tick and row[2] == 1)
        next_after = same_rows[next_tick + 1]
        self.assertEqual(next_after[1], 3)
        self.assertEqual(next_after[3], 2)
        self.assertEqual(next_after[4], 0)

    def test_pending_queue_depth_one_uses_single_entry(self):
        dut = Timer(width=8, pending_depth=1)
        indices = []

        def generator():
            yield from dut._en.write(0)
            yield from dut._load.write(6)
            yield from dut._reload.write(6)
            yield from dut._reload_next.write(3)
            yield from dut._en.write(1)
            for cycle in range(22):
                if (yield dut._tick):
                    indices.append(cycle)
                yield
            yield
            self.assertEqual((yield dut._pending_count.status), 0)

        run_simulation(dut, generator())
        self.assertEqual(indices[:3], [6, 10, 17])

    def test_pending_queue_does_not_change_stable_cadence(self):
        plain_indices, _ = record_tick_indices(3, 3, cycles=32, pending_depth=0)
        queued_indices, _ = record_tick_indices(3, 3, cycles=32, pending_depth=2)
        self.assertEqual(plain_indices, queued_indices)
        self.assertGreater(len(plain_indices), 3)

    def test_pending_queue_depth_is_bounded_and_full_writes_are_ignored(self):
        dut = Timer(width=8, pending_depth=2)

        def generator():
            yield from dut._en.write(0)
            yield from dut._load.write(50)
            yield from dut._reload.write(50)
            yield from dut._reload_next.write(7)
            yield from dut._reload_next.write(11)
            yield
            self.assertEqual((yield dut._pending_count.status), 2)
            self.assertEqual((yield dut._active_reload), 7)

            yield from dut._reload_next.write(13)
            yield
            self.assertEqual((yield dut._pending_count.status), 2)
            self.assertEqual((yield dut._active_reload), 7)

        run_simulation(dut, generator())

    def test_waveform_vcd_is_written_for_review(self):
        build_dir = os.path.join(os.getcwd(), "build", "timer_observability")
        os.makedirs(build_dir, exist_ok=True)
        vcd_path = os.path.join(build_dir, "test_timer_observability.vcd")
        dut = Timer(width=8, pending_depth=2)

        def generator():
            yield from dut._en.write(0)
            yield from dut._load.write(3)
            yield from dut._reload.write(3)
            yield from dut._reload_next.write(2)
            yield from dut._en.write(1)
            for _ in range(24):
                yield

        run_simulation(dut, generator(), vcd_name=vcd_path)
        self.assertTrue(os.path.exists(vcd_path))
        self.assertGreater(os.path.getsize(vcd_path), 0)


if __name__ == "__main__":
    unittest.main()
