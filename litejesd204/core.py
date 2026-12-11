#
# This file is part of LiteJESD204
#
# Copyright (c) 2016-2019 Florent Kermarrec <florent@enjoy-digital.fr>
# Copyright (c) 2016 Robert Jordens <jordens@gmail.com>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *
from migen.genlib.cdc import MultiReg, BusSynchronizer
from migen.genlib.fifo import SyncFIFO

from litex.gen import *
from litex.gen.genlib.cdc import ElasticBuffer

from litex.build.io import DifferentialInput, DifferentialOutput

from litex.soc.interconnect.csr import *
from litex.soc.interconnect import stream

from litejesd204.transport import LiteJESD204BTransportTX, LiteJESD204BTransportRX
from litejesd204.transport import LiteJESD204BSTPLGenerator, LiteJESD204BSTPLChecker
from litejesd204.transport import lane_data_width_error
from litejesd204.link import LiteJESD204BLinkTX, LiteJESD204BLinkRX

# PHY Clock Domains --------------------------------------------------------------------------------

def phy_clock_domain(module, phy, n, direction):
    """Name of the clock domain of a PHY's TX/RX stream interface (direction: "tx" or "rx").

    PHYs with a cd_tx/cd_rx clock domain (LiteICLink): a core domain jesd_phy{n}_{direction}_core
    is created in module and driven from it, so the core does not depend on Migen renaming the PHY
    domains (only done when several PHYs collide, a single lane design did not elaborate). Other
    PHYs: the design provides the jesd_phy{n}_{direction} clock domain.
    """
    phy_cd = "jesd_phy{}_{}".format(n if not hasattr(phy, "n") else phy.n, direction)
    cd     = getattr(phy, "cd_" + direction, None)
    if isinstance(cd, ClockDomain):
        phy_cd  = phy_cd + "_core"
        core_cd = ClockDomain(phy_cd)
        module.clock_domains += core_cd
        module.comb += [
            core_cd.clk.eq(cd.clk),
            core_cd.rst.eq(cd.rst),
        ]
    return phy_cd

# Clock Domain Crossing ----------------------------------------------------------------------------

class LiteJESD204BTXCDC(Module):
    def __init__(self, phy, phy_cd):
        assert len(phy.sink.data) in [16, 32]
        self.sink   =   sink = stream.Endpoint([("data", 32), ("ctrl", 4)])
        self.source = source = stream.Endpoint([("data", len(phy.sink.data)), ("ctrl", len(phy.sink.ctrl))])

        # # #

        use_ebuf = (len(phy.sink.data) == 32)

        if use_ebuf:
            ebuf = ElasticBuffer(len(phy.sink.data) + len(phy.source.ctrl), 4, "jesd", phy_cd)
            self.submodules.ebuf = ebuf
            self.comb += [
                sink.ready.eq(1),
                ebuf.din[:32].eq(sink.data),
                ebuf.din[32:].eq(sink.ctrl),
                source.valid.eq(1),
                source.data.eq(ebuf.dout[:32]),
                source.ctrl.eq(ebuf.dout[32:])
            ]
        else:
            cdc = stream.AsyncFIFO([("data", 32), ("ctrl", 4)], 4)
            cdc = ClockDomainsRenamer({"write": "jesd", "read": phy_cd})(cdc)
            self.submodules += cdc
            converter = stream.StrideConverter(
                [("data", 32), ("ctrl", 4)],
                [("data", len(phy.sink.data)), ("ctrl", len(phy.sink.ctrl))],
                reverse=False)
            converter = ClockDomainsRenamer(phy_cd)(converter)
            self.submodules += converter
            self.comb += [
                sink.connect(cdc.sink),
                cdc.source.connect(converter.sink),
                converter.source.connect(source)
            ]


class LiteJESD204BRXCDC(Module):
    def __init__(self, phy, phy_cd):
        assert len(phy.source.data) in [16, 32]
        self.sink   =   sink = stream.Endpoint([("data", len(phy.source.data)), ("ctrl", len(phy.source.ctrl))])
        self.source = source = stream.Endpoint([("data", 32), ("ctrl", 4)])

        # # #

        use_ebuf = (len(phy.source.data) == 32)

        if use_ebuf:
            ebuf = ElasticBuffer(len(phy.source.data) + len(phy.source.ctrl), 4, phy_cd, "jesd")
            self.submodules.ebuf = ebuf
            self.comb += [
                sink.ready.eq(1),
                ebuf.din[:32].eq(sink.data),
                ebuf.din[32:].eq(sink.ctrl),
                source.valid.eq(1),
                source.data.eq(ebuf.dout[:32]),
                source.ctrl.eq(ebuf.dout[32:])
            ]
        else:
            converter = stream.StrideConverter(
                [("data", len(phy.source.data)), ("ctrl", len(phy.source.ctrl))],
                [("data", 32), ("ctrl", 4)],
                reverse=False)
            converter = ClockDomainsRenamer(phy_cd)(converter)
            self.submodules += converter
            cdc = stream.AsyncFIFO([("data", 32), ("ctrl", 4)], 4)
            cdc = ClockDomainsRenamer({"write": phy_cd, "read": "jesd"})(cdc)
            self.submodules += cdc
            self.comb += [
                sink.connect(converter.sink),
                converter.source.connect(cdc.sink),
                cdc.source.connect(source)
            ]

# Local Multiframe Clock ---------------------------------------------------------------------------

class LMFC(Module):
    def __init__(self, lmfc_cycles, load=0):
        load = (lmfc_cycles + load)%lmfc_cycles
        assert load >= 0
        self.load  = Signal(max=lmfc_cycles, reset=load)
        self.jref  = Signal()
        self.count = Signal(max=lmfc_cycles, reset_less=True)
        self.zero  = Signal(reset_less=True)

        # # #

        _jref   = Signal(reset_less=True)
        _jref_d = Signal(reset_less=True)
        self.sync += [
            _jref.eq(self.jref),
            _jref_d.eq(_jref),
            If(_jref & ~_jref_d,
                self.count.eq(self.load)
            ).Elif(self.count == (lmfc_cycles - 1),
                self.count.eq(0)
            ).Else(
                self.count.eq(self.count + 1)
            )
        ]
        self.comb += self.zero.eq(self.count == 0)

# Core TX ------------------------------------------------------------------------------------------

class LiteJESD204BCoreTX(Module):
    def __init__(self, phys, jesd_settings, converter_data_width, scrambling=True, stpl_random=True):
        self.enable  = Signal()
        self.jsync   = Signal()
        self.jref    = Signal()
        self.ready   = Signal()

        self.stpl_enable = Signal()
        self.training    = Signal()

        self.nconverters          = jesd_settings.nconverters
        self.converter_data_width = converter_data_width

        self.sink = Record([("converter"+str(i), converter_data_width)
            for i in range(jesd_settings.nconverters)])

        # # #

        # Transport layer
        transport = LiteJESD204BTransportTX(jesd_settings, converter_data_width)
        transport = ClockDomainsRenamer("jesd")(transport)
        self.submodules.transport = transport
        for lane in transport.source.flatten():
            assert len(lane) == 32, lane_data_width_error(jesd_settings, converter_data_width, len(lane), 32)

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

        # LMFC
        lmfc = LMFC(jesd_settings.lmfc_cycles, load=(1 + 4)) # jref + ebuf latency
        lmfc = ClockDomainsRenamer("jesd")(lmfc)
        self.submodules.lmfc = lmfc
        self.sync.jesd += lmfc.jref.eq(self.jref)

        # Links
        self.links = links = []
        for n, (phy, lane) in enumerate(zip(phys, transport.source.flatten())):
            phy_cd = phy_clock_domain(self, phy, n, "tx")

            cdc = LiteJESD204BTXCDC(phy, phy_cd)
            setattr(self.submodules, "cdc"+str(n), cdc)

            link = LiteJESD204BLinkTX(32, jesd_settings, n)
            link = ClockDomainsRenamer("jesd")(link)
            self.submodules += link
            links.append(link)
            self.comb += [
                link.reset.eq(~self.enable),
                link.datapath.scrambler.enable.eq(int(scrambling)),
                link.jsync.eq(self.jsync),
                link.jref.eq(self.jref),
                link.lmfc_zero.eq(self.lmfc.zero),
            ]

            # connect data
            self.comb += [
                link.sink.data.eq(lane),
                cdc.sink.valid.eq(1),
                cdc.sink.data.eq(link.source.data),
                cdc.sink.ctrl.eq(link.source.ctrl),
                cdc.source.connect(phy.sink)
            ]

        self.sync.jesd += self.ready.eq(Reduce("AND", [link.ready for link in links]))

    def register_jsync(self, jsync, polarity=0b0):
        self.jsync_registered = True
        _jsync = Signal()
        if isinstance(jsync, Signal):
            self.comb += _jsync.eq(jsync)
        elif isinstance(jsync, Record):
            self.specials += DifferentialInput(jsync.p, jsync.n, _jsync)
        else:
            raise ValueError
        self.specials += MultiReg({0b0:_jsync, 0b1:~_jsync}[polarity], self.jsync, "jesd")

    def register_jref(self, jref):
        self.jref_registered = True
        if isinstance(jref, Signal):
            self.comb += self.jref.eq(jref)
        elif isinstance(jref, Record):
            self.specials += DifferentialInput(jref.p, jref.n, self.jref)
        else:
            raise ValueError

    def do_finalize(self):
        assert hasattr(self, "jsync_registered")
        assert hasattr(self, "jref_registered")

# Core RX ------------------------------------------------------------------------------------------

class LiteJESD204BCoreRX(Module):
    def __init__(self, phys, jesd_settings, converter_data_width, scrambling=True, ilas_check=True, stpl_random=True):
        self.enable = Signal()
        self.jsync  = Signal()
        self.jref   = Signal()
        self.ready  = Signal()

        self.ilas_check  = Signal(reset=int(ilas_check))
        self.stpl_enable = Signal()

        # Receive-mode and first-traffic-sample observation (jesd domain, RX only). ready tells that
        # the lanes are synchronized but lags the real payload by the pipeline depth: the leftovers
        # of a training round (the STPL pattern) keep flowing for a few link clocks after the switch
        # to user samples. These signals tell the two apart for the control module:
        # - locked:           every link is in its data phase (physical lock, no LMFC gating).
        # - training:         the STPL pattern is the selected mode.
        # - training_done:    sticky, a training round has ended (last training end marker).
        # - first_data_valid: the first user word of the current data round has been received.
        # - first_data:       that word (held until the next data round), value kept across a relink.
        # - last_data_valid/last_data: last confirmed user word, sticky across a relink or a new
        #   training round, so software still reads the previous round after a legal relink.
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

        # Transport Layer
        transport = LiteJESD204BTransportRX(jesd_settings, converter_data_width)
        transport = ClockDomainsRenamer("jesd")(transport)
        self.submodules.transport = transport
        for lane in transport.sink.flatten():
            assert len(lane) == 32, lane_data_width_error(jesd_settings, converter_data_width, len(lane), 32)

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

        # LMFC
        lmfc = LMFC(jesd_settings.lmfc_cycles, load=-(1 + 4)) # jref + ebuf latency
        lmfc = ClockDomainsRenamer("jesd")(lmfc)
        self.submodules.lmfc = lmfc
        self.sync.jesd += lmfc.jref.eq(self.jref)

        # Links
        self.links           = links           = []
        self.skew_fifos      = skew_fifos      = []
        self.skew_overflows  = skew_overflows  = []
        self.lane_alignments = lane_alignments = []
        self.lane_realigns   = lane_realigns   = []
        for n, (phy, lane) in enumerate(zip(phys, transport.sink.flatten())):
            phy_cd = phy_clock_domain(self, phy, n, "rx")

            cdc = LiteJESD204BRXCDC(phy, phy_cd)
            setattr(self.submodules, "cdc"+str(n), cdc)

            link = LiteJESD204BLinkRX(32, jesd_settings, n)
            link = ClockDomainsRenamer("jesd")(link)
            self.submodules += link
            links.append(link)
            self.comb += [
                link.reset.eq(~self.enable),
                link.ilas_check.eq(self.ilas_check),
                link.datapath.descrambler.enable.eq(int(scrambling)),
                link.jref.eq(self.jref),
                link.lmfc_zero.eq(self.lmfc.zero),
                phy.rx_align.eq(link.align)
            ]

            # Lanes can become ready up to ~2 multiframes apart (per-lane ILAS end + global
            # release sampled at lmfc.zero), so a single-multiframe FIFO can silently overflow
            # and leave that lane permanently offset; keep 4 multiframes of headroom.
            skew_fifo = SyncFIFO(32, 4*jesd_settings.lmfc_cycles)
            skew_fifo = ClockDomainsRenamer("jesd")(skew_fifo)
            skew_fifo = ResetInserter()(skew_fifo)
            skew_fifos.append(skew_fifo)
            self.submodules += skew_fifo
            self.comb += [
                skew_fifo.reset.eq(~link.ready),
                skew_fifo.we.eq(1),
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

            # Lane byte alignment diagnostics: current position and a sticky flag set when an
            # /R/ character is seen at a different position after the lane locked (a would-be
            # byte rotation, now held off by the aligner).
            lane_realign = Signal()
            lane_alignments.append(link.alignment)
            lane_realigns.append(lane_realign)
            self.sync.jesd += [
                If(~link.ready,
                    lane_realign.eq(0)
                ).Elif(link.realign,
                    lane_realign.eq(1)
                )
            ]

            # connect data
            self.comb += [
                phy.source.connect(cdc.sink),
                link.sink.data.eq(cdc.source.data),
                link.sink.ctrl.eq(cdc.source.ctrl),
                cdc.source.ready.eq(1),
                skew_fifo.din.eq(link.source.data),
                lane.eq(skew_fifo.dout)
            ]

        self.sync.jesd += [
            self.jsync.eq(Reduce("AND", [link.jsync for link in links])),
            If(lmfc.zero,
                self.ready.eq(Reduce("AND", [link.ready for link in links]))
            ),
        ]

        # Receive-mode and first-traffic-sample observation (see the attribute comment). Physical
        # lock is the AND of the per-lane link ready, without the LMFC re-evaluation of ready.
        self.comb += self.locked.eq(Reduce("AND", [link.ready for link in links]))

        # See the JESD204C RX core: a user word is a word that does not match the training pattern,
        # so the training leftovers still in the skew FIFOs never qualify.
        source_flat = Signal(converter_data_width*jesd_settings.nconverters)
        self.comb += source_flat.eq(Cat(*[getattr(transport.source, "converter"+str(i))
            for i in range(jesd_settings.nconverters)]))
        self.sync.jesd += [
            If(~self.ready,
                # Link restarted: the next data round captures its own first word. last_data and
                # training_done are kept, software still reads the previous round after the relink.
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

    def register_jsync(self, jsync, polarity=0b0):
        self.jsync_registered = True
        _jsync = Signal()
        self.comb += _jsync.eq({0b0: self.jsync, 0b1:~self.jsync}[polarity])
        if isinstance(jsync, Signal):
            self.comb += jsync.eq(_jsync)
        elif isinstance(jsync, Record):
            self.specials += DifferentialOutput(_jsync, jsync.p, jsync.n)
        else:
            raise ValueError

    def register_jref(self, jref):
        self.jref_registered = True
        if isinstance(jref, Signal):
            self.comb += self.jref.eq(jref)
        elif isinstance(jref, Record):
            self.specials += DifferentialInput(jref.p, jref.n, self.jref)
        else:
            raise ValueError

    def do_finalize(self):
        assert hasattr(self, "jsync_registered")
        assert hasattr(self, "jref_registered")

# Core Control -------------------------------------------------------------------------------------

class LiteJESD204BCoreControl(Module, AutoCSR):
    # sys_clk_freq: unused, kept (optional) for API compatibility.
    def __init__(self, core, sys_clk_freq=None, default_enable=0, default_ilas_check_disable=0, default_stpl_enable=0,
        with_lane_status = False):
        self.control = CSRStorage(fields=[
            CSRField("enable", size=1, values=[
                ("``0b0``", "JESD core disabled."),
                ("``0b1``", "JESD core enabled.")
            ], reset=default_enable),
            CSRField("ilas_check_disable", size=1, offset=8, values=[
                ("``0b0``", "Enable  RX ILAS Check."),
                ("``0b1``", "Disable RX ILAS Check.")
            # Default: disabled if requested or if the RX core was built with ilas_check=False.
            ], reset=default_ilas_check_disable |
                int(hasattr(core, "ilas_check") and not core.ilas_check.reset.value))
        ])
        # The same register map is used for TX and RX cores (CSR layout kept identical): the RX
        # only fields read 0 and ilas_check_disable has no effect on a TX core.
        self.status = CSRStatus(fields=[
            CSRField("ready", size=1, offset=0, values=[
                ("``0b0``", "JESD core not ready, all links are not synchronized."),
                ("``0b1``", "JESD core ready, all links are synchronized.")
            ]),
            CSRField("sync_n",    size=1, offset=1, description="JESD ``SYNC~`` status."),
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
                description = "LMFC reload value on SYSREF rising edge."),
        ])
        # Receive mode and first traffic sample: physical lock without the LMFC gating of ready, the
        # selected mode, and the first user word after the training round (the STPL leftovers never
        # qualify). RX only, reads 0 on a TX core.
        self.data_status = CSRStatus(fields=[
            CSRField("locked", size=1, offset=0, description="1: every link is in its data phase (physical lock, not gated by the LMFC) (``RX only``, reads 0 on a TX core)."),
            CSRField("training", size=1, offset=1, description="1: the STPL pattern is the selected mode (``RX only``, reads 0 on a TX core)."),
            CSRField("training_done", size=1, offset=2, description="1: a training round ended on this start, held until the next start (``RX only``, reads 0 on a TX core)."),
            CSRField("first_data_valid", size=1, offset=3, description="1: the first user word of this data round was received (``RX only``, reads 0 on a TX core)."),
            CSRField("last_data_valid", size=1, offset=4, description="1: a user word was received since the last start, kept across a relink (``RX only``, reads 0 on a TX core)."),
        ])
        self.first_data = CSRStatus(core.converter_data_width*core.nconverters, description="First user word of the data round (the first samples that are not the training pattern): the converter samples side by side, converter 0 in the least significant bits (``RX only``, reads 0 on a TX core).")
        self.last_data  = CSRStatus(core.converter_data_width*core.nconverters, description="Last confirmed user word: same layout as `first_data`, kept across a relink or a new training round (``RX only``, reads 0 on a TX core).")
        # Optional per-lane status CSRs (opt-in to keep the default CSR mapping unchanged).
        if with_lane_status and hasattr(core, "skew_fifos"):
            self.skew_levels    = CSRStatus(32, description="Per-lane Skew FIFO levels, 8-bit per lane, lane0 in bits [7:0] (``RX only``).")
            self.skew_overflows = CSRStatus(8,  description="Per-lane sticky Skew FIFO overflow flags, cleared on link resync (``RX only``).")
            self.lane_align     = CSRStatus(16, description="Per-lane byte alignment in bits [7:0] (2-bit per lane) and sticky realign flags in bits [11:8], cleared on link resync (``RX only``).")

        # # #

        self.specials += [
            MultiReg(self.control.fields.enable,      core.enable,      "jesd"),
            MultiReg(self.stpl_enable.storage,        core.stpl_enable, "jesd"),
            MultiReg(self.lmfc.fields.load_on_sysref, core.lmfc.load,   "jesd"),
            MultiReg(core.ready,       self.status.fields.ready,  "sys"),
            MultiReg(core.jsync,       self.status.fields.sync_n, "sys"),
            MultiReg(core.training,    self.data_status.fields.training, "sys"),
        ]
        # Error counter: multi-bit word crossed with a handshake (consistent values).
        self.submodules.stpl_errors_cdc = BusSynchronizer(32, "jesd", "sys")
        self.comb += [
            self.stpl_errors_cdc.i.eq(core.stpl.errors),
            self.stpl_errors.status.eq(self.stpl_errors_cdc.o),
        ]
        if hasattr(core, "skew_fifos"):
            self.specials += MultiReg(core.skew_fifos[0].level, self.status.fields.skew_fifo)
            if with_lane_status:
                for n, fifo in enumerate(core.skew_fifos[:4]):
                    level = Signal(8)
                    self.comb    += level.eq(fifo.level)
                    self.specials += MultiReg(level, self.skew_levels.status[8*n:8*(n + 1)])
                for n, overflow in enumerate(core.skew_overflows[:8]):
                    self.specials += MultiReg(overflow, self.skew_overflows.status[n])
                for n, alignment in enumerate(core.lane_alignments[:4]):
                    self.specials += MultiReg(alignment, self.lane_align.status[2*n:2*(n + 1)])
                for n, realign in enumerate(core.lane_realigns[:4]):
                    self.specials += MultiReg(realign, self.lane_align.status[8 + n])
        if hasattr(core, "locked"): # RX only.
            self.specials += [
                MultiReg(core.locked,           self.data_status.fields.locked,           "sys"),
                MultiReg(core.training_done,    self.data_status.fields.training_done,    "sys"),
                MultiReg(core.first_data_valid, self.data_status.fields.first_data_valid, "sys"),
                MultiReg(core.last_data_valid,  self.data_status.fields.last_data_valid,  "sys"),
            ]
            # Traffic words: each crosses with a handshake, so a slow system clock never reads half
            # of one sample and half of the next.
            self.submodules.first_data_cdc = BusSynchronizer(len(core.first_data), "jesd", "sys")
            self.submodules.last_data_cdc  = BusSynchronizer(len(core.last_data),  "jesd", "sys")
            self.comb += [
                self.first_data_cdc.i.eq(core.first_data),
                self.first_data.status.eq(self.first_data_cdc.o),
                self.last_data_cdc.i.eq(core.last_data),
                self.last_data.status.eq(self.last_data_cdc.o),
            ]
        if hasattr(core, "ilas_check"):
            self.comb += core.ilas_check.eq(~self.control.fields.ilas_check_disable)
