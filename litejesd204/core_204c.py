#
# This file is part of LiteJESD204
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *
from migen.genlib.cdc import MultiReg, BusSynchronizer
from migen.genlib.fifo import SyncFIFO

from litex.gen import *
from litex.gen.genlib.cdc import ElasticBuffer

from litex.build.io import DifferentialInput

from litex.soc.interconnect.csr import *
from litex.soc.interconnect import stream

from litejesd204.transport import LiteJESD204BTransportTX, LiteJESD204BTransportRX
from litejesd204.transport import LiteJESD204BSTPLGenerator, LiteJESD204BSTPLChecker
from litejesd204.core      import LMFC, phy_clock_domain
from litejesd204.link_204c import LiteJESD204CLinkTX, LiteJESD204CLinkRX
from litejesd204.link_204c import BlockSync, link_204c_layout
from litejesd204.transport import lane_data_width_error

# JESD204C PHY contract: phy.sink/source = Endpoint([("data", 64), ("header", 2)]), one 66-bit block
# per beat at linerate/66, plus phy.rx_slip (RX gearbox slip, PHY RX clock domain). There is no
# SYNC~/CGS/ILAS: lane alignment comes from sync header lock (BlockSync) and extended multiblock
# lock, with deterministic latency from the LEMC counter (the LMFC counter at lemc_cycles).

# Clock Domain Crossing ----------------------------------------------------------------------------

class LiteJESD204CTXCDC(Module):
    def __init__(self, phy, phy_cd):
        assert len(phy.sink.data) == 64
        self.sink   =   sink = stream.Endpoint(link_204c_layout())
        self.source = source = stream.Endpoint(link_204c_layout())

        # # #

        ebuf = ElasticBuffer(66, 4, "jesd", phy_cd)
        self.submodules.ebuf = ebuf
        self.comb += [
            sink.ready.eq(1),
            ebuf.din[:64].eq(sink.data),
            ebuf.din[64:].eq(sink.header),
            source.valid.eq(1),
            source.data.eq(ebuf.dout[:64]),
            source.header.eq(ebuf.dout[64:]),
        ]


class LiteJESD204CRXCDC(Module):
    def __init__(self, phy, phy_cd):
        assert len(phy.source.data) == 64
        self.sink   =   sink = stream.Endpoint(link_204c_layout())
        self.source = source = stream.Endpoint(link_204c_layout())

        # # #

        ebuf = ElasticBuffer(66, 4, phy_cd, "jesd")
        self.submodules.ebuf = ebuf
        self.comb += [
            sink.ready.eq(1),
            ebuf.din[:64].eq(sink.data),
            ebuf.din[64:].eq(sink.header),
            source.valid.eq(1),
            source.data.eq(ebuf.dout[:64]),
            source.header.eq(ebuf.dout[64:]),
        ]

# Core TX ------------------------------------------------------------------------------------------

class LiteJESD204CCoreTX(Module):
    def __init__(self, phys, jesd_settings, converter_data_width, scrambling=True, stpl_random=True):
        self.enable = Signal()
        self.jref   = Signal()
        self.ready  = Signal()

        self.stpl_enable = Signal()
        self.training    = Signal()

        self.nconverters          = jesd_settings.nconverters
        self.converter_data_width = converter_data_width

        self.sink = Record([("converter"+str(i), converter_data_width)
            for i in range(jesd_settings.nconverters)])

        # # #

        # Transport layer (coding agnostic, reused from 204B).
        transport = LiteJESD204BTransportTX(jesd_settings, converter_data_width)
        transport = ClockDomainsRenamer("jesd")(transport)
        self.submodules.transport = transport
        for lane in transport.source.flatten():
            assert len(lane) == 64, lane_data_width_error(jesd_settings, converter_data_width, len(lane), 64)

        # STPL
        stpl = LiteJESD204BSTPLGenerator(jesd_settings, converter_data_width, random=stpl_random)
        stpl = ClockDomainsRenamer("jesd")(stpl)
        self.submodules.stpl = stpl
        self.comb += self.training.eq(self.stpl_enable)
        self.comb += \
            If(self.stpl_enable,
                transport.sink.eq(stpl.source)
            ).Else(
                transport.sink.eq(self.sink)
            )

        # LEMC (LMFC counter clocked at the extended multiblock period).
        lmfc = LMFC(jesd_settings.lemc_cycles, load=(1 + 4)) # jref + ebuf latency
        lmfc = ClockDomainsRenamer("jesd")(lmfc)
        self.submodules.lmfc = lmfc
        self.sync.jesd += lmfc.jref.eq(self.jref)

        # Links
        self.links = links = []
        for n, (phy, lane) in enumerate(zip(phys, transport.source.flatten())):
            phy_cd = phy_clock_domain(self, phy, n, "tx")

            cdc = LiteJESD204CTXCDC(phy, phy_cd)
            setattr(self.submodules, "cdc"+str(n), cdc)

            link = LiteJESD204CLinkTX(jesd_settings, scrambling=scrambling and jesd_settings.scrambling)
            link = ClockDomainsRenamer("jesd")(link)
            self.submodules += link
            links.append(link)
            self.comb += [
                link.reset.eq(~self.enable),
                link.lemc_zero.eq(lmfc.zero),
            ]

            # Connect data.
            self.comb += [
                link.sink.data.eq(lane),
                cdc.sink.valid.eq(1),
                cdc.sink.data.eq(link.source.data),
                cdc.sink.header.eq(link.source.header),
                cdc.source.connect(phy.sink),
            ]

        self.sync.jesd += self.ready.eq(Reduce("AND", [link.ready for link in links]))

    def register_jref(self, jref):
        self.jref_registered = True
        if isinstance(jref, Signal):
            self.comb += self.jref.eq(jref)
        elif isinstance(jref, Record):
            self.specials += DifferentialInput(jref.p, jref.n, self.jref)
        else:
            raise ValueError

    def do_finalize(self):
        assert hasattr(self, "jref_registered")

# Core RX ------------------------------------------------------------------------------------------

class LiteJESD204CCoreRX(Module):
    def __init__(self, phys, jesd_settings, converter_data_width, scrambling=True, stpl_random=True):
        self.enable = Signal()
        self.jref   = Signal()
        self.ready  = Signal()

        self.stpl_enable = Signal()

        # Receive-mode and first-traffic-sample observation (jesd domain, RX only). ready tells that
        # the lanes are synchronized but lags the real payload by the pipeline depth: the leftovers
        # of a training round (the STPL pattern) keep flowing for a few link clocks after the switch
        # to user samples. These signals tell the two apart for the control module:
        # - locked:           every link is extended multiblock locked (physical lock, no LEMC gating).
        # - training:         the STPL pattern is the selected mode.
        # - training_done:    sticky, a training round has ended (last training end marker).
        # - first_data_valid: the first user word of the current data round has been received.
        # - first_data:       that word (held until the next data round), value kept across a relock.
        # - last_data_valid/last_data: last confirmed user word, sticky across a relock or a new
        #   training round, so software still reads the previous round after a legal relock.
        self.locked           = Signal()
        self.training         = Signal()
        self.training_done    = Signal()
        self.first_data_valid = Signal()
        self.last_data_valid  = Signal()
        self.first_data       = Signal(converter_data_width*jesd_settings.nconverters)
        self.last_data        = Signal(converter_data_width*jesd_settings.nconverters)

        self.nconverters          = jesd_settings.nconverters
        self.converter_data_width = converter_data_width

        self.source = Record([("converter"+str(i), converter_data_width)
            for i in range(jesd_settings.nconverters)])

        # # #

        # Transport layer (coding agnostic, reused from 204B).
        transport = LiteJESD204BTransportRX(jesd_settings, converter_data_width)
        transport = ClockDomainsRenamer("jesd")(transport)
        self.submodules.transport = transport
        for lane in transport.sink.flatten():
            assert len(lane) == 64, lane_data_width_error(jesd_settings, converter_data_width, len(lane), 64)

        # STPL: the checker always watches the transport output, so its combinational mismatch
        # tells whether the current word is still the training pattern, whatever the selected mode.
        stpl = LiteJESD204BSTPLChecker(jesd_settings, converter_data_width, stpl_random)
        stpl = ClockDomainsRenamer("jesd")(stpl)
        self.submodules.stpl = stpl
        self.comb += [
            stpl.sink.eq(transport.source),
            If(self.stpl_enable,
                # Test mode: the user side reads zeros (as documented), the transport output goes to
                # the checker only.
                self.source.eq(0)
            ).Else(
                self.source.eq(transport.source)
            ),
        ]
        # Count errors only when STPL is enabled and the core is ready, clear them when enabling.
        stpl_enable_d = Signal()
        self.sync.jesd += stpl_enable_d.eq(self.stpl_enable)
        self.comb += [
            self.training.eq(self.stpl_enable),
            stpl.enable.eq(self.stpl_enable & self.ready),
            stpl.clear.eq(self.stpl_enable & ~stpl_enable_d),
        ]

        # LEMC
        lmfc = LMFC(jesd_settings.lemc_cycles, load=-(1 + 4)) # jref + ebuf latency
        lmfc = ClockDomainsRenamer("jesd")(lmfc)
        self.submodules.lmfc = lmfc
        self.sync.jesd += lmfc.jref.eq(self.jref)

        # Links
        self.links          = links          = []
        self.block_syncs    = block_syncs    = []
        self.skew_fifos     = skew_fifos     = []
        self.skew_overflows = skew_overflows = []
        self.lane_starts    = lane_starts    = []
        all_started = Signal()
        for n, (phy, lane) in enumerate(zip(phys, transport.sink.flatten())):
            phy_cd = phy_clock_domain(self, phy, n, "rx")

            # Sync header alignment, in the PHY RX clock domain (drives the gearbox slip).
            block_sync = BlockSync()
            block_sync = ClockDomainsRenamer(phy_cd)(block_sync)
            setattr(self.submodules, "block_sync"+str(n), block_sync)
            block_syncs.append(block_sync)
            self.comb += [
                block_sync.header.eq(phy.source.header),
                phy.rx_slip.eq(block_sync.slip),
            ]
            sh_lock = Signal()
            self.specials += MultiReg(block_sync.lock, sh_lock, "jesd")

            cdc = LiteJESD204CRXCDC(phy, phy_cd)
            setattr(self.submodules, "cdc"+str(n), cdc)

            link = LiteJESD204CLinkRX(jesd_settings, scrambling=scrambling and jesd_settings.scrambling)
            link = ClockDomainsRenamer("jesd")(link)
            self.submodules += link
            links.append(link)
            self.comb += [
                link.reset.eq(~self.enable),
                link.sh_lock.eq(sh_lock),
            ]

            # Skew FIFO: starts at the lane's extended multiblock boundary and is released for all
            # lanes at lemc.zero. If the lanes did not start on the same extended multiblock
            # (checked at each lane's mid-EMB position), restart so they re-arm together (ADI-style
            # handshake).
            started = Signal()
            lane_starts.append(started)
            self.sync.jesd += [
                If(~link.ready,
                    started.eq(0),
                ).Elif(link.mid_frame & ~all_started,
                    started.eq(0),
                ).Elif(link.frame_start,
                    started.eq(1),
                )
            ]

            skew_fifo = SyncFIFO(64, 4*jesd_settings.lemc_cycles)
            skew_fifo = ClockDomainsRenamer("jesd")(skew_fifo)
            skew_fifo = ResetInserter()(skew_fifo)
            skew_fifos.append(skew_fifo)
            self.submodules += skew_fifo
            self.comb += [
                skew_fifo.reset.eq(~link.ready | (~started & ~link.frame_start)),
                skew_fifo.we.eq(started | link.frame_start),
                skew_fifo.re.eq(self.ready),
            ]

            skew_overflow = Signal()
            skew_overflows.append(skew_overflow)
            self.sync.jesd += [
                If(~link.ready,
                    skew_overflow.eq(0)
                ).Elif(skew_fifo.we & ~skew_fifo.writable,
                    skew_overflow.eq(1)
                )
            ]

            # Connect data.
            self.comb += [
                phy.source.connect(cdc.sink, omit={"valid", "ready"}),
                cdc.sink.valid.eq(1),
                link.sink.data.eq(cdc.source.data),
                link.sink.header.eq(cdc.source.header),
                cdc.source.ready.eq(1),
                skew_fifo.din.eq(link.source.data),
                lane.eq(skew_fifo.dout),
            ]

        self.comb += all_started.eq(Reduce("AND", lane_starts))
        self.sync.jesd += [
            If(lmfc.zero,
                self.ready.eq(all_started),
            ),
        ]

        # Receive-mode and first-traffic-sample observation (see the header comment). Physical lock
        # is the AND of the per-lane EMB locks, without the LEMC re-evaluation of ready, so a lock
        # that is established between two LEMC boundaries is reported at once.
        self.comb += self.locked.eq(Reduce("AND", [link.ready for link in links]))

        # The transport output is followed word by word. A user word is a word that does not match
        # the training pattern, so the leftovers of a training round still in the skew FIFOs never
        # qualify. The first one after the training round is held in first_data until the next data
        # round; the last confirmed one is held in last_data across a relock or a new round.
        source_flat = Signal(converter_data_width*jesd_settings.nconverters)
        self.comb += source_flat.eq(Cat(*[getattr(transport.source, "converter"+str(i))
            for i in range(jesd_settings.nconverters)]))
        self.sync.jesd += [
            If(~self.ready,
                # Link restarted: the next data round captures its own first word. last_data and
                # training_done are kept, software still reads the previous round after the relock.
                self.first_data_valid.eq(0),
            ).Elif(self.training,
                # Steady training: no user word to report, the round is not over.
                self.first_data_valid.eq(0),
            ).Else(
                # First training end marker: latched once, stays readable until the next round.
                self.training_done.eq(1),
                If(stpl.mismatch,
                    self.last_data_valid.eq(1),
                    self.last_data.eq(source_flat),
                    # First user word of the round only: held until the next data round.
                    If(~self.first_data_valid,
                        self.first_data_valid.eq(1),
                        self.first_data.eq(source_flat),
                    ),
                ),
            ),
        ]

    def register_jref(self, jref):
        self.jref_registered = True
        if isinstance(jref, Signal):
            self.comb += self.jref.eq(jref)
        elif isinstance(jref, Record):
            self.specials += DifferentialInput(jref.p, jref.n, self.jref)
        else:
            raise ValueError

    def do_finalize(self):
        assert hasattr(self, "jref_registered")

# Core Control -------------------------------------------------------------------------------------

class LiteJESD204CCoreControl(Module, AutoCSR):
    # sys_clk_freq: unused, kept (optional) for API compatibility.
    def __init__(self, core, sys_clk_freq=None, default_enable=0, default_stpl_enable=0):
        self.control = CSRStorage(fields=[
            CSRField("enable", size=1, values=[
                ("``0b0``", "JESD core disabled."),
                ("``0b1``", "JESD core enabled.")
            ], reset=default_enable),
        ])
        # The same register map is used for TX and RX cores (CSR layout kept identical): the RX
        # only fields and registers (skew_fifo, lane_status, crc_errors, emb_debug) read 0 on a TX
        # core.
        self.status = CSRStatus(fields=[
            CSRField("ready", size=1, offset=0, values=[
                ("``0b0``", "JESD core not ready, all links are not synchronized."),
                ("``0b1``", "JESD core ready, all links are synchronized.")
            ]),
            CSRField("skew_fifo", size=16, offset=8, description="JESD Skew FIFO level of lane 0 (``RX only``, reads 0 on a TX core)."),
        ])
        self.stpl_enable = CSRStorage(fields=[
            CSRField("enable", size=1, offset=0, values=[
                ("``0b0``", "STPL test disabled."),
                ("``0b1``", "STPL test enabled.")
            ], reset=default_stpl_enable)
        ])
        self.stpl_errors = CSRStatus(32, description="STPL test errors: link clocks with mismatching samples while STPL is enabled and the core ready, cleared when STPL is enabled (``RX only``).")
        self.lmfc        = CSRStorage(fields=[
            CSRField("load_on_sysref", size=len(core.lmfc.load),
                reset       = core.lmfc.load.reset.value,
                description = "LEMC reload value on SYSREF rising edge."),
        ])
        self.lane_status = CSRStatus(fields=[
            CSRField("sh_lock",  size=8, offset=0, description="Per-lane sync header lock (``RX only``, reads 0 on a TX core)."),
            CSRField("emb_lock", size=8, offset=8, description="Per-lane extended multiblock lock (``RX only``, reads 0 on a TX core)."),
        ])
        self.crc_errors = CSRStatus(32, description="Accumulated CRC-12 errors, all lanes (``RX only``, reads 0 on a TX core).")
        self.emb_debug  = CSRStatus(fields=[
            CSRField("state",     size=8, offset=0, description="EMB FSM state of lanes 0-3, 2-bit per lane: 0=INIT, 1=HUNT, 2=LOCK (``RX only``, reads 0 on a TX core)."),
            CSRField("eomb_seen", size=8, offset=8, description="Per-lane sticky EoMB-detected flag (``RX only``, reads 0 on a TX core)."),
        ])
        # Receive mode and first traffic sample: physical lock without the LEMC gating of ready, the
        # selected mode, and the first user word after the training round (the STPL leftovers never
        # qualify). RX only, reads 0 on a TX core.
        self.data_status = CSRStatus(fields=[
            CSRField("locked", size=1, offset=0, description="1: every link is extended multiblock locked (physical lock, not gated by the LEMC) (``RX only``, reads 0 on a TX core)."),
            CSRField("training", size=1, offset=1, description="1: the STPL pattern is the selected mode (``RX only``, reads 0 on a TX core)."),
            CSRField("training_done", size=1, offset=2, description="1: a training round ended on this start, held until the next start (``RX only``, reads 0 on a TX core)."),
            CSRField("first_data_valid", size=1, offset=3, description="1: the first user word of this data round was received (``RX only``, reads 0 on a TX core)."),
            CSRField("last_data_valid", size=1, offset=4, description="1: a user word was received since the last start, kept across a relock (``RX only``, reads 0 on a TX core)."),
        ])
        self.first_data = CSRStatus(core.converter_data_width*core.nconverters, description="First user word of the data round (the first samples that are not the training pattern): the converter samples side by side, converter 0 in the least significant bits (``RX only``, reads 0 on a TX core).")
        self.last_data  = CSRStatus(core.converter_data_width*core.nconverters, description="Last confirmed user word: same layout as `first_data`, kept across a relock or a new training round (``RX only``, reads 0 on a TX core).")

        # # #

        self.specials += [
            MultiReg(self.control.fields.enable,      core.enable,      "jesd"),
            MultiReg(self.stpl_enable.storage,        core.stpl_enable, "jesd"),
            MultiReg(self.lmfc.fields.load_on_sysref, core.lmfc.load,   "jesd"),
            MultiReg(core.ready,       self.status.fields.ready, "sys"),
            MultiReg(core.training,    self.data_status.fields.training, "sys"),
        ]
        # Error counters: multi-bit words crossed with a handshake (consistent values).
        self.submodules.stpl_errors_cdc = BusSynchronizer(32, "jesd", "sys")
        self.comb += [
            self.stpl_errors_cdc.i.eq(core.stpl.errors),
            self.stpl_errors.status.eq(self.stpl_errors_cdc.o),
        ]
        if hasattr(core, "locked"): # RX only.
            self.specials += [
                MultiReg(core.locked,           self.data_status.fields.locked,           "sys"),
                MultiReg(core.training_done,    self.data_status.fields.training_done,    "sys"),
                MultiReg(core.first_data_valid, self.data_status.fields.first_data_valid, "sys"),
                MultiReg(core.last_data_valid,  self.data_status.fields.last_data_valid,  "sys"),
            ]
            # Traffic words: each crosses with a handshake, so a slow system clock never reads half
            # of one sample and half of the next. The flags cross bit by bit, as the other levels.
            self.submodules.first_data_cdc = BusSynchronizer(len(core.first_data), "jesd", "sys")
            self.submodules.last_data_cdc  = BusSynchronizer(len(core.last_data),  "jesd", "sys")
            self.comb += [
                self.first_data_cdc.i.eq(core.first_data),
                self.first_data.status.eq(self.first_data_cdc.o),
                self.last_data_cdc.i.eq(core.last_data),
                self.last_data.status.eq(self.last_data_cdc.o),
            ]
        if hasattr(core, "skew_fifos"): # RX only.
            self.specials += MultiReg(core.skew_fifos[0].level, self.status.fields.skew_fifo)
            for n, block_sync in enumerate(core.block_syncs[:8]):
                self.specials += MultiReg(block_sync.lock, self.lane_status.fields.sh_lock[n])
            for n, link in enumerate(core.links[:8]):
                self.specials += MultiReg(link.ready, self.lane_status.fields.emb_lock[n])
            # EMB FSM diagnostics (per lane: 2-bit state + sticky EoMB-seen).
            for n, link in enumerate(core.links[:4]):
                state     = self.emb_debug.fields.state[2*n:2*(n + 1)]
                eomb_seen = self.emb_debug.fields.eomb_seen[n]
                self.specials += MultiReg(link.sync_word.state,     state)
                self.specials += MultiReg(link.sync_word.eomb_seen, eomb_seen)
            # CRC error accumulation (jesd domain), then resynchronized.
            crc_errors = Signal(32, reset_less=True)
            crc_error_pulses = Signal(max=len(core.links) + 1)
            self.comb += crc_error_pulses.eq(Reduce("ADD", [link.crc_error for link in core.links]))
            self.sync.jesd += crc_errors.eq(crc_errors + crc_error_pulses)
            self.submodules.crc_errors_cdc = BusSynchronizer(32, "jesd", "sys")
            self.comb += [
                self.crc_errors_cdc.i.eq(crc_errors),
                self.crc_errors.status.eq(self.crc_errors_cdc.o),
            ]
