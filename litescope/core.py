#
# This file is part of LiteScope.
#
# Copyright (c) 2016-2026 Florent Kermarrec <florent@enjoy-digital.fr>
# Copyright (c) 2018 bunnie <bunnie@kosagi.com>
# Copyright (c) 2016 Tim 'mithro' Ansell <mithro@mithis.com>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *
from migen.genlib.cdc import MultiReg, PulseSynchronizer
from migen.fhdl.structure import _Slice

from litex.gen import *
from litex.gen.genlib.misc import WaitTimer

from litex.build.tools import write_to_file

from litex.soc.interconnect.csr import *

from litex.soc.cores.gpio   import GPIOInOut
from litex.soc.interconnect import stream

# LiteScope IO -------------------------------------------------------------------------------------

class LiteScopeIO(LiteXModule):
    def __init__(self, data_width):
        self.data_width = data_width
        self.input  = Signal(data_width)
        self.output = Signal(data_width)

        # # #

        self.gpio = GPIOInOut(self.input, self.output)

    def get_csrs(self):
        return self.gpio.get_csrs()

# LiteScope Analyzer Constants/Layouts -------------------------------------------------------------

def core_layout(data_width):
    return [("data", data_width), ("hit", 1)]

# Numeric trigger contracts / result codes ---------------------------------------------------------

NUMERIC_MODE_EQUAL = 0
NUMERIC_MODE_LOWER = 1   # value >= lower bound
NUMERIC_MODE_UPPER = 2   # value <= upper bound
NUMERIC_MODE_RANGE = 3   # lower bound <= value <= upper bound

NUMERIC_STATE_BELOW_LOWER = 0
NUMERIC_STATE_AT_LOWER    = 1
NUMERIC_STATE_IN_RANGE    = 2
NUMERIC_STATE_AT_UPPER    = 3
NUMERIC_STATE_ABOVE_UPPER = 4
NUMERIC_STATE_EQUAL       = 5
NUMERIC_STATE_ABOVE_BOUND = 6
NUMERIC_STATE_INVALID     = 7

NUMERIC_EVENT_PENDING  = 1 << 0
NUMERIC_EVENT_OVERFLOW = 1 << 1
NUMERIC_EVENT_INVALID  = 1 << 2
NUMERIC_EVENT_ENABLED  = 1 << 3


def numeric_contract_value(value, width, signed):
    """Interpret a packed field value with the requested numeric contract.

    The gateware keeps the raw bit pattern and performs the ordering comparison
    with a sign-bit flip for signed fields. This helper is used by software and
    tests to decode the same event payload.
    """
    mask = (1 << width) - 1
    raw = int(value) & mask
    if signed and raw & (1 << (width - 1)):
        return raw - (1 << width)
    return raw


# LiteScope Analyzer Trigger -----------------------------------------------------------------------

class _Trigger(LiteXModule):
    def __init__(self, data_width, depth=16, event_depth=8, group_width=1, group=None):
        self.sink   = sink   = stream.Endpoint(core_layout(data_width))
        self.source = source = stream.Endpoint(core_layout(data_width))

        self.enable = CSRStorage()
        self.done   = CSRStatus()

        self.mem_write = CSR()
        self.mem_mask  = CSRStorage(data_width)
        self.mem_value = CSRStorage(data_width)
        self.mem_full  = CSRStatus()

        # Optional signed/unsigned numeric comparator and bounded event log. The
        # default mask/value sequence below is unchanged when numeric_enable is 0.
        self.numeric_enable       = CSRStorage(1, description="1: use the numeric comparator and record matching events.")
        self.numeric_signed       = CSRStorage(1, description="1: interpret the selected field as two's complement; 0: unsigned.")
        self.numeric_mode         = CSRStorage(2, description="0: equal, 1: at/above lower, 2: at/below upper, 3: inclusive range.")
        self.numeric_field_mask   = CSRStorage(data_width, reset=(1 << data_width) - 1, description="Mask of the observed field in the packed sample word.")
        self.numeric_field_shift  = CSRStorage(bits_for(data_width), description="Bit shift of the observed field before comparison.")
        self.numeric_threshold   = CSRStorage(data_width, description="Equality threshold in the field's numeric contract.")
        self.numeric_lower        = CSRStorage(data_width, description="Lower bound in the field's numeric contract.")
        self.numeric_upper        = CSRStorage(data_width, description="Upper bound in the field's numeric contract.")
        self.numeric_status       = CSRStatus(8, description="Numeric trigger status: pending, overflow, invalid and configuration.")
        self.numeric_event_count  = CSRStatus(16, description="Number of numeric matches observed since the last counter reset.")
        self.numeric_event_lost   = CSRStatus(16, description="Events dropped because the bounded event FIFO was not read in time.")
        self.numeric_event_sample  = CSRStatus(32, description="Zero-based sample position of the oldest queued event.")
        self.numeric_event_group  = CSRStatus(group_width, description="Observation group selected when the oldest queued event matched.")
        self.numeric_event_info    = CSRStatus(8, description="Oldest event code: result state, signedness and mode.")
        self.numeric_event_data   = CSRStatus(data_width, description="Full packed sample bitmap of the oldest queued event.")
        self.numeric_event_value  = CSRStatus(data_width, description="Field value of the oldest queued event, extended to data_width.")
        self.numeric_event_pop    = CSR(name="numeric_event_pop")
        self.numeric_event_clear  = CSR(name="numeric_event_clear")

        self.group = group if group is not None else Signal(group_width)

        # # #

        # Control re-synchronization.
        enable   = Signal()
        enable_d = Signal()
        self.specials += MultiReg(self.enable.storage, enable, "scope")
        self.sync.scope += enable_d.eq(enable)

        # Status re-synchronization.
        done = Signal()
        self.specials += MultiReg(done, self.done.status)

        # Memory and configuration.
        # Use a buffered AsyncFIFO so Mask/Value come from registers: the unbuffered FIFO's
        # output is the block RAM read port, whose clock-to-output delay would otherwise feed
        # the data_width-wide comparator and the consume handshake within a single scope cycle
        # and break timing as probes get wide.
        mem = stream.AsyncFIFO([("mask", data_width), ("value", data_width)], depth, buffered=True)
        mem = ClockDomainsRenamer({"write": "sys", "read": "scope"})(mem)
        self.submodules += mem
        self.comb += [
            mem.sink.valid.eq(self.mem_write.wr_stb),
            mem.sink.mask.eq(self.mem_mask.storage),
            mem.sink.value.eq(self.mem_value.storage),
            self.mem_full.status.eq(~mem.sink.ready)
        ]

        # Register Sink Data/Valid so the data_width-wide comparator sits between registers. The
        # probe stream is free-running (the Mux always asserts valid), so sampling it
        # unconditionally delays Data and Hit together by one cycle and preserves their
        # alignment (the trigger position within the capture is unchanged).
        sink_d = stream.Endpoint(core_layout(data_width))
        self.sync.scope += [
            sink_d.valid.eq(sink.valid),
            sink_d.data.eq(sink.data),
        ]
        self.comb += sink.ready.eq(1)

        # Numeric configuration crossing from sys CSRs into the scope domain.
        num_enable      = Signal()
        num_signed      = Signal()
        num_mode        = Signal(2)
        num_field_mask  = Signal(data_width)
        num_field_shift = Signal(bits_for(data_width))
        num_threshold   = Signal(data_width)
        num_lower       = Signal(data_width)
        num_upper       = Signal(data_width)
        self.specials += [
            MultiReg(self.numeric_enable.storage,      num_enable,      "scope"),
            MultiReg(self.numeric_signed.storage,      num_signed,      "scope"),
            MultiReg(self.numeric_mode.storage,        num_mode,        "scope"),
            MultiReg(self.numeric_field_mask.storage,  num_field_mask,  "scope"),
            MultiReg(self.numeric_field_shift.storage, num_field_shift, "scope"),
            MultiReg(self.numeric_threshold.storage,   num_threshold,   "scope"),
            MultiReg(self.numeric_lower.storage,        num_lower,       "scope"),
            MultiReg(self.numeric_upper.storage,         num_upper,       "scope"),
        ]

        # A write to numeric_event_clear crosses to scope and resets only the
        # finite accounting/position state; queued events are drained by pop.
        event_clear_ps = PulseSynchronizer("sys", "scope")
        self.submodules += event_clear_ps
        self.comb += event_clear_ps.i.eq(self.numeric_event_clear.wr_stb)
        event_clear = event_clear_ps.o

        # Bounded event log: scope writes matches, sys reads the oldest record.
        event_layout = [
            ("data",   data_width),
            ("value",  data_width),
            ("sample", 32),
            ("group",  group_width),
            ("info",   8),
        ]
        event_fifo = stream.AsyncFIFO(event_layout, event_depth, buffered=True)
        event_fifo = ClockDomainsRenamer({"write": "scope", "read": "sys"})(event_fifo)
        self.submodules += event_fifo

        event_sample_count = Signal(32)
        event_total_count  = Signal(16)
        event_lost_count   = Signal(16)
        event_overflow     = Signal()

        # Extract the configured packed field and map both numeric contracts to
        # unsigned ordering keys. Flipping the signed field's sign bit turns
        # two's-complement order into ordinary unsigned order; the comparator
        # therefore needs only one comparison style and no latch or signed
        # operator ambiguity.
        low_mask       = Signal(data_width)
        aligned_field  = Signal(data_width)
        sign_mask      = Signal(data_width)
        sample_key     = Signal(data_width)
        threshold_key  = Signal(data_width)
        lower_key      = Signal(data_width)
        upper_key      = Signal(data_width)
        field_value    = Signal(data_width)
        config_invalid = Signal()
        zero_key       = Constant(0, data_width)
        self.comb += [
            low_mask.eq(num_field_mask >> num_field_shift),
            aligned_field.eq((sink_d.data & num_field_mask) >> num_field_shift),
            sign_mask.eq(low_mask & ~(low_mask >> 1)),
            sample_key.eq(aligned_field ^ Mux(num_signed, sign_mask, zero_key)),
            threshold_key.eq((num_threshold & low_mask) ^ Mux(num_signed, sign_mask, zero_key)),
            lower_key.eq((num_lower & low_mask) ^ Mux(num_signed, sign_mask, zero_key)),
            upper_key.eq((num_upper & low_mask) ^ Mux(num_signed, sign_mask, zero_key)),
            field_value.eq(
                Mux(num_signed & (aligned_field & sign_mask != 0),
                    aligned_field | ~low_mask,
                    aligned_field)
            ),
            config_invalid.eq(
                (num_field_mask == 0) |
                (num_field_shift >= data_width) |
                ((num_mode == NUMERIC_MODE_RANGE) & (lower_key > upper_key))
            ),
        ]

        equal_match = sample_key == threshold_key
        lower_match = sample_key >= lower_key
        upper_match = sample_key <= upper_key
        range_match = (sample_key >= lower_key) & (sample_key <= upper_key)
        numeric_compare = Mux(
            num_mode == NUMERIC_MODE_EQUAL, equal_match,
            Mux(
                num_mode == NUMERIC_MODE_LOWER, lower_match,
                Mux(
                    num_mode == NUMERIC_MODE_UPPER, upper_match,
                    range_match
                )
            )
        )
        numeric_match = Signal()
        numeric_hit_q = Signal()
        self.comb += numeric_match.eq(
            num_enable & sink_d.valid & ~config_invalid & numeric_compare
        )
        self.sync.scope += numeric_hit_q.eq(numeric_match)

        at_lower     = sample_key == lower_key
        at_upper     = sample_key == upper_key
        below_lower  = sample_key < lower_key
        above_upper  = sample_key > upper_key
        state_code   = Signal(4)
        self.comb += [
            If(at_lower,
                state_code.eq(NUMERIC_STATE_AT_LOWER)
            ).Elif(at_upper,
                state_code.eq(NUMERIC_STATE_AT_UPPER)
            ).Elif(below_lower,
                state_code.eq(NUMERIC_STATE_BELOW_LOWER)
            ).Elif(above_upper,
                state_code.eq(NUMERIC_STATE_ABOVE_UPPER)
            ).Else(
                state_code.eq(NUMERIC_STATE_IN_RANGE)
            )
        ]
        lower_event_state = Mux(
            at_lower,
            Constant(NUMERIC_STATE_AT_LOWER, 4),
            Constant(NUMERIC_STATE_ABOVE_BOUND, 4),
        )
        upper_event_state = Mux(
            at_upper,
            Constant(NUMERIC_STATE_AT_UPPER, 4),
            Constant(NUMERIC_STATE_ABOVE_BOUND, 4),
        )
        event_state = Mux(
            num_mode == NUMERIC_MODE_EQUAL,
            Constant(NUMERIC_STATE_EQUAL, 4),
            Mux(
                num_mode == NUMERIC_MODE_LOWER,
                lower_event_state,
                Mux(
                    num_mode == NUMERIC_MODE_UPPER,
                    upper_event_state,
                    state_code,
                )
            )
        )
        event_info_value = Signal(8)
        self.comb += event_info_value.eq(Cat(
            event_state,
            num_signed,
            num_mode,
            config_invalid
        ))

        # Position is the zero-based sample presented to the comparator after
        # the synchronized trigger enable; it is frozen in the event record.
        self.sync.scope += [
            If(event_clear,
                event_sample_count.eq(0),
                event_total_count.eq(0),
                event_lost_count.eq(0),
                event_overflow.eq(0)
            ).Elif(enable & ~enable_d,
                event_sample_count.eq(0)
            ).Elif(sink_d.valid,
                event_sample_count.eq(event_sample_count + 1)
            ),
            If(numeric_match,
                event_total_count.eq(event_total_count + 1),
                If(~event_fifo.sink.ready,
                    event_overflow.eq(1),
                    If(event_lost_count != 0xffff,
                        event_lost_count.eq(event_lost_count + 1)
                    )
                )
            )
        ]

        overflow_sys = Signal()
        invalid_sys  = Signal()
        total_sys    = Signal(16)
        lost_sys     = Signal(16)
        self.specials += [
            MultiReg(event_overflow,     overflow_sys),
            MultiReg(config_invalid,     invalid_sys),
            MultiReg(event_total_count,  total_sys),
            MultiReg(event_lost_count,   lost_sys),
        ]

        status = self.numeric_status.status
        self.comb += [
            event_fifo.sink.valid.eq(numeric_match),
            event_fifo.sink.data.eq(sink_d.data),
            event_fifo.sink.value.eq(field_value),
            event_fifo.sink.sample.eq(event_sample_count),
            event_fifo.sink.group.eq(self.group),
            event_fifo.sink.info.eq(event_info_value),
            event_fifo.source.ready.eq(self.numeric_event_pop.wr_stb),

            self.numeric_event_sample.status.eq(event_fifo.source.sample),
            self.numeric_event_group.status.eq(event_fifo.source.group),
            self.numeric_event_info.status.eq(event_fifo.source.info),
            self.numeric_event_data.status.eq(event_fifo.source.data),
            self.numeric_event_value.status.eq(event_fifo.source.value),
            self.numeric_event_count.status.eq(total_sys),
            self.numeric_event_lost.status.eq(lost_sys),

            status[0].eq(event_fifo.source.valid),
            status[1].eq(overflow_sys),
            status[2].eq(invalid_sys),
            status[3].eq(self.numeric_enable.storage),
            status[4:6].eq(self.numeric_mode.storage),
            status[6].eq(self.numeric_signed.storage),
            status[7].eq(lost_sys != 0),
        ]

        # Hit and memory read/flush.
        # Flush pending terms on the falling edge of enable and stop as soon as the memory is
        # empty: a fixed-duration flush window (previous implementation) also ran from reset and
        # kept draining after the memory was already empty, silently consuming terms pushed
        # shortly after reset or re-arming - the capture then started with an empty term memory,
        # i.e. an immediate spurious trigger (easily hit with fast CSR transports).
        hit      = Signal()
        flushing = Signal()
        self.sync.scope += [
            If(~enable & enable_d,
                flushing.eq(1)
            ).Elif(~mem.source.valid,
                flushing.eq(0)
            )
        ]
        self.comb += [
            hit.eq((sink_d.data & mem.source.mask) == (mem.source.value & mem.source.mask)),
            mem.source.ready.eq((enable & sink_d.valid & hit) | flushing),
        ]

        # Output.
        # Done (all terms consumed) rises one cycle after the last term matched sink_d: delay
        # Data/Valid by one more cycle so Hit is set from the matching sample on (the trigger
        # sample is the first sample with Hit set).
        self.sync.scope += [
            source.valid.eq(sink_d.valid),
            source.data.eq(sink_d.data),
        ]
        self.comb += [
            # Done when all triggers have been consumed.
            done.eq(~mem.source.valid),
            # Numeric mode uses the one-cycle registered compare aligned with
            # the registered output sample. Mask/value mode keeps its exact
            # previous done-derived hit alignment.
            source.hit.eq(Mux(num_enable, numeric_hit_q, done))
        ]

# LiteScope Analyzer SubSampler --------------------------------------------------------------------

class _SubSampler(LiteXModule):
    def __init__(self, data_width, value_width=16):
        assert value_width >= 1

        self.sink   = sink   = stream.Endpoint(core_layout(data_width))
        self.source = source = stream.Endpoint(core_layout(data_width))

        self.value = CSRStorage(value_width)

        # # #

        value = Signal(value_width)
        self.specials += MultiReg(self.value.storage, value, "scope")

        counter = Signal(value_width)
        done    = Signal()
        self.sync.scope += \
            If(source.ready,
                If(done,
                    counter.eq(0)
                ).Elif(sink.valid,
                    counter.eq(counter + 1)
                )
            )

        self.comb += [
            done.eq(counter == value),
            sink.connect(source, omit={"valid"}),
            source.valid.eq(sink.valid & done)
        ]

# LiteScope Analyzer Run Length Encoder -----------------------------------------------------------

class _RLE(LiteXModule):
    def __init__(self, data_width, storage_width, length):
        assert length >= 2

        self.sink   = sink   = stream.Endpoint(core_layout(data_width))
        self.source = source = stream.Endpoint(core_layout(storage_width))

        self.enable = CSRStorage()
        self.external_enable = Signal(reset=1)
        self.flush = Signal()

        # # #

        enable = Signal()
        active_enable = Signal()
        self.specials += MultiReg(self.enable.storage, enable, "scope")
        self.comb += active_enable.eq(enable & self.external_enable)

        count_width  = bits_for(length - 1)
        marker_bit   = storage_width - 1
        max_count    = length - 1
        last_data    = Signal(data_width)
        pending_data = Signal(data_width)
        pending_hit  = Signal()
        count        = Signal(count_width)
        rle_data     = Signal(storage_width)

        self.comb += [
            rle_data[:count_width].eq(count),
            rle_data[marker_bit].eq(1),
        ]

        def emit_raw(data, hit):
            return [
                source.valid.eq(1),
                source.data.eq(data),
                source.hit.eq(hit),
            ]

        def emit_rle():
            return [
                source.valid.eq(1),
                source.data.eq(rle_data),
                source.hit.eq(1),
            ]

        fsm = FSM(reset_state="BYPASS")
        fsm = ClockDomainsRenamer("scope")(fsm)
        self.submodules += fsm

        fsm.act("BYPASS",
            source.valid.eq(sink.valid),
            source.data.eq(sink.data),
            source.hit.eq(sink.hit),
            sink.ready.eq(source.ready),
            If(sink.valid & source.ready & active_enable & sink.hit,
                NextValue(last_data, sink.data),
                NextState("RUN")
            )
        )
        # The probe stream does not stall (the Trigger always accepts samples): RUN consumes one
        # sample per cycle and emits at most one word per cycle. A new value after a run gives
        # two words (run, raw value): the raw value is emitted on the next cycle from Pending
        # (a run only grows on cycles that emit nothing, so Pending is free when a run ends).
        pending_valid = Signal()
        fsm.act("RUN",
            sink.ready.eq(1),
            If(~active_enable,
                NextValue(count, 0),
                NextValue(pending_valid, 0),
                NextState("BYPASS")
            ).Elif(self.flush & (count != 0),
                emit_rle(),
                NextValue(count, 0)
            ).Else(
                If(pending_valid,
                    emit_raw(pending_data, pending_hit)
                ),
                NextValue(pending_valid, 0),
                If(sink.valid,
                    If(sink.data == last_data,
                        If(count == max_count,
                            emit_rle(),
                            NextValue(count, 1)
                        ).Else(
                            NextValue(count, count + 1)
                        )
                    ).Else(
                        NextValue(last_data, sink.data),
                        If((count != 0) | pending_valid,
                            If(count != 0,
                                emit_rle()
                            ),
                            NextValue(count, 0),
                            NextValue(pending_data,  sink.data),
                            NextValue(pending_hit,   sink.hit),
                            NextValue(pending_valid, 1)
                        ).Else(
                            emit_raw(sink.data, sink.hit)
                        )
                    )
                )
            )
        )

# LiteScope Analyzer Mux ---------------------------------------------------------------------------

class _Mux(LiteXModule):
    def __init__(self, data_width, n):
        self.sinks  = sinks  = [stream.Endpoint(core_layout(data_width)) for i in range(n)]
        self.source = source = stream.Endpoint(core_layout(data_width))

        self.value = CSRStorage(bits_for(n))

        # # #

        value = Signal(bits_for(n))
        self.specials += MultiReg(self.value.storage, value, "scope")
        self.selected = value

        cases = {}
        for i in range(n):
            cases[i] = sinks[i].connect(source)
        # A value that is not a group (raw register write) selects group 0: with no stream
        # selected, the capture would never complete.
        cases["default"] = sinks[0].connect(source)
        self.comb += Case(value, cases)

# LiteScope Analyzer Storage -----------------------------------------------------------------------

class _Storage(LiteXModule):
    def __init__(self, data_width, depth):
        self.sink = sink = stream.Endpoint(core_layout(data_width))
        self.armed    = Signal()
        self.post_hit = Signal()
        self.flush = Signal()

        self.enable    = CSRStorage()
        self.done      = CSRStatus()

        self.length    = CSRStorage(bits_for(depth))
        self.offset    = CSRStorage(bits_for(depth))

        read_width = min(32, data_width)
        self.mem_level = CSRStatus(bits_for(depth))
        self.mem_data  = CSRStatus(read_width)

        # # #

        # Control re-synchronization.
        # Each rising edge of Enable toggles arm_req (sys); the scope domain sees the toggle (arm)
        # and returns it on arm_ack. A toggle is a level: it crosses even when Enable is only
        # cleared for a few sys cycles (run() writes 0 then 1) with a slower scope clock.
        enable_sys_d = Signal()
        arm_req      = Signal()
        arm_req_s    = Signal()
        arm_ack      = Signal()
        arm          = Signal()
        self.sync += [
            enable_sys_d.eq(self.enable.storage),
            If(self.enable.storage & ~enable_sys_d,
                arm_req.eq(~arm_req)
            )
        ]
        self.specials += MultiReg(arm_req, arm_req_s, "scope")
        self.sync.scope += arm_ack.eq(arm_req_s)
        self.comb += arm.eq(arm_req_s != arm_ack)

        length = Signal().like(self.length.storage)
        offset = Signal().like(self.offset.storage)
        self.specials += MultiReg(self.length.storage, length, "scope")
        self.specials += MultiReg(self.offset.storage, offset, "scope")

        # Status re-synchronization.
        # Done is masked from the rising edge of Enable until the arming has been seen by the
        # scope domain (plus one sys cycle, so that the re-synchronized Done has dropped): a read
        # of Done right after the arming does not report the previous capture.
        done        = Signal()
        done_sys    = Signal()
        arm_ack_sys = Signal()
        arm_ack_d   = Signal()
        level       = Signal().like(self.mem_level.status)
        self.specials += MultiReg(done, done_sys)
        self.specials += MultiReg(arm_ack, arm_ack_sys)
        self.specials += MultiReg(level, self.mem_level.status)
        self.sync += arm_ack_d.eq(arm_ack_sys)
        self.comb += self.done.status.eq(done_sys &
            ~(self.enable.storage & ~enable_sys_d) & # Rising edge of Enable.
            (arm_req == arm_ack_sys)               & # Arming not seen by the scope domain yet.
            (arm_ack_sys == arm_ack_d)               # Arming just seen, Done not dropped yet.
        )

        # Memory.
        mem = stream.SyncFIFO([("data", data_width)], depth, buffered=True)
        mem = ClockDomainsRenamer("scope")(mem)
        cdc = stream.AsyncFIFO([("data", data_width)], 4)
        cdc = ClockDomainsRenamer({"write": "scope", "read": "sys"})(cdc)
        self.submodules += mem, cdc

        self.comb += level.eq(mem.level)

        # Flush.
        mem_flush = WaitTimer(depth)
        mem_flush = ClockDomainsRenamer("scope")(mem_flush)
        self.submodules += mem_flush

        # Read-path flush: samples from a previous capture/drain can linger in the CDC FIFO and
        # read converter; drain them during FLUSH (no new data enters the read path in that
        # state) so the upload starts with the new capture's first sample.
        flush_read     = Signal()
        flush_read_sys = Signal()
        self.specials += MultiReg(flush_read, flush_read_sys)

        # FSM.
        fsm = FSM(reset_state="IDLE")
        fsm = ClockDomainsRenamer("scope")(fsm)
        self.submodules += fsm
        fsm.act("IDLE",
            done.eq(1),
            If(arm,
                NextState("FLUSH")
            ),
            sink.ready.eq(1),
            mem.source.connect(cdc.sink)
        )
        fsm.act("FLUSH",
            sink.ready.eq(1),
            mem_flush.wait.eq(1),
            mem.source.ready.eq(1),
            flush_read.eq(1),
            If(mem_flush.done,
                NextState("WAIT")
            )
        )
        # Pre-trigger samples still in the memory: the buffered memory holds samples in flight
        # that WAIT can not drop yet, RUN drops them until exactly Offset samples precede the
        # trigger sample.
        pre_count = Signal().like(mem.level)
        fsm.act("WAIT",
            self.armed.eq(1),
            sink.connect(mem.sink, omit={"hit"}),
            mem.source.ready.eq(mem.level > offset),
            NextValue(pre_count, mem.level - (mem.source.valid & mem.source.ready)),
            If(sink.valid & sink.hit,
                NextState("RUN")
            )
        )
        fsm.act("RUN",
            self.armed.eq(1),
            self.post_hit.eq(1),
            mem.source.ready.eq(pre_count > offset),
            If(mem.source.valid & mem.source.ready,
                NextValue(pre_count, pre_count - 1)
            ),
            self.flush.eq((length != 0) & (mem.level >= (length - 1))),
            If(mem.level < length,
                sink.connect(mem.sink, omit={"hit"})
            ),
            If(mem.level >= length,
                NextState("IDLE"),
            )
        )

        # Memory read.
        read_source = stream.Endpoint([("data", data_width)])
        if data_width > read_width:
            pad_bits = - data_width % read_width
            w_conv = stream.Converter(data_width + pad_bits, read_width)
            self.submodules += w_conv
            self.comb += cdc.source.connect(w_conv.sink)
            self.comb += w_conv.source.connect(read_source)
        else:
            self.comb += cdc.source.connect(read_source)

        self.comb += [
            read_source.ready.eq(self.mem_data.rd_stb | ~self.enable.storage | flush_read_sys),
            self.mem_data.status.eq(read_source.data)
        ]

# LiteScope Analyzer -------------------------------------------------------------------------------

class LiteScopeAnalyzer(LiteXModule):
    def __init__(self, groups, depth,
        samplerate       = 1e12,
        clock_domain     = "sys",
        trigger_depth    = 16,
        subsampler_width = 16,
        register         = False,
        with_rle         = False,
        rle_length       = 256,
        csr_csv          = "analyzer.csv",
    ):
        self.groups           = groups = self.format_groups(groups)
        self.depth            = depth
        self.samplerate       = int(samplerate)
        self.subsampler_width = subsampler_width

        self.data_width = data_width = max([sum([len(s) for s in g]) for g in groups.values()])
        self.with_rle   = with_rle
        self.rle_length = rle_length
        self.storage_width = storage_width = data_width
        if with_rle:
            self.storage_width = storage_width = max(data_width, bits_for(rle_length - 1)) + 1

        self.csr_csv = csr_csv

        # # #

        # Create scope clock domain.
        self.cd_scope = ClockDomain()
        self.comb += self.cd_scope.clk.eq(ClockSignal(clock_domain))

        # Mux.
        # ----
        self.mux = _Mux(data_width, len(groups))
        sd = getattr(self.sync, clock_domain)
        for i, signals in groups.items():
            s = Cat(signals)
            if len(s) < data_width:
                s = Cat(s, Constant(0, data_width - len(s)))
            if register:
                s_d = Signal(len(s))
                sd += s_d.eq(s)
                s = s_d
            self.comb += [
                self.mux.sinks[i].valid.eq(1),
                self.mux.sinks[i].data.eq(s)
            ]

        # Frontend.
        # ---------
        self.trigger    = _Trigger(
            data_width,
            depth       = trigger_depth,
            group_width = bits_for(len(groups)),
            group       = self.mux.selected,
        )
        self.subsampler = _SubSampler(data_width, value_width=subsampler_width)

        # Storage.
        # --------
        if with_rle:
            self.rle = _RLE(data_width, storage_width, rle_length)
        self.storage = _Storage(storage_width, depth)
        if with_rle:
            self.comb += [
                self.rle.external_enable.eq(self.storage.post_hit),
                self.rle.flush.eq(self.storage.flush),
            ]

        # Pipeline: Mux -> Trigger -> Subsampler -> Storage.
        # --------------------------------------------------
        # The trigger only sees samples once the storage is armed (WAIT/RUN): a match during the
        # FLUSH of the storage (trigger armed by fast register writes) would otherwise consume
        # the terms and start the capture at the end of FLUSH, without the matching sample.
        self.comb += [
            self.mux.source.connect(self.trigger.sink, omit={"valid"}),
            self.trigger.sink.valid.eq(self.mux.source.valid & self.storage.armed),
        ]
        pipeline = [
            self.trigger,
            self.subsampler,
        ]
        if with_rle:
            pipeline.append(self.rle)
        pipeline.append(self.storage)
        self.pipeline = stream.Pipeline(*pipeline)

    def format_groups(self, groups):
        if not isinstance(groups, dict):
            groups = {0 : groups}
        new_groups = {}
        for n, signals in groups.items():
            if not isinstance(signals, list):
                signals = [signals]

            split_signals = []
            for s in signals:
                if isinstance(s, Record):
                    split_signals.extend(s.flatten())
                elif isinstance(s, FSM):
                    s.do_finalize()
                    s.finalized = True
                    split_signals.append(s.state)
                elif isinstance(s, Signal):
                    split_signals.append(s)
                else:
                    split_signals.append(self.expression_to_signal(s))
            split_signals = list(dict.fromkeys(split_signals)) # Remove duplicates.
            new_groups[n] = split_signals
        return new_groups

    def expression_to_signal(self, e):
        # Expressions (slices, Cat, operators, constants...) are neither hashable nor nameable:
        # drive a named Signal from them so they can be deduplicated and exported to the CSV.
        e = wrap(e)
        name = "expr"
        if isinstance(e, _Slice) and isinstance(e.value, Signal) and e.value.backtrace:
            base = e.value.backtrace[-1][0]
            if (e.stop - e.start) == 1:
                name = f"{base}_{e.start}"
            else:
                name = f"{base}_{e.stop - 1}_{e.start}"
        s = Signal(len(e), name=name)
        self.comb += s.eq(e)
        return s

    def export_csv(self, vns, filename):
        def format_line(*args):
            return ",".join(args) + "\n"
        r = format_line("config", "None", "data_width", str(self.data_width))
        r += format_line("config", "None", "storage_width", str(self.storage_width))
        r += format_line("config", "None", "depth", str(self.depth))
        r += format_line("config", "None", "samplerate", str(self.samplerate))
        r += format_line("config", "None", "subsampler_width", str(self.subsampler_width))
        r += format_line("config", "None", "with_rle", str(int(self.with_rle)))
        r += format_line("config", "None", "rle_length", str(self.rle_length))
        for i, signals in self.groups.items():
            for s in signals:
                name = vns.get_name(s)
                r += format_line("signal", str(i), name, str(len(s)))
                for value, label in sorted(getattr(s, "_enumeration", {}).items()):
                    r += format_line("enum", str(i), name, str(value), str(label))
        write_to_file(filename, r)

    def do_exit(self, vns):
        if self.csr_csv is not None:
            self.export_csv(vns, self.csr_csv)
