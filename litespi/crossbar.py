#
# This file is part of LiteSPI
#
# Copyright (c) 2015 Florent Kermarrec <florent@enjoy-digital.fr>
# Copyright (c) 2020 Antmicro <www.antmicro.com>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *
from migen.genlib.roundrobin import RoundRobin
from litespi.common import *

from litex.soc.interconnect import stream


class LiteSPIMasterPort:
    def __init__(self):
        self.source = stream.Endpoint(spi_core2phy_layout)
        self.sink   = stream.Endpoint(spi_phy2core_layout)


class LiteSPISlavePort:
    def __init__(self):
        self.source = stream.Endpoint(spi_phy2core_layout)
        self.sink   = stream.Endpoint(spi_core2phy_layout)


class LiteSPICrossbar(Module):
    """SPI Crossbar.

    Arbitrates the PHY between the cores. With a PHY clock domain (``cd`` other than ``"sys"``),
    the core-to-PHY transfers and the chip select cross through the TX AsyncFIFO together: each CS
    change is a CS-only entry of the FIFO, ordered with the transfers, and the PHY side applies it
    once the PHY has answered every transfer queued before it. A CS release, even of one ``sys``
    cycle, is therefore never lost and never cuts a transfer; ``phy_cs`` and ``phy_source`` give
    the CS and the transfers in the PHY clock domain.

    Every transfer the PHY actually accepts keeps its originating port as an owner tag. The tag is
    captured on the transfer handshake (never from the live arbiter grant) and carried in an ordered
    queue that runs in the same clock domain as the transfers; with a separate PHY clock domain
    the tag rides the TX/RX AsyncFIFOs. Each PHY answer is therefore routed to the port whose
    accepted transfer produced it. An answer already in flight stays with its original initiator
    when that port stops reading, issues an identical request, or releases its CS for a single
    cycle, and when another port becomes the arbitration candidate. A transfer the PHY never
    accepts gets no tag and can never complete on a port; the tag queue depth bounds the transfers
    in flight.
    """
    def __init__(self, cd, cs_width=1):
        self.cd     = cd
        self.users  = []
        self.master = LiteSPIMasterPort()

        self.cs           = Signal(cs_width)
        self.user_cs      = []
        self.user_request = []

        # Width of an owner tag: enough for every port index, fixed after do_finalize.
        self._owner_width = 1

        if cd != "sys":
            owner_layout = [("owner", self._owner_width)]
            rx_cdc = stream.AsyncFIFO(spi_phy2core_layout + owner_layout, 32, buffered=True)
            tx_cdc = stream.AsyncFIFO(
                spi_core2phy_layout
                + [("cs", cs_width), ("cs_only", 1)] + owner_layout,
                32, buffered=True)
            self.submodules.rx_cdc = ClockDomainsRenamer({"write": cd, "read": "sys"})(rx_cdc)
            self.submodules.tx_cdc = ClockDomainsRenamer({"write": "sys", "read": cd})(tx_cdc)
            self.phy_source = stream.Endpoint(spi_core2phy_layout)
            self.phy_cs     = Signal(cs_width)
            # PHY answers enter here (PHY clock domain) before crossing back to sys.
            self.phy_sink   = stream.Endpoint(spi_phy2core_layout)

            # Ordered owner tags of the transfers the PHY has accepted, held in the PHY clock
            # domain. The head tag is attached to the next ordered PHY answer.
            tag_fifo = stream.SyncFIFO(owner_layout, 32)
            self.submodules.tag_fifo = ClockDomainsRenamer(cd)(tag_fifo)

            # CS Crossing (sys side): a CS change goes in the FIFO as a CS-only entry, before the
            # transfers that follow it. A release (CS active, then changed) is remembered until
            # its entry is written, so a one-cycle release is not lost when the FIFO is full.
            cs_sent         = Signal(cs_width)
            cs_release      = Signal()
            cs_need_release = Signal()
            self.comb += cs_need_release.eq(cs_release | ((cs_sent != 0) & (self.cs != cs_sent)))
            self.comb += [
                If(cs_need_release,
                    self.tx_cdc.sink.valid.eq(1),
                    self.tx_cdc.sink.cs.eq(0),
                    self.tx_cdc.sink.cs_only.eq(1),
                ).Elif(self.cs != cs_sent,
                    self.tx_cdc.sink.valid.eq(1),
                    self.tx_cdc.sink.cs.eq(self.cs),
                    self.tx_cdc.sink.cs_only.eq(1),
                ).Else(
                    self.master.source.connect(self.tx_cdc.sink, omit={"owner"}),
                    self.tx_cdc.sink.cs.eq(cs_sent),
                )
            ]
            self.sync += [
                If(self.tx_cdc.sink.valid & self.tx_cdc.sink.ready & self.tx_cdc.sink.cs_only,
                    cs_sent.eq(self.tx_cdc.sink.cs),
                ),
                If(cs_need_release,
                    cs_release.eq(~self.tx_cdc.sink.ready),
                ),
            ]

            # CS Crossing (PHY side): apply a CS-only entry once the PHY has answered every
            # transfer it accepted (one answer per transfer), so CS never changes mid-transfer.
            pending = Signal(8)
            sync_cd = getattr(self.sync, cd)
            self.comb += [
                If(self.tx_cdc.source.cs_only,
                    self.tx_cdc.source.ready.eq(pending == 0),
                ).Else(
                    self.tx_cdc.source.connect(self.phy_source, omit={"cs", "cs_only", "owner"}),
                )
            ]

            # Capture the owner of each transfer the PHY accepts, in the PHY clock domain, exactly
            # once per handover. The owner travels with the transfer in the TX AsyncFIFO.
            transfer_handover = self.phy_source.valid & self.phy_source.ready
            self.comb += [
                tag_fifo.sink.valid.eq(transfer_handover),
                tag_fifo.sink.owner.eq(self.tx_cdc.source.owner),
            ]
            sync_cd += [
                If(self.tx_cdc.source.valid & self.tx_cdc.source.ready & self.tx_cdc.source.cs_only,
                    self.phy_cs.eq(self.tx_cdc.source.cs),
                ),
                If(self.phy_source.valid & self.phy_source.ready,
                    If(~(self.rx_cdc.sink.valid & self.rx_cdc.sink.ready),
                        pending.eq(pending + 1),
                    )
                ).Elif(self.rx_cdc.sink.valid & self.rx_cdc.sink.ready,
                    pending.eq(pending - 1),
                ),
            ]

            # RX Crossing (PHY side): attach the head owner tag to each answer entering the RX
            # FIFO and pop the tag on the same handshake.
            answer_handover = self.phy_sink.valid & self.rx_cdc.sink.ready
            self.comb += [
                self.rx_cdc.sink.valid.eq(self.phy_sink.valid),
                self.rx_cdc.sink.data.eq(self.phy_sink.data),
                self.rx_cdc.sink.owner.eq(tag_fifo.source.owner),
                self.phy_sink.ready.eq(self.rx_cdc.sink.ready),
                tag_fifo.source.ready.eq(answer_handover),
            ]

    def get_port(self, cs, request = None):
        user_port     = LiteSPISlavePort()
        internal_port = LiteSPISlavePort()

        tx_stream = user_port.sink
        self.comb += tx_stream.connect(internal_port.sink)

        rx_stream = internal_port.source
        self.comb += rx_stream.connect(user_port.source)

        if request is None:
            request = Signal()
            self.comb += request.eq(cs != 0)

        self.users.append(internal_port)
        self.user_cs.append(self.cs.eq(cs))
        self.user_request.append(request)

        return user_port

    def do_finalize(self):
        n_users           = len(self.users)
        self._owner_width  = max(1, bits_for(max(1, n_users) - 1))

        self.submodules.rr = RoundRobin(n_users)

        # TX
        self.submodules.tx_mux = tx_mux = stream.Multiplexer(spi_core2phy_layout, n_users)

        # RX
        self.submodules.rx_demux = rx_demux = stream.Demultiplexer(spi_phy2core_layout, n_users)

        for i, user in enumerate(self.users):
            self.comb += [
                user.sink.connect(getattr(tx_mux, f"sink{i}")),
                getattr(rx_demux, f"source{i}").connect(user.source),
            ]

        # The arbiter owner is captured only on a transfer handshake, so later arbitration changes
        # never re-home an answer already in flight.
        tx_owner = Signal(self._owner_width)
        self.comb += [
            self.rr.request.eq(Cat(self.user_request)),
            tx_owner.eq(self.rr.grant),
            tx_mux.sel.eq(self.rr.grant),
            Case(self.rr.grant, dict(enumerate(self.user_cs))),
        ]

        if self.cd == "sys":
            # Same clock domain: the muxed transfer goes straight to the PHY. An ordered owner FIFO
            # remembers the originating port of every accepted transfer.
            self.comb += tx_mux.source.connect(self.master.source)
            tx_accepted = tx_mux.source.valid & tx_mux.source.ready

            owner_fifo = stream.SyncFIFO([("owner", self._owner_width)], 32)
            self.submodules.owner_fifo = owner_fifo
            self.comb += [
                owner_fifo.sink.valid.eq(tx_accepted),
                owner_fifo.sink.owner.eq(tx_owner),
            ]

            # Route every answer from the head owner tag rather than the live arbiter grant.
            self.comb += self.master.sink.connect(rx_demux.sink)
            self.comb += rx_demux.sel.eq(owner_fifo.source.owner)
            self.comb += owner_fifo.source.ready.eq(rx_demux.sink.valid & rx_demux.sink.ready)
        else:
            # Separate PHY clock domain: tag each transfer with the arbiter owner as it enters the
            # TX AsyncFIFO (CS-only entries are not transfers and are not tagged).
            self.comb += tx_mux.source.connect(self.master.source)
            self.comb += self.tx_cdc.sink.owner.eq(tx_owner)

            # Route every sys-side answer from the tag carried back with it; strip the owner field
            # before the demux and the cores.
            self.comb += self.rx_cdc.source.connect(rx_demux.sink, omit={"owner"})
            self.comb += rx_demux.sel.eq(self.rx_cdc.source.owner)
