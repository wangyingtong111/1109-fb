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

# LiteScope Analyzer Pair Trigger ------------------------------------------------------------------

class _PairTrigger(LiteXModule):
    """Report a pair of samples (a start and an end condition) with the interval between them.

    The plain trigger only reports that its sequence of terms matched: a start followed by an end
    2 samples later and the same start followed by an end 27 samples later both raise `hit`, so the
    real interval has to be guessed back from the raw capture. This unit measures the pair:

    - a start condition latches `waiting` and the index of the sample that matched it;
    - an end condition on a later sample, within `max_interval` samples of the start, completes the
      pair: `start`, `end` and `interval` are reported and the pair is recorded. The end condition
      is legal on the sample at exactly `max_interval` (a window of N samples takes the intervals
      1 to N);
    - the window passing without an end condition reports `timeout`;
    - a repeated start restarts the wait from the new sample: the pair keeps the start it really
      used, so two pulses of the same width are two pairs and a repeated start is not paired
      across the repeat;
    - `cancel`, a change of the conditions or `enable` cleared while waiting reports `cancelled`
      and drops the wait, so an end arriving after a reconfiguration can not complete with the
      start of the previous round.

    Time is counted in the samples presented on `sample` (the analyzer wires the free-running
    probe stream there): a capture, the storage flush or a downstream that stops reading neither
    hides a marker nor ages the wait, and the interval is the number of samples between the two
    markers. The unit is independent of the term memory, of `hit` and of the source handshake: a
    confirmed pair stays readable whatever the storage does with the samples.

    Each confirmed pair carries the version of the conditions that produced it: every change of
    the conditions (or of `enable`) bumps `config`, so a start/end read back after a
    reconfiguration still says which settings it belongs to.
    """

    def __init__(self, data_width, interval_width=32, version_width=16, depth=4):
        assert interval_width >= 1
        assert version_width >= 1
        assert depth >= 1

        # Samples observed, one per scope cycle (wired by the analyzer to the free-running probe
        # stream).
        self.sample = Signal(data_width)
        self.valid  = Signal()
        # Re-synchronized enable: observing it tells when the configuration is in effect in the
        # scope domain (the conditions are synchronized the same way).
        self.armed  = Signal()

        # Control.
        self.enable       = CSRStorage()
        self.first_mask   = CSRStorage(data_width)
        self.first_value  = CSRStorage(data_width)
        self.second_mask  = CSRStorage(data_width)
        self.second_value = CSRStorage(data_width)
        self.max_interval = CSRStorage(interval_width)
        self.cancel       = CSR()
        self.record_addr  = CSRStorage(bits_for(depth))

        # Status.
        self.waiting   = CSRStatus() # A start is waiting for its end.
        self.complete  = CSRStatus() # The last outcome was a completed pair.
        self.timeout   = CSRStatus() # The last outcome was a window closing without end.
        self.cancelled = CSRStatus() # The last outcome was a cancelled wait.
        self.start     = CSRStatus(interval_width)
        self.end       = CSRStatus(interval_width)
        self.interval  = CSRStatus(interval_width)
        self.version   = CSRStatus(version_width) # Version of the reported pair.
        self.config    = CSRStatus(version_width) # Version of the current conditions.
        self.count     = CSRStatus(32)            # Completed pairs since reset.
        self.lost      = CSRStatus(32)            # Pairs whose record was overwritten.
        self.timeouts  = CSRStatus(32)            # Waits closed without an end.
        self.cancels   = CSRStatus(32)            # Waits cancelled.

        # Record memory: the last `depth` pairs, `{version, end, start}` each.
        record_width      = 2*interval_width + version_width
        self.record_data  = CSRStatus(record_width)
        self.record_valid = CSRStatus()

        # # #

        # Control re-synchronization.
        enable       = Signal()
        first_mask   = Signal(data_width)
        first_value  = Signal(data_width)
        second_mask  = Signal(data_width)
        second_value = Signal(data_width)
        max_interval = Signal(interval_width)
        record_addr  = Signal(bits_for(depth))
        self.specials += [
            MultiReg(self.enable.storage,       enable,       "scope"),
            MultiReg(self.first_mask.storage,   first_mask,   "scope"),
            MultiReg(self.first_value.storage,  first_value,  "scope"),
            MultiReg(self.second_mask.storage,  second_mask,  "scope"),
            MultiReg(self.second_value.storage, second_value, "scope"),
            MultiReg(self.max_interval.storage, max_interval, "scope"),
            MultiReg(self.record_addr.storage,  record_addr,  "scope"),
        ]
        cancel = PulseSynchronizer("sys", "scope")
        self.submodules += cancel
        self.comb += [
            cancel.i.eq(self.cancel.re),
            self.armed.eq(enable),
        ]

        # Registers.
        start     = Signal(interval_width)
        start_ver = Signal(version_width)
        waiting   = Signal()
        complete  = Signal()
        timeout   = Signal()
        cancelled = Signal()
        version   = Signal(version_width)
        count     = Signal(32)
        lost      = Signal(32)
        timeouts  = Signal(32)
        cancels   = Signal(32)

        # Confirmed pair: a snapshot that only changes on a completion, kept across cancels and
        # reconfigurations, so a readback always sees one pair's values.
        last_start     = Signal(interval_width)
        last_end       = Signal(interval_width)
        last_interval  = Signal(interval_width)
        last_start_ver = Signal(version_width)

        # Configuration version: a change of the conditions (or of `enable`) bumps it. A confirmed
        # pair keeps the version it was found with and a wait does not survive the change.
        enable_d       = Signal()
        first_mask_d   = Signal(data_width)
        first_value_d  = Signal(data_width)
        second_mask_d  = Signal(data_width)
        second_value_d = Signal(data_width)
        max_interval_d = Signal(interval_width)
        changed      = Signal()
        version_next = Signal(version_width)
        self.comb += [
            changed.eq(
                (enable       != enable_d)       |
                (first_mask   != first_mask_d)   |
                (first_value  != first_value_d)  |
                (second_mask  != second_mask_d)  |
                (second_value != second_value_d) |
                (max_interval != max_interval_d)
            ),
            version_next.eq(version + 1),
        ]

        # Sample index: one step per sample the comparator sees. The counter is not reset by a
        # configuration change, so a confirmed start/end keeps pointing at its samples.
        index = Signal(interval_width)
        self.sync.scope += If(self.valid, index.eq(index + 1))

        # Detection, combinational on the presented sample (no handshake, one sample per cycle).
        first_hit   = Signal()
        second_hit  = Signal()
        elapsed     = Signal(interval_width)
        sample_now  = Signal()
        start_now   = Signal()
        end_now     = Signal()
        self.comb += [
            first_hit .eq((self.sample & first_mask)  == (first_value  & first_mask)),
            second_hit.eq((self.sample & second_mask) == (second_value & second_mask)),
            elapsed   .eq(index - start),
            sample_now .eq(self.valid & enable),
            start_now  .eq(sample_now & first_hit),
            end_now    .eq(sample_now & second_hit),
        ]

        # The end closes the wait: completed within `max_interval` samples, timed out past it. A
        # reconfiguration or a cancel takes precedence on the same sample. The end must not be the
        # start sample itself: a pair is two real samples.
        pair_now    = Signal()
        timeout_now = Signal()
        version_eff = Signal(version_width)
        reconfig_now = Signal()
        self.comb += [
            reconfig_now.eq(cancel.o | changed),
            version_eff .eq(Mux(changed, version_next, version)),
            pair_now    .eq(end_now & waiting & ~reconfig_now & (elapsed != 0) & (elapsed <= max_interval)),
            timeout_now .eq(sample_now & waiting & ~reconfig_now & ~pair_now & (elapsed > max_interval)),
        ]

        # Record memory: every completed pair is pushed; the ring keeps the last `depth` ones and
        # `lost` counts the pairs whose record was overwritten (0: every pair is in the ring).
        pair_mem = Memory(record_width, depth)
        self.specials += pair_mem
        pair_wr = pair_mem.get_port(write_capable=True, read_capable=False, clock_domain="scope")
        pair_rd = pair_mem.get_port(clock_domain="scope")
        self.specials += pair_wr, pair_rd
        wr_addr = Signal(bits_for(depth))
        records = Signal(bits_for(depth + 1))
        self.comb += [
            pair_wr.adr.eq(wr_addr),
            pair_wr.dat_w.eq(Cat(start, index, start_ver)),
            pair_wr.we.eq(pair_now),
            pair_rd.adr.eq(record_addr),
        ]

        # Measurement. The three outcomes are exclusive and each has its own flag and counter;
        # `complete`/`timeout`/`cancelled` report the last outcome until the next one.
        self.sync.scope += [
            enable_d.eq(enable),
            first_mask_d.eq(first_mask),
            first_value_d.eq(first_value),
            second_mask_d.eq(second_mask),
            second_value_d.eq(second_value),
            max_interval_d.eq(max_interval),
            If(changed,
                version.eq(version_next)
            ),
            If(reconfig_now & waiting,
                cancelled.eq(1),
                complete.eq(0),
                timeout.eq(0),
                cancels.eq(cancels + 1),
                waiting.eq(0)
            ).Elif(reconfig_now & start_now,
                # A start on the sample of the change belongs to the new round (new version).
                waiting.eq(1),
                start.eq(index),
                start_ver.eq(version_next)
            ).Elif(pair_now,
                complete.eq(1),
                timeout.eq(0),
                cancelled.eq(0),
                count.eq(count + 1),
                last_start.eq(start),
                last_end.eq(index),
                last_interval.eq(elapsed),
                last_start_ver.eq(start_ver),
                If(records != depth,
                    records.eq(records + 1)
                ).Else(
                    lost.eq(lost + 1)
                ),
                If(wr_addr == (depth - 1),
                    wr_addr.eq(0)
                ).Else(
                    wr_addr.eq(wr_addr + 1)
                ),
                # An end that also matches the start opens the next pair from this sample.
                waiting.eq(first_hit),
                If(first_hit,
                    start.eq(index),
                    start_ver.eq(version_eff)
                )
            ).Elif(timeout_now,
                timeout.eq(1),
                complete.eq(0),
                cancelled.eq(0),
                timeouts.eq(timeouts + 1),
                waiting.eq(first_hit),
                If(first_hit,
                    start.eq(index),
                    start_ver.eq(version_eff)
                )
            ).Elif(start_now,
                waiting.eq(1),
                start.eq(index),
                start_ver.eq(version_eff)
            )
        ]

        # Readback. The statuses are the current outcome (so a completion is visible two samples
        # after the end, the MultiRegs' depth) merged with the snapshot, and they cross to the
        # host domain through MultiReg. The pair values switch to the completed pair on the
        # completion sample and stay there: the snapshot only changes on a completion, so a
        # readback never mixes two pairs, and the clock ratio shifts when a value appears by at
        # most one sample, never its content.
        # A cancel (or a reconfiguration) only counts when it drops a pending start; a start on
        # the same sample belongs to the new round.
        cancel_outcome = Signal()
        self.comb += cancel_outcome.eq(reconfig_now & waiting & ~start_now)

        pair_values = [
            (Mux(pair_now, start,     last_start),     self.start),
            (Mux(pair_now, index,     last_end),       self.end),
            (Mux(pair_now, elapsed,   last_interval),  self.interval),
            (Mux(pair_now, start_ver, last_start_ver), self.version),
        ]
        self.specials += [
            MultiReg(waiting,             self.waiting.status),
            MultiReg(complete | pair_now, self.complete.status),
            MultiReg(timeout | timeout_now, self.timeout.status),
            MultiReg(cancelled | cancel_outcome, self.cancelled.status),
            MultiReg(version,             self.config.status),
            MultiReg(count + pair_now,    self.count.status),
            MultiReg(lost,                self.lost.status),
            MultiReg(timeouts + timeout_now, self.timeouts.status),
            MultiReg(cancels + cancel_outcome, self.cancels.status),
            MultiReg(pair_rd.dat_r,       self.record_data.status),
        ]
        for signal, status in pair_values:
            self.specials += MultiReg(signal, status.status)

        # A record can be read back while the ring still holds it: `count` numbers the pairs, and
        # with more than `depth` pairs the last `depth` ones stay readable (`lost` says how many
        # were overwritten). Registered like the data, so the pair and its validity agree.
        record_valid = Signal()
        self.comb += record_valid.eq(
            (record_addr < depth) & ((records == depth) | (record_addr < records))
        )
        self.specials += MultiReg(record_valid, self.record_valid.status)


# LiteScope Analyzer Trigger -----------------------------------------------------------------------

class _Trigger(LiteXModule):
    def __init__(self, data_width, depth=16, pair_interval_width=32, pair_version_width=16, pair_depth=4):
        self.sink   = sink   = stream.Endpoint(core_layout(data_width))
        self.source = source = stream.Endpoint(core_layout(data_width))

        self.enable = CSRStorage()
        self.done   = CSRStatus()

        self.mem_write = CSR()
        self.mem_mask  = CSRStorage(data_width)
        self.mem_value = CSRStorage(data_width)
        self.mem_full  = CSRStatus()

        # Paired observations (see _PairTrigger). The unit has its own sample input, wired by the
        # analyzer to the free-running probe stream: it advances on every sample of the scope
        # clock, independently of the storage (a capture, its flush or a downstream that stops
        # reading must neither hide a marker nor age the interval), and independently of the term
        # sequence, so the plain trigger (`hit`, terms) keeps its semantics.
        self.sample       = Signal(data_width)
        self.sample_valid = Signal()
        self.pair = _PairTrigger(data_width,
            interval_width = pair_interval_width,
            version_width  = pair_version_width,
            depth          = pair_depth,
        )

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
            source.hit.eq(done)
        ]

        # Paired observation: the unit has its own sample input (wired to the free-running probe
        # stream by the analyzer), so its time base is the sample stream itself and no storage or
        # trigger state shifts it. It sits on the sink side, so an outcome is ready two samples
        # after the end.
        self.comb += [
            self.pair.sample.eq(self.sample),
            self.pair.valid.eq(self.sample_valid),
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
        samplerate          = 1e12,
        clock_domain        = "sys",
        trigger_depth       = 16,
        subsampler_width    = 16,
        register            = False,
        with_rle            = False,
        rle_length          = 256,
        pair_interval_width = 32,
        pair_version_width  = 16,
        pair_depth          = 4,
        csr_csv             = "analyzer.csv",
    ):
        self.groups           = groups = self.format_groups(groups)
        self.depth            = depth
        self.samplerate       = int(samplerate)
        self.subsampler_width = subsampler_width
        self.pair_interval_width = pair_interval_width
        self.pair_version_width  = pair_version_width
        self.pair_depth          = pair_depth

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
        self.trigger    = _Trigger(data_width, depth=trigger_depth,
            pair_interval_width = pair_interval_width,
            pair_version_width  = pair_version_width,
            pair_depth          = pair_depth,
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
        # The pair observer sees the free-running mux output (same samples, every cycle): its
        # markers and its interval are counted in samples whatever the storage does.
        self.comb += [
            self.mux.source.connect(self.trigger.sink, omit={"valid"}),
            self.trigger.sink.valid.eq(self.mux.source.valid & self.storage.armed),
            self.trigger.sample.eq(self.mux.source.data),
            self.trigger.sample_valid.eq(self.mux.source.valid),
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
