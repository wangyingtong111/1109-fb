#
# This file is part of LiteX.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litex.soc.cores.watchdog import Watchdog


# Control register bit offsets (mirror Watchdog._control fields).
FEED         = 1 << 0
ENABLE       = 1 << 8
RESET        = 1 << 16
PAUSE_HALTED = 1 << 24


class TestWatchdog(unittest.TestCase):
    def test_expires_after_cycles(self):
        dut = Watchdog(width=16)
        cycles_val = 20

        def gen():
            yield from dut._cycles.write(cycles_val)
            # Feed+enable: reload to `cycles_val` and start counting.
            yield from dut._control.write(ENABLE | FEED)

            ticks = 0
            while (yield dut.execute) == 0:
                ticks += 1
                self.assertLess(ticks, cycles_val + 32, "execute never asserted")
                yield
            # After execute asserts, the event must also latch.
            yield
            self.assertEqual((yield dut.ev.wdt.pending), 1)
        run_simulation(dut, gen())

    def test_feeding_keeps_quiet(self):
        dut = Watchdog(width=16)
        cycles_val = 20

        def gen():
            yield from dut._cycles.write(cycles_val)
            yield from dut._control.write(ENABLE | FEED)
            # Feed every few cycles for a duration much longer than cycles_val.
            for _ in range(4):
                for _ in range(cycles_val // 2):
                    yield
                    self.assertEqual((yield dut.execute), 0)
                yield from dut._control.write(ENABLE | FEED)
            self.assertEqual((yield dut.ev.wdt.pending), 0)
        run_simulation(dut, gen())

    def test_disabled_does_not_expire(self):
        dut = Watchdog(width=16)

        def gen():
            yield from dut._cycles.write(8)
            # Feed to preload remaining but keep enable=0.
            yield from dut._control.write(FEED)
            for _ in range(64):
                yield
                self.assertEqual((yield dut.execute), 0)
            self.assertEqual((yield dut.ev.wdt.pending), 0)
        run_simulation(dut, gen())

    def test_reload_after_expiry(self):
        dut = Watchdog(width=16)
        cycles_val = 12

        def gen():
            yield from dut._cycles.write(cycles_val)
            yield from dut._control.write(ENABLE | FEED)

            # Wait for first expiry.
            while (yield dut.execute) == 0:
                yield

            # Feed again; execute should drop once the reload propagates.
            yield from dut._control.write(ENABLE | FEED)
            timeout = 0
            while (yield dut.execute) == 1:
                timeout += 1
                self.assertLess(timeout, 16, "execute did not drop after feed")
                yield

            # And then re-expire after another full count-down.
            ticks = 0
            while (yield dut.execute) == 0:
                ticks += 1
                self.assertLess(ticks, cycles_val + 32, "did not re-expire")
                yield
        run_simulation(dut, gen())

    def test_initial_cycles_starts_at_reset(self):
        cycles_val = 20
        dut = Watchdog(width=16, initial_cycles=cycles_val)

        def gen():
            # Enabled, in reset mode and paused when halted at reset, without any CSR write.
            self.assertEqual((yield dut._control.storage), ENABLE | RESET | PAUSE_HALTED)
            self.assertEqual((yield dut._cycles.storage), cycles_val)
            ticks = 0
            while (yield dut.execute) == 0:
                ticks += 1
                self.assertLess(ticks, cycles_val + 32, "execute never asserted")
                yield
            self.assertGreaterEqual(ticks, cycles_val)
        run_simulation(dut, gen())

    def test_initial_cycles_feed_and_disable(self):
        cycles_val = 20
        dut = Watchdog(width=16, initial_cycles=cycles_val)

        def gen():
            # Feeding reloads initial_cycles and keeps it quiet.
            control = (yield dut._control.storage)
            for _ in range(4):
                for _ in range(cycles_val // 2):
                    yield
                    self.assertEqual((yield dut.execute), 0)
                yield from dut._control.write(control | FEED)
            # Disabling stops it.
            yield from dut._control.write(0)
            for _ in range(4*cycles_val):
                yield
                self.assertEqual((yield dut.execute), 0)
        run_simulation(dut, gen())

    def test_initial_cycles_default_is_disabled(self):
        dut = Watchdog(width=16)

        def gen():
            self.assertEqual((yield dut._control.storage), 0)
            for _ in range(64):
                yield
                self.assertEqual((yield dut.execute), 0)
        run_simulation(dut, gen())

    def test_initial_cycles_must_fit_width(self):
        Watchdog(width=8, initial_cycles=2**8 - 1)
        with self.assertRaises(AssertionError):
            Watchdog(width=8, initial_cycles=2**8)

    def test_warning_cancel_window_and_reset_states(self):
        dut = Watchdog(width=8, reset_delay=4)

        def gen():
            yield from dut._cycles.write(8)
            yield from dut._control.write(ENABLE | RESET | FEED)

            for _ in range(64):
                if (yield dut.execute):
                    break
                yield
            else:
                self.fail("timeout warning was never asserted")
            yield

            self.assertEqual((yield dut.warning), 1)
            self.assertEqual((yield dut._state.fields.warning), 1)
            self.assertEqual((yield dut.cancelable), 1)
            self.assertEqual((yield dut._state.fields.cancelable), 1)
            self.assertEqual((yield dut.reset), 0)
            self.assertEqual((yield dut._state.fields.reset), 0)
            self.assertEqual((yield dut.ev.wdt.pending), 1)

            yield from dut._control.write(ENABLE | RESET | FEED)
            reloaded = False
            for _ in range(4):
                if ((yield dut._remaining.status) == 8 and
                        (yield dut.execute) == 0 and
                        (yield dut.cancelable) == 0):
                    reloaded = True
                    break
                yield
            self.assertTrue(reloaded, "feed did not reload and clear the timeout state")

            for _ in range(6):
                yield
                self.assertEqual((yield dut.reset), 0)

        run_simulation(dut, gen())

    def test_feed_during_reset_delay_cancels_pending_reset(self):
        dut = Watchdog(width=8, reset_delay=8)

        def gen():
            yield from dut._cycles.write(4)
            yield from dut._control.write(ENABLE | RESET | FEED)

            for _ in range(64):
                if (yield dut.cancelable):
                    break
                yield
            else:
                self.fail("cancel window was never opened")

            for _ in range(3):
                yield
                self.assertEqual((yield dut.cancelable), 1)
                self.assertEqual((yield dut.reset), 0)

            yield from dut._control.write(ENABLE | RESET | FEED)
            for _ in range(4):
                if ((yield dut._remaining.status) == 4 and
                        (yield dut.execute) == 0 and
                        (yield dut.cancelable) == 0):
                    break
                yield
            else:
                self.fail("feed did not cancel the pending reset and reload")

            for _ in range(10):
                yield
                self.assertEqual((yield dut.reset), 0)

        run_simulation(dut, gen())

    def test_completed_reset_is_not_withdrawn_by_late_feed(self):
        crg_rst = Signal()
        dut = Watchdog(width=8, reset_delay=2, crg_rst=crg_rst)

        def gen():
            yield from dut._cycles.write(4)
            yield from dut._control.write(ENABLE | RESET | FEED)

            for _ in range(64):
                if (yield crg_rst):
                    break
                yield
            else:
                self.fail("reset was never asserted")

            for _ in range(4):
                if (yield dut.reset_latched):
                    break
                yield
            self.assertEqual((yield dut.reset_latched), 1)
            self.assertEqual((yield dut.reset_request), 1)

            yield from dut._control.write(ENABLE | RESET | FEED)
            for _ in range(8):
                yield
                self.assertEqual((yield crg_rst), 1)
                self.assertEqual((yield dut.reset), 1)
                self.assertEqual((yield dut.reset_latched), 1)
                self.assertEqual((yield dut._remaining.status), 0)

        run_simulation(dut, gen())

    def test_paused_expiry_preserves_old_prompt_until_resume_feed(self):
        cpu_halt = Signal()
        dut = Watchdog(width=8, reset_delay=8, halted=cpu_halt)

        def gen():
            yield from dut._cycles.write(8)
            yield from dut._control.write(ENABLE | RESET | PAUSE_HALTED | FEED)

            for _ in range(64):
                if (yield dut.execute):
                    break
                yield
            else:
                self.fail("old timeout prompt was never asserted")
            yield
            self.assertEqual((yield dut.cancelable), 1)
            self.assertEqual((yield dut.ev.wdt.pending), 1)

            yield cpu_halt.eq(1)
            for _ in range(8):
                yield
                self.assertEqual((yield dut.execute), 1)
                self.assertEqual((yield dut.cancelable), 1)
                self.assertEqual((yield dut.reset), 0)
                self.assertEqual((yield dut.ev.wdt.pending), 1)

            yield cpu_halt.eq(0)
            yield from dut._control.write(ENABLE | RESET | PAUSE_HALTED | FEED)

            for _ in range(4):
                if ((yield dut._remaining.status) == 8 and
                        (yield dut.execute) == 0 and
                        (yield dut.cancelable) == 0):
                    break
                yield
            else:
                self.fail("resume feed did not start a fresh interval")

            self.assertEqual((yield dut.ev.wdt.pending), 1)
            for _ in range(12):
                yield
                self.assertEqual((yield dut.reset), 0)

        run_simulation(dut, gen())

    def test_halted_cpu_freezes_remaining_count(self):
        cpu_halt = Signal()
        dut = Watchdog(width=16, halted=cpu_halt)

        def gen():
            yield from dut._cycles.write(20)
            yield from dut._control.write(ENABLE | PAUSE_HALTED | FEED)
            for _ in range(3):
                yield
            yield cpu_halt.eq(1)
            yield
            frozen_remaining = yield dut._remaining.status
            for _ in range(12):
                yield
                self.assertEqual((yield dut._remaining.status), frozen_remaining)
                self.assertEqual((yield dut.execute), 0)

            yield cpu_halt.eq(0)

        run_simulation(dut, gen())


if __name__ == "__main__":
    unittest.main()
