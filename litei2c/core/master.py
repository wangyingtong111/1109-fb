#
# This file is part of LiteI2C
#
# Copyright (c) 2024 Fin Maaß <f.maass@vogl-electronic.com>
# SPDX-License-Identifier: BSD-2-Clause

from migen import *

from litex.gen import *

from litex.soc.interconnect import stream
from litex.soc.interconnect.csr import *
from litex.soc.interconnect.csr_eventmanager import *

from litei2c.common import *


class LiteI2CMaster(LiteXModule):
    """Generic LiteI2C Master

    The ``LiteI2CMaster`` class provides a generic I2C master that can be controlled using CSRs.

    Parameters
    ----------
    tx_fifo_depth : int
        Depth of the internal TX FIFO (transfer requests).

    rx_fifo_depth : int
        Depth of the internal RX FIFO (transfer statuses and read data).

    with_irq : bool
        Adds an ``ev`` EventManager with an ``rx_ready`` event (RX FIFO not empty).

    Attributes
    ----------
    source : Endpoint(i2c_phy2core_layout), out
        Data stream.

    sink : Endpoint(i2c_core2phy_layout), in
        Control stream.

    active : Signal(), out
        Enable signal.

    """
    def __init__(self, tx_fifo_depth=1, rx_fifo_depth=1, with_irq=False):
        self.sink   = stream.Endpoint(i2c_phy2core_layout)
        self.source = stream.Endpoint(i2c_core2phy_layout)
        self.active = Signal()

        self._active = CSRStorage()
        self._settings = CSRStorage(fields=[
            CSRField("len_tx",   size=3, offset=0,  description="I2C tx Xfer length (in bytes). Set to a value greater than 4 to announce more data has to be transmitted."),
            CSRField("len_rx",   size=3, offset=8,  description="I2C rx Xfer length (in bytes). Set to a value greater than 4 to announce more data has to be received."),
            CSRField("recover",  size=1, offset=16, description="I2C recover bus. If set, the I2C bus will be recovered."),
        ], description="I2C transfer settings")
        self._addr = CSRStorage(self.source.addr.nbits)
        self._rxtx = CSR(self.source.data.nbits)
        self._status = CSRStatus(fields=[
            CSRField("tx_ready", size=1, offset=0, description="TX FIFO is not full."),
            CSRField("rx_ready", size=1, offset=1, description="RX FIFO is not empty."),
            CSRField("seq",      size=4, offset=2, description="Rolling sequence of the head result."),
            CSRField("nack", size=1, offset=8, description="Transfer not acknowledged (address or data NACK), also set with bus_error."),
            CSRField("bus_error", size=1, offset=9, description="I2C bus error on transfer."),
            CSRField("stage",    size=3, offset=10, values=[
                ("0", "idle"), ("1", "start"), ("2", "address"), ("3", "write_data"),
                ("4", "read_data"), ("5", "repeated_start"), ("6", "stop"), ("7", "bus"),
            ], description="Protocol phase reached by the head result."),
            CSRField("error",    size=3, offset=13, values=[
                ("0", "none"), ("1", "address_nack"), ("2", "write_data_nack"),
                ("3", "read_data_nack"), ("4", "bus_error"), ("5", "arbitration_lost"),
                ("6", "timeout"), ("7", "nack"),
            ], description="Classified failure of the head result."),
            CSRField("tx_unfinished", size=1, offset=16, description="Another tx transfer is expected."),
            CSRField("rx_unfinished", size=1, offset=17, description="Another rx transfer is expected."),
            CSRField("tx_acked", size=3, offset=18, description="Transmit data bytes acknowledged in the head chunk (0-4)."),
            CSRField("rx_count", size=3, offset=21, description="Receive data bytes returned in the head chunk (0-4).")
        ])

        # FIFOs.
        self.tx_fifo = tx_fifo = stream.SyncFIFO(i2c_core2phy_layout, depth=tx_fifo_depth)
        self.rx_fifo = rx_fifo = stream.SyncFIFO(i2c_phy2core_layout, depth=rx_fifo_depth)
        self.comb += self.sink.connect(rx_fifo.sink)
        self.comb += tx_fifo.source.connect(self.source)

        # I2C Enable.
        self.comb += self.active.eq(self._active.storage)

        # I2C TX.
        self.comb += [
            If(self._rxtx.wr_stb, tx_fifo.sink.valid.eq(1)),
            self._status.fields.tx_ready.eq(tx_fifo.sink.ready),
            tx_fifo.sink.data.eq(self._rxtx.wr_data),
            tx_fifo.sink.addr.eq(self._addr.storage),
            tx_fifo.sink.len_tx.eq(self._settings.fields.len_tx),
            tx_fifo.sink.len_rx.eq(self._settings.fields.len_rx),
            tx_fifo.sink.recover.eq(self._settings.fields.recover),
            tx_fifo.sink.last.eq(1),
        ]

        # I2C RX.
        self.comb += [
            If(self._rxtx.rd_stb, rx_fifo.source.ready.eq(1)),
            self._status.fields.rx_ready.eq(rx_fifo.source.valid),
            self._status.fields.nack.eq(rx_fifo.source.nack),
            self._status.fields.bus_error.eq(rx_fifo.source.bus_error),
            self._status.fields.tx_unfinished.eq(rx_fifo.source.unfinished_tx),
            self._status.fields.rx_unfinished.eq(rx_fifo.source.unfinished_rx),
            self._rxtx.rd_data.eq(rx_fifo.source.data),
            self._status.fields.seq.eq(rx_fifo.source.seq),
            self._status.fields.stage.eq(rx_fifo.source.stage[0:3]),
            self._status.fields.error.eq(rx_fifo.source.error),
            self._status.fields.tx_acked.eq(rx_fifo.source.tx_acked),
            self._status.fields.rx_count.eq(rx_fifo.source.rx_count),
        ]

        if with_irq:
            self.ev            = EventManager()
            self.ev.rx_ready   = EventSourceProcess(edge="rising")
            self.ev.finalize()

            self.comb += [
                self.ev.rx_ready.trigger.eq(rx_fifo.source.valid),
            ]

        # Compact, non-destructive view of the head result. Reading this register does not pop
        # the RX FIFO; reading master_rxtx advances the FIFO as in the established contract.
        self._result = CSRStatus(fields=[
            CSRField("stage",           size=4, offset=0, description="Protocol phase reached by the result."),
            CSRField("error",           size=3, offset=4, description="Classified transfer result."),
            CSRField("tx_acked",       size=3, offset=7, description="Acknowledged transmit bytes in this chunk."),
            CSRField("rx_count",        size=3, offset=10, description="Received bytes in this chunk."),
            CSRField("addr",            size=7, offset=13, description="Target address of the result."),
            CSRField("seq",             size=4, offset=20, description="Rolling result sequence."),
            CSRField("nack",            size=1, offset=24, description="Transfer not acknowledged."),
            CSRField("bus_error",       size=1, offset=25, description="Bus error."),
            CSRField("tx_unfinished",   size=1, offset=26, description="Another transmit chunk is expected."),
            CSRField("rx_unfinished",   size=1, offset=27, description="Another receive chunk is expected."),
            CSRField("valid",           size=1, offset=28, description="A result is available at the RX FIFO head."),
        ], description="Compact transaction result record at the RX FIFO head.")
        self.comb += [
            self._result.fields.stage.eq(rx_fifo.source.stage),
            self._result.fields.error.eq(rx_fifo.source.error),
            self._result.fields.tx_acked.eq(rx_fifo.source.tx_acked),
            self._result.fields.rx_count.eq(rx_fifo.source.rx_count),
            self._result.fields.addr.eq(rx_fifo.source.addr),
            self._result.fields.seq.eq(rx_fifo.source.seq),
            self._result.fields.nack.eq(rx_fifo.source.nack),
            self._result.fields.bus_error.eq(rx_fifo.source.bus_error),
            self._result.fields.tx_unfinished.eq(rx_fifo.source.unfinished_tx),
            self._result.fields.rx_unfinished.eq(rx_fifo.source.unfinished_rx),
            self._result.fields.valid.eq(rx_fifo.source.valid),
        ]
