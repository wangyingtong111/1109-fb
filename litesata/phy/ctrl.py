#
# This file is part of LiteSATA.
#
# Copyright (c) 2015-2024 Florent Kermarrec <florent@enjoy-digital.fr>
# Copyright (c) 2017 Johan Klockars <Johan.Klockars@hasselblad.com>
# Copyright (c) 2016 Olof Kindgren <olof.kindgren@gmail.com>
# SPDX-License-Identifier: BSD-2-Clause

from litex.gen import *

from litesata.common import *

from litex.gen.genlib.misc import WaitTimer

from migen.genlib.fifo import SyncFIFO

# LiteSATAPHYCtrl ----------------------------------------------------------------------------------

class LiteSATAPHYCtrl(LiteXModule):
    """SATA PHY Controller

    Manages link reset/initialization and OOB sequence.

    This modules is mainly a state machine that:
    - Commands and checks transceivers reset/initialization.
    - Manages the SATA OOB sequence with the device.
    - Wait for link to be stable before declaring it ready.
    - Re-initialize the link when invalid data are received.

    The state machine is robust enough to handle hot plug/ power off/on sequences of the device
    # without reseting the FPGA core.
    """
    def __init__(self, trx, crg, clk_freq):
        self.clk_freq = clk_freq
        self.ready    = Signal()
        self.sink     = sink   = stream.Endpoint(phy_description(32))
        self.source   = source = stream.Endpoint(phy_description(32))
        self.misalign = Signal()
        self.tx_idle  = Signal()
        self.rx_reset = Signal()
        self.tx_reset = Signal()
        self.rx_idle  = Signal()

        # # #

        # Always transmitting / receiving.
        self.comb += source.valid.eq(1)
        self.comb += sink.ready.eq(1)

        # Retry / Align count/timers.
        self.retry_timer = retry_timer = WaitTimer(self.us(10000))
        self.align_timer = align_timer = WaitTimer(self.us(873))
        align_count = Signal(4)

        # Drive Transceiver/CRG idle/reset from internal logic.
        self.sync += trx.tx_idle.eq(self.tx_idle)
        self.sync += crg.rx_reset.eq(self.rx_reset)
        self.sync += crg.tx_reset.eq(self.tx_reset)

        # TX polarity: alternate on each attempt (0, 1, 0...). Kept out of the FSM since the timers
        # reset it (a NextValue would be cleared at each retry).
        tx_polarity_next   = Signal()
        tx_polarity_update = Signal()
        self.sync += If(tx_polarity_update,
            trx.tx_polarity.eq(tx_polarity_next),
            tx_polarity_next.eq(~tx_polarity_next),
        )

        # FSM.
        self.fsm = fsm = ResetInserter()(FSM(reset_state="RESET"))
        self.comb += fsm.reset.eq(retry_timer.done | align_timer.done)
        fsm.act("RESET",
            self.tx_idle.eq(1),
            trx.rx_cdrhold.eq(1),
            self.rx_reset.eq(1),
            self.tx_reset.eq(1),
            NextState("AWAIT-CRG-RESET")
        )
        fsm.act("AWAIT-CRG-RESET",
            self.tx_idle.eq(1),
            trx.rx_cdrhold.eq(1),
            NextValue(align_count, 4-1),
            If(trx.ready,
                # Set RX polarity to 0 (we don't know it at this point).
                NextValue(trx.rx_polarity, 0),
                # Alternate TX polarity on each retry.
                tx_polarity_update.eq(1),
                NextState("COMINIT")
            )
        )
        fsm.act("COMINIT",
            self.tx_idle.eq(1),
            trx.rx_cdrhold.eq(1),
            trx.tx_cominit_stb.eq(1),
            If(trx.tx_cominit_ack & ~trx.rx_cominit_stb,
                NextState("AWAIT-COMINIT")
            )
        )
        fsm.act("AWAIT-COMINIT",
            self.tx_idle.eq(1),
            trx.rx_cdrhold.eq(1),
            retry_timer.wait.eq(1),
            If(trx.rx_cominit_stb,
                NextState("AWAIT-NO-COMINIT")
            )
        )
        fsm.act("AWAIT-NO-COMINIT",
            self.tx_idle.eq(1),
            trx.rx_cdrhold.eq(1),
            retry_timer.wait.eq(1),
            If(~trx.rx_cominit_stb,
                NextState("CALIBRATE")
            )
        )
        fsm.act("CALIBRATE",
            self.tx_idle.eq(1),
            trx.rx_cdrhold.eq(1),
            NextState("COMWAKE"),
        )
        fsm.act("COMWAKE",
            self.tx_idle.eq(1),
            trx.rx_cdrhold.eq(1),
            trx.tx_comwake_stb.eq(1),
            If(trx.tx_comwake_ack,
                NextState("AWAIT-COMWAKE")
            )
        )
        fsm.act("AWAIT-COMWAKE",
            self.tx_idle.eq(1),
            trx.rx_cdrhold.eq(1),
            retry_timer.wait.eq(1),
            If(trx.rx_comwake_stb,
                NextState("AWAIT-NO-COMWAKE")
            )
        )
        fsm.act("AWAIT-NO-COMWAKE",
            self.tx_idle.eq(1),
            trx.rx_cdrhold.eq(1),
            If(~trx.rx_comwake_stb,
                NextState("AWAIT-ALIGN")
            )
        )
        fsm.act("AWAIT-ALIGN",
            trx.rx_cdrhold.eq(1),
            source.data.eq(0x4a4a4a4a),  # D10.2
            source.charisk.eq(0b0000),
            align_timer.wait.eq(1),
            If(~trx.rx_idle,
                If(sink.valid & (self.sink.charisk == 0b0001) & (self.sink.data == primitives["ALIGN"]),
                    NextValue(trx.rx_polarity, 0),
                    NextState("SEND-ALIGN")
                ),
                If(sink.valid & (self.sink.charisk == 0b0001) & (self.sink.data == primitives["ALIGN_N"]),
                    NextValue(trx.rx_polarity, 1),
                    NextState("SEND-ALIGN")
                ),
            )
        )
        fsm.act("SEND-ALIGN",
            align_timer.wait.eq(1),
            source.data.eq(primitives["ALIGN"]),
            source.charisk.eq(0b0001),
            If(sink.valid & (sink.charisk == 0b0001),
                If(sink.data[0:8] == 0x7c,
                    NextValue(align_count, align_count - 1),
                ).Else(
                    NextValue(align_count, 4-1),
                )
            ),
            If(align_count == 0,
                NextState("READY")
            )
        )

        # Wait alignment stability for 5ms before declaring ctrl is ready, reset the RX part of
        # the transceiver when misalignment is detected.
        stability_timer = WaitTimer(5e-3*clk_freq)
        self.submodules += stability_timer

        fsm.act("READY",
            source.data.eq(primitives["SYNC"]),
            source.charisk.eq(0b0001),
            stability_timer.wait.eq(1),
            self.ready.eq(stability_timer.done),
            If(self.rx_idle,
                NextState("RESET"),
            ).Elif(self.misalign,
                self.rx_reset.eq(1),
                NextState("RESET_RX")
            )
        )
        fsm.act("RESET_RX",
            If(trx.ready,
                NextState("READY")
            )
        )

    def us(self, t):
        clk_period_us = 1e6/self.clk_freq
        return ceil(t/clk_period_us)

# LiteSATAPHYLinkMonitor ---------------------------------------------------------------------------

class LiteSATAPHYLinkMonitor(LiteXModule):
    """Debounced link up/down events derived from the PHY ready signal.

    link_up rises as soon as ready is asserted (ready already includes the controller's stability
    time) and falls only once ready has stayed low for down_cycles, so the short re-initializations
    performed by the controller (misalignment, idle retries) do not generate events while a device
    unplug does. connect/disconnect are single-cycle pulses (EventSourcePulse compatible).
    """
    def __init__(self, ready, down_cycles):
        self.link_up    = Signal()
        self.connect    = Signal()
        self.disconnect = Signal()

        # # #

        self.timer = timer = WaitTimer(down_cycles)
        link_up_d = Signal()
        self.comb += timer.wait.eq(~ready)
        self.sync += [
            If(ready,
                self.link_up.eq(1)
            ).Elif(timer.done,
                self.link_up.eq(0)
            ),
            link_up_d.eq(self.link_up),
            self.connect.eq(self.link_up & ~link_up_d),
            self.disconnect.eq(~self.link_up & link_up_d),
        ]

# Link event types ---------------------------------------------------------------------------------

LINK_EVENT_TRANSIENT  = 0b00 # Ready low episode shorter than the threshold (internal retry).
LINK_EVENT_DISCONNECT = 0b01 # Ready low for at least the threshold: the debounced link went down.
LINK_EVENT_RECOVERY   = 0b10 # Ready high again after a disconnect: the debounced link came back.

# LiteSATAPHYLinkEventLogger -----------------------------------------------------------------------

class LiteSATAPHYLinkEventLogger(LiteXModule):
    """Timestamped history of the real link episodes, independent of the debounced link semantics.

    The debounced :class:`LiteSATAPHYLinkMonitor` hides short re-initializations of the controller
    on purpose, so a quick glitch and a full unplug look identical to software polling `link_up`
    once both are over. This module instead watches the raw `ready` and keeps, in a FWFT FIFO of
    configurable depth, one record per ready-low episode and each recovery after a confirmed
    disconnect:

    - ``TRANSIENT``:  `ready` went low and came back before the threshold was reached. The debounced
      `link_up` never fell and no connect/disconnect pulse was emitted.
    - ``DISCONNECT``: the episode reached the threshold captured when it started. The debounced
      `link_up` then falls and the monitor-style `disconnect` pulse follows.
    - ``RECOVERY``:   `ready` rose again after a ``DISCONNECT``. The debounced `link_up` rises back
      and the `connect` pulse follows; the record carries the outage duration.

    The two ends of an outage that recovers exactly on its threshold cycle are held in independent
    pending flags and emitted over two consecutive cycles, so a short outage can never overwrite the
    record of a longer one. Each record carries its sequence number (assigned to every event,
    including ones dropped on FIFO overflow), the `ready` and debounced `link_up` levels observed at
    emission, its duration in cycles, the threshold value the episode was judged against (latched on
    the falling edge, so a threshold reconfiguration during an outage does not retroactively change
    its classification) and an overflow flag. Reading the FIFO is purely a pop: it never
    back-pressures the datapath, a full FIFO drops new events (counted in `dropped`, with gaps in the
    sequence numbers) and the FWFT head stays stable between two pops, so slow software reads a
    consistent snapshot without having to catch a specific clock edge.
    """
    def __init__(self, ready, threshold, depth=16, seq_width=12):
        self.ready       = ready
        self.threshold   = threshold
        self.clear       = Signal() # Strobe: flush the FIFO and reset the counters (not the cycle counter).
        self.pop         = Signal() # Strobe: pop the head record of the FIFO.

        # Debounced link state and single-cycle pulses, identical in timing to LiteSATAPHYLinkMonitor.
        self.link_up    = Signal()
        self.connect    = Signal()
        self.disconnect = Signal()

        # FIFO status / counters.
        self.level       = Signal(max=depth + 1)
        self.overflow    = Signal() # Strobe: an event could not be written (FIFO full).
        self.dropped     = Signal(32)
        self.event_count = Signal(32) # Events emitted since the last clear, including dropped ones.
        self.cycle       = Signal(32) # Free-running cycle counter, wraps naturally.

        # Head record snapshot (stable between two pops; zeros when the FIFO is empty).
        self.head_valid  = Signal()
        self.head_seq    = Signal(seq_width)
        self.head_type   = Signal(2)
        self.head_ready  = Signal()
        self.head_link   = Signal()
        self.head_cycles = Signal(32)
        self.head_limit  = Signal(32)
        self.head_ovf    = Signal()

        # # #

        # Event record layout.
        layout = [
            ("seq",      seq_width),
            ("type",     2),
            ("ready",    1),
            ("link_up",  1),
            ("duration", 32),
            ("threshold",32),
            ("overflow", 1),
        ]
        width = sum(s for _, s in layout)

        # FWFT FIFO, clearable: a clear flushes its storage and resets the write/read logic.
        self.fifo = fifo = ResetInserter()(SyncFIFO(width, depth))
        self.comb += fifo.reset.eq(self.clear)

        # Free-running cycle counter (intentionally untouched by clear).
        self.sync += self.cycle.eq(self.cycle + 1)

        # Ready edge detection.
        ready_d = Signal()
        self.sync += ready_d.eq(ready)
        ready_fall = Signal()
        ready_rise = Signal()
        self.comb += [
            ready_fall.eq(~ready & ready_d),
            ready_rise.eq(ready & ~ready_d),
        ]

        # Episode FSM. ARMED only after the first ready rise, so the power-up wait for the device is
        # not logged as a disconnect.
        armed         = Signal()
        in_episode    = Signal()
        in_episode_d  = Signal() # in_episode delayed one cycle, across the closing rising edge.
        down_count    = Signal(32) # Cycles spent low in the current episode (counts the 1st low).
        episode_limit = Signal(32) # Threshold latched when the episode started.

        # Episode state: open on the falling edge, closed on the rising edge. The register still
        # reads as open during the very cycle of the rise; in_episode_d carries the open state over
        # that closing edge so it is still observable combinationally.
        self.sync += [
            in_episode_d.eq(in_episode),
            If(~armed,
                in_episode.eq(0),
            ).Elif(ready_fall,
                in_episode.eq(1),
            ).Elif(ready_rise,
                in_episode.eq(0),
            ),
        ]

        self.sync += [
            If(ready,
                armed.eq(1),
            ),
            # Latch the conditions of the round when the episode starts.
            If(ready_fall,
                episode_limit.eq(threshold),
                down_count.eq(1),
            ).Elif(in_episode & ~ready,
                down_count.eq(down_count + 1),
            ),
        ]

        # The threshold is crossed when the down count reaches the latched limit. `episode_active`
        # is combinational on the registered in_episode OR the rising edge that closes it (gated by
        # the previous open state), so it stays true on the exact cycle an episode ends: an outage of
        # at least `limit` low cycles that recovers on its threshold cycle is still classified as a
        # disconnect, not a transient. A rising edge with no open episode never counts.
        episode_active = Signal()
        self.comb += episode_active.eq(in_episode | (ready_rise & in_episode_d))
        limit_crossed = Signal()
        self.comb += limit_crossed.eq(episode_active & (down_count >= episode_limit))

        # Debounced link state, structurally identical to LiteSATAPHYLinkMonitor: link_up falls the
        # cycle after the threshold crossing and the disconnect pulse fires on the next cycle. The
        # DISCONNECT event below is emitted on that same link_up edge, so event and pulse timing are
        # always identical to the standalone monitor.
        link_up_d = Signal()
        self.sync += [
            If(ready,
                self.link_up.eq(1),
            ).Elif(limit_crossed,
                self.link_up.eq(0),
            ),
            link_up_d.eq(self.link_up),
            self.connect.eq(self.link_up & ~link_up_d),
            self.disconnect.eq(~self.link_up & link_up_d),
        ]

        # Event generation, one record per cycle. Two independent edge flags queue the ends of an
        # episode: a DISCONNECT when the threshold is crossed, and a RECOVERY (or TRANSIENT) when the
        # episode closes. If an outage ends exactly on its threshold cycle both flags are set on the
        # same edge and drain over two cycles, so neither identity is lost and the FIFO write path
        # stays a single write per cycle. `crossed` latches that the current/last episode reached its
        # threshold (combinationally extended through the closing edge by limit_crossed).
        crossed = Signal()
        self.sync += [
            If(ready_fall,
                crossed.eq(0),
            ).Elif(limit_crossed,
                crossed.eq(1),
            ),
        ]
        crossed_now = Signal()
        self.comb += crossed_now.eq(crossed | limit_crossed)

        # Edge requests of the current clock.
        req_disconnect = Signal()
        req_recovery   = Signal()
        req_transient  = Signal()
        self.comb += [
            req_disconnect.eq(armed & limit_crossed & ~crossed),
            req_recovery.eq(  armed & ready_rise & episode_active & crossed_now),
            req_transient.eq( armed & ready_rise & episode_active & ~crossed_now),
        ]

        # Held until emitted. DISCONNECT has priority when both are pending (it is the earlier
        # occurrence); the RECOVERY then drains the following cycle. A request arriving the same
        # cycle a higher-priority flag is consumed must not be cleared by that consumption.
        pend_disconnect = Signal()
        pend_recovery   = Signal()
        pend_transient  = Signal()
        self.sync += [
            If(self.clear,
                pend_disconnect.eq(0),
                pend_recovery.eq(0),
                pend_transient.eq(0),
            ).Else(
                If(req_disconnect, pend_disconnect.eq(1)),
                If(req_recovery,   pend_recovery.eq(1)),
                If(req_transient,  pend_transient.eq(1)),
                # Consume the highest-priority pending event each cycle, unless a fresh request for
                # that same flag arrives this cycle (then it simply stays set).
                If(pend_disconnect & ~req_disconnect,
                    pend_disconnect.eq(0),
                ).Elif(pend_recovery & ~req_recovery,
                    pend_recovery.eq(0),
                ).Elif(pend_transient & ~req_transient,
                    pend_transient.eq(0),
                ),
            ),
        ]

        is_disconnect = Signal()
        is_transient  = Signal()
        is_recovery   = Signal()
        self.comb += [
            is_disconnect.eq(pend_disconnect),
            is_recovery.eq(  ~pend_disconnect & pend_recovery),
            is_transient.eq( ~pend_disconnect & ~pend_recovery & pend_transient),
        ]
        event = is_disconnect | is_transient | is_recovery
        event_type = Signal(2)
        self.comb += [
            If(is_disconnect,
                event_type.eq(LINK_EVENT_DISCONNECT),
            ).Elif(is_transient,
                event_type.eq(LINK_EVENT_TRANSIENT),
            ).Else(
                event_type.eq(LINK_EVENT_RECOVERY),
            ),
        ]

        # Sequence number: every event takes one, even when the FIFO cannot store it. Reset by clear
        # so a fresh history starts at sequence 0.
        seq = Signal(seq_width)
        self.sync += If(self.clear,
            seq.eq(0),
        ).Elif(event,
            seq.eq(seq + 1),
        )

        # Sticky overflow: once an event has been dropped, every record written afterwards carries
        # the flag (until clear), so software reading a record can tell that earlier history was lost
        # even if the FIFO has since been drained.
        overflow_latched = Signal()
        self.sync += [
            If(self.clear,
                overflow_latched.eq(0),
            ).Elif(event & ~fifo.writable,
                overflow_latched.eq(1),
            ),
        ]

        # FIFO write / overflow accounting. Records are packed into a flat word (raw migen FIFO).
        record = Record(layout)
        self.comb += [
            record.seq.eq(seq),
            record.type.eq(event_type),
            record.ready.eq(ready),
            record.link_up.eq(link_up_d),
            # down_count holds the exact outage length for TRANSIENT/RECOVERY; for a DISCONNECT it
            # is the count observed at the link_up edge (threshold when ready stayed low).
            record.duration.eq(down_count),
            record.threshold.eq(episode_limit),
            record.overflow.eq(overflow_latched),
        ]
        packed = Signal(width)
        self.comb += [
            packed.eq(record.raw_bits()),
            fifo.din.eq(packed),
            fifo.we.eq(event & fifo.writable),
            self.overflow.eq(event & ~fifo.writable),
        ]
        self.sync += [
            If(self.clear,
                self.dropped.eq(0),
                self.event_count.eq(0),
            ).Else(
                If(event,
                    self.event_count.eq(self.event_count + 1),
                ),
                If(self.overflow,
                    self.dropped.eq(self.dropped + 1),
                ),
            ),
            self.level.eq(fifo.level),
            fifo.re.eq(self.pop & fifo.readable),
        ]

        # Unpack the FWFT head word into a record.
        head = Record(layout)
        self.comb += head.raw_bits().eq(fifo.dout)

        # Head snapshot: the FWFT output stays stable as long as software does not pop (a pop only
        # advances the read pointer), so reads are plain pops, never block and cannot catch a
        # half-updated word.
        self.comb += [
            self.head_valid.eq(fifo.readable),
            self.head_seq.eq(head.seq),
            self.head_type.eq(head.type),
            self.head_ready.eq(head.ready),
            self.head_link.eq(head.link_up),
            self.head_cycles.eq(head.duration),
            self.head_limit.eq(head.threshold),
            self.head_ovf.eq(head.overflow),
        ]
