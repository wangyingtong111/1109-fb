#
# This file is part of LiteX.
#
# Copyright (c) 2013-2015 Sebastien Bourdeauducq <sb@m-labs.hk>
# Copyright (c) 2019 Sean Cross <sean@xobs.io>
# Copyright (c) 2019 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause


from migen import *

from litex.gen import *

from litex.soc.interconnect.csr import *
from litex.soc.interconnect.csr_eventmanager import *
from litex.soc.integration.doc import AutoDoc, ModuleDoc

# Timer --------------------------------------------------------------------------------------------

class Timer(LiteXModule):
    with_uptime = False
    def __init__(self, width=32, pending_depth=0):
        self.intro = ModuleDoc("""Timer

    Provides a generic Timer core.

    The Timer is implemented as a countdown timer that can be used in various modes:

    - Polling : Returns current countdown value to software
    - One-Shot: Loads itself and stops when value reaches ``0``
    - Periodic: (Re-)Loads itself when value reaches ``0``

    ``en`` register allows the user to enable/disable the Timer. When the Timer is enabled, it is
    automatically loaded with the value of `load` register.

    When the Timer reaches ``0``, it is automatically reloaded with value of `reload` register.

    The user can latch the current countdown value by writing to ``update_value`` register, it will
    update ``value`` register with current countdown value.

    To use the Timer in One-Shot mode, the user needs to:

    - Disable the timer
    - Set the ``load`` register to the expected duration
    - (Re-)Enable the Timer

    To use the Timer in Periodic mode, the user needs to:

    - Disable the Timer
    - Set the ``load`` register to 0
    - Set the ``reload`` register to the expected period
    - Enable the Timer

    For both modes, the CPU can be advertised by an IRQ that the duration/period has elapsed. (The
    CPU can also do software polling with ``update_value`` and ``value`` to know the elapsed duration)

    Action observation and control
    -------------------------------

    The legacy ``zero`` event remains the timer expiry event.  The extended control plane makes the
    source of each actual beat observable without changing the original countdown cadence:

    - Writing ``1`` to ``force_expire`` ends the current countdown period immediately.  The resulting
      beat is counted as ``manual``.
    - A natural countdown expiry is counted as ``auto``.  If a ``force_expire`` request is present on
      the exact cycle where the countdown reaches zero, the beat is coalesced into one ``auto`` beat
      and ``event_status.collision`` is latched.  It never produces a second pulse or counter
      increment.  A force on an already parked zero produces no beat and no collision.
    - ``event_status`` is sticky and ``event_clear`` writes clear the individual status and counter
      groups.  ``auto_ticks`` and ``manual_ticks`` independently report the beats that actually
      occurred since the corresponding clear.  A real beat in the same cycle as a clear keeps
      priority, so an acknowledgment can never hide a tick that physically happened.
    - Setting ``event_pause`` masks the delivered ``zero`` pulse while the countdown keeps running.
      Beats occurring while paused set ``event_status.paused`` and remain visible in the counters;
      releasing pause does not synthesize a recovery pulse.

    The optional pending-reload queue (``pending_depth`` or ``add_pending_reload``) stores period
    values written to ``reload_next`` while the current period is running.  The oldest entry is
    selected as the active reload on the next tick and consumed at that tick.  Queue state grows only
    with the configured depth; a stable period with no queued write follows the legacy ``reload`` path
    and inserts no extra cycle.  A write sampled on the same edge as a tick cannot change the period
    that starts at that tick; it is queued for the following tick and ``pending_count`` makes that
    visible to software.
    """)
        self._load = CSRStorage(width, description="""Load value when Timer is (re-)enabled.
            In One-Shot mode, the value written to this register specifies the Timer's duration in
            clock cycles.""")
        self._reload = CSRStorage(width, description="""Reload value when Timer reaches ``0``.
            In Periodic mode, the value written to this register specify the Timer's period in
            clock cycles.""")
        self._en = CSRStorage(1, description="""Enable flag of the Timer.
            Set this flag to ``1`` to enable/start the Timer.  Set to ``0`` to disable the Timer.""")
        self._update_value = CSRStorage(1, description="""Update trigger for the current countdown value.
            A write to this register latches the current countdown value to ``value`` register.""")
        self._value = CSRStatus(width, description="""Latched countdown value.
            This value is updated by writing to ``update_value``.""")

        self.ev      = EventManager()
        self.ev.zero = EventSourceProcess(edge="rising")
        self.ev.finalize()

        # Extended, append-only control/observation registers.  Declaring them after the legacy
        # event manager keeps the original CSR ordering and offsets stable.
        self._force_expire = CSRStorage(1, description="""Write ``1`` to request an immediate end of
            the current countdown period.  The request is ignored while the Timer is disabled or
            parked at zero; a request coinciding with a natural expiry is attributed to that single
            auto expiry.""")
        self._event_pause = CSRStorage(1, description="""Event delivery pause level.  When set, the
            ``zero`` event pulse is masked while the countdown and beat counters continue.  A beat
            during this state latches the paused status bit.  Clearing this register never creates
            an event by itself.""")
        self._event_status = CSRStatus(4, description="""Sticky beat status:
            bit 0: ``auto`` natural expiry; bit 1: ``manual`` forced expiry; bit 2: a beat occurred
            while event delivery was paused; bit 3: a force request coincided with a natural expiry.
            Write the corresponding bit to ``event_clear`` to acknowledge.""")
        self._event_clear = CSRStorage(4, description="""Write ``1`` to clear the matching
            ``event_status`` bit and the associated auto/manual tick counter.""")
        self._auto_ticks   = CSRStatus(width, description="""Number of actual
            natural-expiry beats since the last clear of the auto group.""")
        self._manual_ticks = CSRStatus(width, description="""Number of actual
            forced-expiry beats since the last clear of the manual group.""")

        # # #

        value = Signal(width)
        zero_now        = Signal()
        zero_d          = Signal()
        force_request   = Signal()
        auto_tick       = Signal()
        manual_tick     = Signal()
        paused_tick     = Signal()
        collision       = Signal()
        tick            = Signal()
        pending_reload  = Signal(width)
        pending_valid   = Signal()
        active_reload   = Signal(width)

        self._tick           = tick
        self._active_reload  = active_reload
        self._count          = value
        self._pending_reload = pending_reload
        self._pending_valid  = pending_valid
        self.pending_depth   = 0

        event_status    = self._event_status.status
        clear           = self._event_clear.wr_stb
        clear_auto      = clear & self._event_clear.storage[0]
        clear_manual    = clear & self._event_clear.storage[1]
        clear_paused    = clear & self._event_clear.storage[2]
        clear_collision = clear & self._event_clear.storage[3]

        self.comb += [
            zero_now.eq(value == 0),
            force_request.eq(self._force_expire.wr_stb & self._force_expire.storage[0]),
            # Rising edge of the zero episode gives exactly one report per expiry, including a
            # reload value of zero that leaves the counter parked at zero.
            auto_tick.eq(self._en.storage & zero_now & ~zero_d),
            # A force on the same cycle as a real natural expiry is arbitrated as the auto beat.
            # A force on an already parked zero (auto_tick is low) produces nothing at all.
            manual_tick.eq(self._en.storage & force_request & ~zero_now),
            collision.eq(auto_tick & force_request),
            tick.eq(auto_tick | manual_tick),
            paused_tick.eq(tick & self._event_pause.storage[0]),
            active_reload.eq(Mux(pending_valid, pending_reload, self._reload.storage)),
            self.ev.zero.trigger.eq(tick & ~self._event_pause.storage[0]),
        ]

        self.sync += [
            # A manual terminal load reaches zero on the next cycle; remember that edge so the
            # resulting parked zero is not reported as a second, automatic expiry.
            zero_d.eq(zero_now | manual_tick),
            # Keep the original countdown/reload state machine.  A manual request only changes the
            # next load when the counter is not already at its natural zero beat.
            If(~self._en.storage,
                value.eq(self._load.storage)
            ).Elif(zero_now,
                value.eq(active_reload)
            ).Elif(manual_tick,
                value.eq(active_reload)
            ).Else(
                value.eq(value - 1)
            ),
            If(self._update_value.wr_stb, self._value.status.eq(value)),

            # Sticky status bits.  A new beat in the clear cycle has set priority so an
            # acknowledgement cannot erase a simultaneously observed real beat.
            If(auto_tick, event_status[0].eq(1)).Elif(clear_auto, event_status[0].eq(0)),
            If(manual_tick, event_status[1].eq(1)).Elif(clear_manual, event_status[1].eq(0)),
            If(paused_tick, event_status[2].eq(1)).Elif(clear_paused, event_status[2].eq(0)),
            If(collision, event_status[3].eq(1)).Elif(clear_collision, event_status[3].eq(0)),

            # Independently readable beat counters.  A real beat keeps priority over an
            # acknowledgment in the same cycle, so the counters can never lose an actual tick.
            If(auto_tick,
                self._auto_ticks.status.eq(self._auto_ticks.status + 1)
            ).Elif(clear_auto,
                self._auto_ticks.status.eq(0)
            ),
            If(manual_tick,
                self._manual_ticks.status.eq(self._manual_ticks.status + 1)
            ).Elif(clear_manual,
                self._manual_ticks.status.eq(0)
            ),
        ]

        if pending_depth:
            self.add_pending_reload(pending_depth)

    def add_pending_reload(self, depth=1):
        """Add a bounded queue of reload values scheduled by software.

        The queue is a register array with read/write pointers and an occupancy counter.  Its state
        grows only with ``depth`` entries.  The oldest entry is used as ``active_reload`` at the next
        tick and consumed by that tick.  A write to a full queue without a simultaneous pop is
        ignored; ``pending_count`` reports occupancy.
        """
        assert depth >= 1
        assert self.pending_depth == 0, "pending-reload queue can only be added once"
        self.pending_depth = depth

        width = len(self._load.storage)
        self._reload_next = CSRStorage(width, description="""Schedule the reload value for a future
            period.  The write is accepted by the pending queue while the current period runs.  The
            oldest queued value is applied at the next tick and consumed there.""")
        entries = [Signal(width, reset_less=True) for _ in range(depth)]
        queue = Array(entries)
        write_ptr = Signal(bits_for(depth), reset=0)
        read_ptr  = Signal(bits_for(depth), reset=0)
        count     = Signal(bits_for(depth + 1), reset=0)
        self._pending_entries = entries
        self._pending_count = CSRStatus(len(count), reset_less=True, description="""Number
            of reload values currently waiting in the pending queue.""")

        push       = self._reload_next.wr_stb
        pop        = self._tick & (count != 0)
        accept_push = push & ((count < depth) | pop)

        def increment_pointer(pointer):
            return If(pointer == depth - 1, pointer.eq(0)).Else(pointer.eq(pointer + 1))

        self.comb += [
            self._pending_reload.eq(queue[read_ptr]),
            self._pending_valid.eq(count != 0),
            self._pending_count.status.eq(count),
        ]

        self.sync += [
            If(accept_push, queue[write_ptr].eq(self._reload_next.storage)),
            If(accept_push, increment_pointer(write_ptr)),
            If(pop, increment_pointer(read_ptr)),
            If(accept_push & pop, count.eq(count)
            ).Elif(accept_push, count.eq(count + 1)
            ).Elif(pop, count.eq(count - 1)),
        ]

    def add_uptime(self, width=64):
        if self.with_uptime: return
        self.with_uptime    = True
        self._uptime_latch  = CSRStorage(description="Write a ``1`` to latch current Uptime cycles to ``uptime_cycles`` register.")
        self._uptime_cycles = CSRStatus(width, description="Latched Uptime since power-up (in ``sys_clk`` cycles).")

        # # #

        self.uptime_cycles = uptime_cycles = Signal(width, reset_less=True)
        self.sync += uptime_cycles.eq(uptime_cycles + 1)
        self.sync += If(self._uptime_latch.wr_stb, self._uptime_cycles.status.eq(uptime_cycles))
