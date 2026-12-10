#
# This file is part of LiteHyperBus
#
# SPDX-License-Identifier: BSD-2-Clause

from migen import *
from migen.fhdl.bitcontainer import log2_int

from litex.soc.interconnect import wishbone

from litehyperbus.frontend.ring_fifo import RingFIFO

# ReadBurstFrontend --------------------------------------------------------------------------------

class ReadBurstFrontend(Module):
    """Bounded outstanding-read burst frontend.

    Sits between a Wishbone master and a simple valid/ready native HyperRAM port.  It turns the
    (potentially pipelined) Wishbone accesses into an ordered request stream and adds:

    - A bounded table of in-flight (outstanding) accesses implemented as a register-ring FIFO.
      A response is only considered successful when the native port actually hands it back; an
      address being adjacent or equal to a previous one is never taken as a substitute for
      completion.  Each accepted read gets a free running sequence tag, so reads whose data is
      identical or adjacent are still counted independently.
    - Linear burst window handling.  Sequential accesses inside the same address window keep the
      physical command open; a crossing closes the burst and a fixed, bounded number of idle
      cycles (one wait segment at most) is inserted before the next independent command.  A word
      that has not been acknowledged is never reported as delivered.
    - A non-intrusive observation FIFO recording every completed read together with its sequence
      tag on the read side, in the same cycle as the valid response.  Back-pressure on the
      observation port never stalls or drops beats on the main channel: an over-capacity record
      is dropped and a deterministic, sticky overflow flag is raised instead.

    Parameters
    ----------
    depth : int
        Maximum number of outstanding accesses.  Must be 4 or 8.
    obs_depth : int
        Observation FIFO depth, in completed-read records.
    window_words : int
        Default linear burst window size, in words (power of two).  Accesses crossing a window
        boundary terminate the current burst.
    gap_cycles : int
        Fixed idle cycles inserted between two physical commands separated by a burst boundary.
    data_width, adr_width : int
        Wishbone data and address widths (word addressed).
    """

    def __init__(self, depth=4, obs_depth=None, window_words=16, gap_cycles=1,
                 data_width=32, adr_width=30):
        if depth not in (4, 8):
            raise ValueError("Only outstanding depths of 4 or 8 are supported.")
        if gap_cycles < 1:
            raise ValueError("gap_cycles must be at least one wait segment.")
        if obs_depth is None:
            obs_depth = depth

        tag_width   = log2_int(depth) + 2
        window_bits = log2_int(window_words)

        # Wishbone slave port.
        self.bus = bus = wishbone.Interface(data_width=data_width, adr_width=adr_width)

        # Native request port (frontend -> core).
        self.req = Record([
            ("valid", 1),
            ("addr",  adr_width),
            ("write", 1),
            ("wdata", data_width),
            ("sel",   data_width//8),
            ("burst", 1),
        ])
        self.req_ready = Signal()

        # Native response port (core -> frontend).
        self.rsp = Record([
            ("valid", 1),
            ("rdata", data_width),
        ])
        self.rsp_ready = Signal()

        # Observation port (completed reads, read side).
        self.obs = Record([
            ("valid", 1),
            ("tag",   tag_width),
            ("data",  data_width),
        ])
        self.obs_ready          = Signal()
        self.obs_level          = Signal(max=obs_depth + 1)
        self.obs_overflow       = Signal()
        self.obs_overflow_clear = Signal()

        # Runtime configuration (a change only applies to the next freshly opened command).
        self.cfg_apply  = Signal()
        self.cfg_window = Signal(window_bits + 1)

        # Status.
        self.outstanding = Signal(max=depth + 1)
        self.boundary    = Signal()
        self.in_gap      = Signal()

        # # #

        # Outstanding access table: one entry per accepted native request, consumed in order.
        entry_layout = [("we", 1), ("tag", tag_width)]
        entry_width  = sum(width for _, width in entry_layout)
        self.submodules.out_fifo = out_fifo = RingFIFO(width=entry_width, depth=depth)
        out_entry = Record(entry_layout)
        self.comb += out_entry.raw_bits().eq(out_fifo.dout)
        head_is_read = ~out_entry.we

        # Observation FIFO: {tag, data} for each completed read.
        obs_layout = [("tag", tag_width), ("data", data_width)]
        obs_width  = tag_width + data_width
        self.submodules.obs_fifo = obs_fifo = RingFIFO(width=obs_width, depth=obs_depth)
        obs_dout = Record(obs_layout)
        self.comb += obs_dout.raw_bits().eq(obs_fifo.dout)

        # Sequence tags, independent of data values.
        issue_tag = Signal(tag_width)

        # Burst/window bookkeeping.
        burst_active = Signal()
        last_addr    = Signal(adr_width)
        last_we      = Signal()
        window_base  = Signal(adr_width)
        active_mask  = Signal(adr_width, reset=window_words - 1)
        pending_mask = Signal(adr_width, reset=window_words - 1)

        # issue_block marks that the beat currently on the bus has been accepted and is awaiting
        # its response.  Set when a request fires, cleared on the registered edge of the response
        # so a still-held address is never re-fired.  The FIFO room check independently bounds how
        # many further beats may be accepted while the master advances the address.
        issue_block = Signal()
        accepted_addr = Signal(adr_width)
        rsp_done = Signal()

        # Fixed inter-command gap timer / FSM.
        gap_left = Signal(max=gap_cycles + 1)
        in_gap   = Signal()

        bus_active = bus.cyc & bus.stb

        # A configuration change is stored and only adopted when a new physical command opens.
        self.sync += If(self.cfg_apply,
            pending_mask.eq((1 << self.cfg_window) - 1)
        )

        # Continuation: sequential, same direction, inside the open address window.
        same_window  = Signal()
        sequential   = Signal()
        can_continue = Signal()
        self.comb += [
            same_window.eq((bus.adr & ~active_mask) == (window_base & ~active_mask)),
            sequential.eq(bus.adr == (last_addr + 1)),
            can_continue.eq(burst_active & sequential & same_window & (bus.we == last_we)),
        ]

        # Native response consumed in order for the head entry.  The pop never feeds back into the
        # FIFO level (a response can only target a recorded entry), avoiding a settle loop.
        rsp_fire = Signal()
        self.comb += rsp_fire.eq(self.rsp.valid)

        # The held accepted beat blocks while that exact address remains on the bus.  When the
        # master advances to another address it is a new beat and is accepted as long as the table
        # has room, letting several outstanding beats build up; an identical next beat is only
        # accepted once the previous one's response has returned and the master re-presents it.
        held_same = issue_block & (bus.adr == accepted_addr)
        accept = bus_active & ~held_same & out_fifo.writable & ~in_gap

        # A firing request that cannot continue an open burst crosses a boundary.
        req_fire     = Signal()
        boundary_now = Signal()
        self.comb += [
            req_fire.eq(accept & self.req_ready),
            boundary_now.eq(req_fire & burst_active & ~can_continue),
            self.boundary.eq(boundary_now),
            self.req.valid.eq(accept),
            self.req.addr.eq(bus.adr),
            self.req.write.eq(bus.we),
            self.req.wdata.eq(bus.dat_w),
            self.req.sel.eq(bus.sel),
            self.req.burst.eq(can_continue),
            out_fifo.we.eq(req_fire),
            out_fifo.din.eq(Cat(bus.we, issue_tag)),
            self.outstanding.eq(out_fifo.level),
        ]

        # Response consumed in order for the head entry.
        self.comb += [
            self.rsp_ready.eq(rsp_fire),
            bus.ack.eq(rsp_fire),
            bus.dat_r.eq(self.rsp.rdata),
            out_fifo.re.eq(rsp_fire),
        ]

        # Observation record, valid in the same cycle as the acknowledged read response.
        obs_fire = Signal()
        self.comb += [
            obs_fire.eq(rsp_fire & head_is_read),
            obs_fifo.din.eq(Cat(out_entry.tag, self.rsp.rdata)),
            obs_fifo.we.eq(obs_fire & obs_fifo.writable),
            self.obs.valid.eq(obs_fifo.readable),
            self.obs.tag.eq(obs_dout.tag),
            self.obs.data.eq(obs_dout.data),
            obs_fifo.re.eq(self.obs.valid & self.obs_ready),
            self.obs_level.eq(obs_fifo.level),
        ]

        # Sticky overflow; never back-pressures the main channel.
        self.sync += [
            If(self.obs_overflow_clear,
                self.obs_overflow.eq(0)
            ).Elif(obs_fire & ~obs_fifo.writable,
                self.obs_overflow.eq(1)
            )
        ]

        # Sequential state updates.
        self.sync += [
            # Register the response so a multi-cycle valid pulse clears the pending beat once.
            rsp_done.eq(rsp_fire),

            # Pending while the accepted beat awaits its response; clear the cycle after it.
            If(req_fire,
                issue_block.eq(1),
                accepted_addr.eq(bus.adr)
            ).Elif(rsp_done,
                issue_block.eq(0)
            ),

            # Burst/window bookkeeping and sequence tagging on accepted requests.
            If(req_fire,
                last_addr.eq(bus.adr),
                last_we.eq(bus.we),
                If(~burst_active,
                    # New physical command: adopt the pending configuration here.
                    burst_active.eq(1),
                    window_base.eq(bus.adr),
                    active_mask.eq(pending_mask),
                ),
                If(~bus.we,
                    issue_tag.eq(issue_tag + 1)
                ),
            ),
        ]

        # Fixed gap: when a boundary is crossed, end the burst and wait one bounded segment
        # before the next independent command is issued.
        self.sync += [
            If(boundary_now,
                in_gap.eq(1),
                gap_left.eq(gap_cycles - 1),
                burst_active.eq(0),
            ).Elif(in_gap,
                If(gap_left == 0,
                    in_gap.eq(0)
                ).Else(
                    gap_left.eq(gap_left - 1)
                )
            )
        ]
        self.comb += self.in_gap.eq(in_gap)
