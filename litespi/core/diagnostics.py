#
# This file is part of LiteSPI
#
# SPDX-License-Identifier: BSD-2-Clause

from migen import *

from litex.gen import *

from litex.soc.interconnect.csr import *

# Record statuses ----------------------------------------------------------------------------------

DIAG_STATUS_DONE      = 0 # The bus access completed (ack) while the record was open.
DIAG_STATUS_CANCELLED = 1 # The requester withdrew the access before it completed.
DIAG_STATUS_LOST      = 2 # The record could not be kept: the table was full (reported in lost/overflow).

# LiteSPIMMAPDiagnostics ---------------------------------------------------------------------------

class LiteSPIMMAPDiagnostics(LiteXModule):
    """Passive diagnostics for the LiteSPIMMAP read path.

    Observes one bus read access at a time and records, per access and relative to its start (no
    free-running timestamps, so reported times do not grow with the bus uptime):

    - ``wait``:     cycles from the bus request to the PHY accepting the command/request,
    - ``response``: cycles from the command acceptance to the data response of the PHY,
    - ``complete``: cycles from the data response to the bus completion (ack).

    Each bus access gets its own record, including the words of a continued burst that reuse one
    serial transaction. Counters saturate instead of wrapping. A record closes with one of the
    ``DIAG_STATUS_*`` statuses; a response that arrives for one access can never close the record
    of another address, since a record only opens when the MMAP accepts the request.

    The table holds ``depth`` records waiting for software. When it is full, new records are
    dropped: ``lost`` counts them (saturating), ``overflow`` sticks and ``lost_address`` keeps the
    last dropped address; the observed bus is never stalled. The observer only reads signals of
    the main path and never drives it, so enabling it does not change the transfer timing.

    Parameters
    ----------
    bus : Interface
        Observed Wishbone bus of the MMAP core.

    start, command, response, complete : Signal
        Tap pulses of the MMAP core: read request accepted (address taken from the bus), PHY
        accepted the command/request, data response arrived, bus access completed.

    depth : int
        Number of records waiting for software (power of two).

    counter_bits : int
        Width of the phase and loss counters (saturating).
    """
    def __init__(self, bus, start, command, response, complete, depth=8, counter_bits=16):
        assert depth & (depth - 1) == 0 # Power of two: the write pointer wraps naturally.

        self.control = control = CSRStorage(fields=[
            CSRField("enable", size=1, reset=0, description="Enable the diagnostics recording."),
            CSRField("clear",  size=1, reset=0, description="Clear the records and the loss counters (write 1, then 0)."),
        ])
        self.index        = CSRStorage(bits_for(depth - 1), description="Record table index selected for readback.")
        self.count        = CSRStatus(bits_for(depth), description="Number of valid records in the table.")
        self.lost         = CSRStatus(counter_bits, description="Saturating count of records dropped while the table was full.")
        self.overflow     = CSRStatus(1, description="Sticky flag: records were dropped since the last clear.")
        self.lost_address = CSRStatus(32, description="Bus address of the last dropped record (status DIAG_STATUS_LOST).")
        self.entry_address  = CSRStatus(32, description="Bus address of the selected record.")
        self.entry_wait     = CSRStatus(counter_bits, description="Cycles from the bus request to the PHY command acceptance.")
        self.entry_response = CSRStatus(counter_bits, description="Cycles from the command acceptance to the data response.")
        self.entry_complete = CSRStatus(counter_bits, description="Cycles from the data response to the bus completion.")
        self.entry_status   = CSRStatus(2, description="Status of the selected record (DIAG_STATUS_*).")

        enable = control.fields.enable
        clear  = control.fields.clear

        # Record table.
        addresses = Array([Signal(32)           for _ in range(depth)])
        waits     = Array([Signal(counter_bits) for _ in range(depth)])
        responses = Array([Signal(counter_bits) for _ in range(depth)])
        completes = Array([Signal(counter_bits) for _ in range(depth)])
        statuses  = Array([Signal(2)            for _ in range(depth)])

        wp         = Signal(bits_for(depth))
        count      = Signal(bits_for(depth))
        lost_count = Signal(counter_bits)
        overflow   = Signal()
        lost_addr  = Signal(32)

        # Readback: combinational mux on the selected index.
        self.comb += [
            self.count.status.eq(count),
            self.lost.status.eq(lost_count),
            self.overflow.status.eq(overflow),
            self.lost_address.status.eq(lost_addr),
            self.entry_address.status.eq(addresses[self.index.storage]),
            self.entry_wait.status.eq(waits[self.index.storage]),
            self.entry_response.status.eq(responses[self.index.storage]),
            self.entry_complete.status.eq(completes[self.index.storage]),
            self.entry_status.status.eq(statuses[self.index.storage]),
        ]

        # Current record.
        addr_reg     = Signal(len(bus.adr))
        wait_cnt     = Signal(counter_bits)
        response_cnt = Signal(counter_bits)
        complete_cnt = Signal(counter_bits)

        finalize        = Signal()
        finalize_status = Signal(2)

        req = bus.cyc & bus.stb & ~bus.we

        # A full table drops records and reports the loss; it never stalls the observed bus.
        self.sync += [
            If(clear,
                wp.eq(0),
                count.eq(0),
                lost_count.eq(0),
                overflow.eq(0),
            ).Elif(finalize,
                If(count < depth,
                    addresses[wp].eq(addr_reg),
                    waits[wp].eq(wait_cnt),
                    responses[wp].eq(response_cnt),
                    completes[wp].eq(complete_cnt),
                    statuses[wp].eq(finalize_status),
                    wp.eq(wp + 1),
                    count.eq(count + 1),
                ).Else(
                    If(lost_count != 2**counter_bits - 1,
                        lost_count.eq(lost_count + 1),
                    ),
                    overflow.eq(1),
                    lost_addr.eq(addr_reg),
                )
            )
        ]

        def sat_inc(counter):
            return If(counter != 2**counter_bits - 1, NextValue(counter, counter + 1))

        self.fsm = fsm = FSM(reset_state="IDLE")
        fsm.act("IDLE",
            If(enable & req,
                NextValue(addr_reg, bus.adr),
                NextValue(wait_cnt, 0),
                NextValue(response_cnt, 0),
                NextValue(complete_cnt, 0),
                # The MMAP may accept the request in the same cycle it appears; otherwise wait
                # for it (the core may still be busy with a previous access or a WIP poll).
                If(start,
                    NextState("WAIT-CMD"),
                ).Else(
                    NextState("PENDING"),
                )
            )
        )
        fsm.act("PENDING",
            sat_inc(wait_cnt),
            If(start,
                NextState("WAIT-CMD"),
            ).Elif(~req,
                finalize.eq(1),
                finalize_status.eq(DIAG_STATUS_CANCELLED),
                NextState("IDLE"),
            )
        )
        fsm.act("WAIT-CMD",
            sat_inc(wait_cnt),
            If(complete,
                finalize.eq(1),
                finalize_status.eq(DIAG_STATUS_DONE),
                NextState("IDLE"),
            ).Elif(~req,
                finalize.eq(1),
                finalize_status.eq(DIAG_STATUS_CANCELLED),
                NextState("IDLE"),
            ).Elif(command,
                NextState("WAIT-RSP"),
            )
        )
        fsm.act("WAIT-RSP",
            sat_inc(response_cnt),
            If(complete,
                finalize.eq(1),
                finalize_status.eq(DIAG_STATUS_DONE),
                NextState("IDLE"),
            ).Elif(~req,
                finalize.eq(1),
                finalize_status.eq(DIAG_STATUS_CANCELLED),
                NextState("IDLE"),
            ).Elif(response,
                NextState("WAIT-DONE"),
            )
        )
        fsm.act("WAIT-DONE",
            sat_inc(complete_cnt),
            If(complete,
                finalize.eq(1),
                finalize_status.eq(DIAG_STATUS_DONE),
                NextState("IDLE"),
            ).Elif(~req,
                finalize.eq(1),
                finalize_status.eq(DIAG_STATUS_CANCELLED),
                NextState("IDLE"),
            )
        )
