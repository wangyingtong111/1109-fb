#
# This file is part of LiteSPI
#
# Copyright (c) 2015 Florent Kermarrec <florent@enjoy-digital.fr>
# Copyright (c) 2020 Antmicro <www.antmicro.com>
# SPDX-License-Identifier: BSD-2-Clause

from collections import OrderedDict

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
        self.grant  = Signal()


class LiteSPICrossbar(Module):
    """SPI Crossbar.

    Arbitrates the PHY between the cores. A grant belongs to the whole command selected by a
    frontend's CS, not only to the cycles where its TX stream has data. A pause in the command
    feed keeps the grant; deasserting CS or asserting the optional ``release``/``cancel`` input
    ends it. The grant and RX destination do not move while a transfer accepted by the PHY is
    still outstanding. ``grant``/``grant_valid`` expose the owner and ``pending`` the outstanding
    response count.

    With a PHY clock domain (``cd`` other than ``"sys"``), the core-to-PHY transfers and the chip
    select cross through the TX AsyncFIFO together: each CS change is a CS-only entry of the FIFO,
    ordered with the transfers, and the PHY side applies it once the PHY has answered every
    transfer queued before it. A CS release, even of one ``sys`` cycle, is therefore never lost
    and never cuts a transfer; ``phy_cs`` and ``phy_source`` give the CS and the transfers in the
    PHY clock domain.
    """
    def __init__(self, cd, cs_width=1):
        self.cd     = cd
        self.users  = []
        self.master = LiteSPIMasterPort()

        self.cs             = Signal(cs_width)
        self.user_cs_signal = []
        self.user_request   = []
        self.user_release   = []
        self.user_transaction = []
        self.user_ports       = []

        if cd != "sys":
            rx_cdc = stream.AsyncFIFO(spi_phy2core_layout, 32, buffered=True)
            tx_cdc = stream.AsyncFIFO(spi_core2phy_layout + [("cs", cs_width), ("cs_only", 1)], 32, buffered=True)
            self.submodules.rx_cdc = ClockDomainsRenamer({"write": cd, "read": "sys"})(rx_cdc)
            self.submodules.tx_cdc = ClockDomainsRenamer({"write": "sys", "read": cd})(tx_cdc)
            self.phy_source = stream.Endpoint(spi_core2phy_layout)
            self.phy_cs     = Signal(cs_width)
            self.comb += self.rx_cdc.source.connect(self.master.sink)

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
                    self.master.source.connect(self.tx_cdc.sink),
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
                    self.tx_cdc.source.connect(self.phy_source, omit={"cs", "cs_only"}),
                )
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

    def get_port(self, cs, request = None, release = None, cancel = None):
        user_port     = LiteSPISlavePort()
        internal_port = LiteSPISlavePort()

        tx_stream = user_port.sink

        self.comb += tx_stream.connect(internal_port.sink)

        rx_stream = internal_port.source

        self.comb += rx_stream.connect(user_port.source)

        if request is None:
            request = Signal()
            self.comb += request.eq(cs != 0)

        if release is not None and cancel is not None:
            raise ValueError("Specify either release or cancel, not both.")
        if release is None:
            release = cancel if cancel is not None else Signal()

        self.users.append(internal_port)
        self.user_cs_signal.append(cs)
        self.user_request.append(request)
        self.user_release.append(release)
        self.user_transaction.append(cs != 0)
        self.user_ports.append(user_port)

        return user_port

    def do_finalize(self):
        self.submodules.rr = RoundRobin(len(self.users))
        rr = self.rr

        self.grant       = Signal(max=max(2, len(self.users)))
        self.grant_valid = Signal()
        self.pending     = pending = Signal(8)

        # TX
        self.submodules.tx_mux = tx_mux = stream.Multiplexer(spi_core2phy_layout, len(self.users))

        # RX
        self.submodules.rx_demux = rx_demux = stream.Demultiplexer(spi_phy2core_layout, len(self.users))

        for i, user in enumerate(self.users):
            self.comb += [
                user.sink.connect(getattr(tx_mux, f"sink{i}")),
                getattr(rx_demux, f"source{i}").connect(user.source),
            ]

        # A frontend owns the PHY for the whole command, not only while its TX stream has data.
        # `cs` therefore also holds the grant: a temporary gap in the command feed (for example
        # while software writes the next transfer) is not a release. Deasserting `cs` or
        # asserting the optional `release`/`cancel` input ends the command.
        request = Signal(len(self.users))
        self.comb += request.eq(Cat(*[
            (req | transaction) & ~rel
            for req, transaction, rel in zip(
                self.user_request, self.user_transaction, self.user_release)
        ]))

        # Keep the current grant while a transfer it accepted is still to be answered. This
        # covers the edge where the frontend releases CS in the same cycle as the last TX
        # handshake, and keeps the RX demultiplexer on the owner of every outstanding word.
        tx_accept = self.master.source.valid & self.master.source.ready
        rx_accept = self.master.sink.valid & self.master.sink.ready
        owner_request = Array([request[i] for i in range(len(self.users))])[self.grant]
        owner_release = Signal()
        self.comb += Case(self.grant, dict(
            [(i, owner_release.eq(rel)) for i, rel in enumerate(self.user_release)],
            default = owner_release.eq(0),
        ))
        self.comb += [
            If(self.grant_valid & ((pending != 0) | tx_accept),
                Case(self.grant, dict(
                    [(i, rr.request.eq(1 << i)) for i in range(len(self.users))],
                    default = rr.request.eq(request),
                )),
            ).Else(
                rr.request.eq(request),
            ),
        ]

        self.sync += [
            If(~self.grant_valid,
                If(request != 0,
                    self.grant_valid.eq(1),
                ),
            ).Elif((pending == 0) & ~tx_accept & ~owner_request,
                If(request != 0,
                    self.grant_valid.eq(1),
                ).Else(
                    self.grant_valid.eq(0),
                ),
            ),
            If(tx_accept & ~rx_accept,
                pending.eq(pending + 1),
            ).Elif(rx_accept & ~tx_accept,
                If(pending != 0,
                    pending.eq(pending - 1),
                ),
            ),
        ]

        self.comb += [
            self.grant.eq(rr.grant),

            self.tx_mux.source.connect(self.master.source, omit={"valid", "ready"}),
            self.master.source.valid.eq(self.tx_mux.source.valid & self.grant_valid & ~owner_release),
            self.tx_mux.source.ready.eq(self.master.source.ready & self.grant_valid & ~owner_release),
            self.tx_mux.sel.eq(self.grant),

            self.master.sink.connect(self.rx_demux.sink),
            self.rx_demux.sel.eq(self.grant),

            If(self.grant_valid,
                Case(self.grant, dict(
                    [(i, If(~rel,
                        self.cs.eq(cs),
                    ).Else(
                        self.cs.eq(0),
                    )) for i, (cs, rel) in enumerate(zip(
                        self.user_cs_signal, self.user_release))],
                    default = self.cs.eq(0),
                )),
            ).Else(
                self.cs.eq(0),
            ),
        ]

        for i, port in enumerate(self.user_ports):
            self.comb += port.grant.eq(self.grant_valid & (self.grant == i))
