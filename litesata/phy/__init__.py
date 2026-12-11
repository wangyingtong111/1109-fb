#
# This file is part of LiteSATA.
#
# Copyright (c) 2019-2024 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import re

from litex.gen import *

from litesata.common import *
from litesata.phy.ctrl import *
from litesata.phy.datapath import *

# LiteSATAPHY --------------------------------------------------------------------------------------

class LiteSATAPHY(LiteXModule):
    """SATA PHY

    Manages the low level interface between the SATA core and the device.

    This module uses FPGA transceivers (high speed serializers/deserializers) to
    communicate with SATA devices. Since transceivers are primitives inside the
    FPGA, the device and transceiver type are used to select the right PHY. The
    PHY is composed of three main modules:
    - Transceiver and clocking (vendor specific)
    - Control (vendor agnostic)
    - Datapath (vendor agnostic)

    The architecture is modular enough to support additional PHYs.
    """
    def __init__(self, device, pads, gen, clk_freq, refclk=None, data_width=16,
                 qpll=None, gt_type="GTY", use_gtgrefclk=True, with_csr=True,
                 dual=0, channel=0, link_down_timeout=100e-3, link_event_depth=16):
        self.pads   = pads
        self.gen    = gen
        self.refclk = refclk

        # Control/Status.
        self.enable = Signal()
        self.ready  = Signal()

        # Transceiver / Clocks.
        # ---------------------

        ctrl_cls = LiteSATAPHYCtrl

        # Kintex7.
        if re.match("^xc7k", device):
            from litesata.phy.k7sataphy import K7LiteSATAPHYCRG, K7LiteSATAPHY
            self.phy = K7LiteSATAPHY(pads, gen, clk_freq, data_width)
            self.crg = K7LiteSATAPHYCRG(refclk, pads, self.phy, gen)

        # Artix7.
        elif re.match("^xc7a", device):
            from litesata.phy.a7sataphy import A7LiteSATAPHYCRG, A7LiteSATAPHY
            self.phy = A7LiteSATAPHY(pads, gen, clk_freq, data_width, tx_buffer_enable=True, qpll=qpll)
            self.crg = A7LiteSATAPHYCRG(refclk, pads, self.phy, gen,  tx_buffer_enable=True)

        # Kintex/Virtex UltraScale GTH (GTHE3).
        elif re.match("^xc[kv]u[0-9]+(-|$)", device):
            from litesata.phy.gth3sataphy import GTH3LiteSATAPHYCRG, GTH3LiteSATAPHY
            self.phy = GTH3LiteSATAPHY(pads, gen, clk_freq, data_width)
            self.crg = GTH3LiteSATAPHYCRG(refclk, pads, self.phy, gen)

        # Artix/Kintex/Virtex/Zynq UltraScale+.
        elif re.match("^xc([akv]u[0-9]+p|zu[0-9])", device):
            # Artix UltraScale+ only provides GTH transceivers.
            if re.match("^xcau", device):
                gt_type = "GTH"
            if gt_type == "GTY":
                # GTY transceiver for Virtex/Kintex UltraScale+ (GTYE4).
                from litesata.phy.gty4sataphy import GTY4LiteSATAPHYCRG, GTY4LiteSATAPHY
                self.phy = GTY4LiteSATAPHY(pads, gen, clk_freq, data_width, use_gtgrefclk=use_gtgrefclk)
                self.crg = GTY4LiteSATAPHYCRG(refclk, pads, self.phy, gen)
            elif gt_type == "GTH":
                # GTH transceiver for Artix/Kintex/Zynq UltraScale+ (GTHE4).
                from litesata.phy.gth4sataphy import GTH4LiteSATAPHYCRG, GTH4LiteSATAPHY
                self.phy = GTH4LiteSATAPHY(pads, gen, clk_freq, data_width, use_gtgrefclk=use_gtgrefclk)
                self.crg = GTH4LiteSATAPHYCRG(refclk, pads, self.phy, gen)
            else:
                raise NotImplementedError(f"Unsupported GT type. : {gt_type}")

        # ECP5.
        elif re.match("^LFE5UM5G-", device):
            if gen != "gen2":
                raise NotImplementedError("ECP5 SATA currently supports Gen2 only.")
            from litesata.phy.ecp5sataphy import \
                ECP5LiteSATAPHYCRG, ECP5LiteSATAPHY, ECP5LiteSATAPHYCtrl
            self.phy = ECP5LiteSATAPHY(
                refclk, pads, gen, clk_freq, data_width, dual=dual, channel=channel)
            self.crg = ECP5LiteSATAPHYCRG(self.phy)
            ctrl_cls = ECP5LiteSATAPHYCtrl

        # Unknown.
        else:
            raise NotImplementedError(f"Unsupported {device} Device.")

        # Control.
        # --------
        self.ctrl = ctrl_cls(self.phy, self.crg, clk_freq)

        # Datapath.
        # ---------
        self.datapath = LiteSATAPHYDatapath(self.phy, self.ctrl)
        self.comb += [
            self.ctrl.rx_idle.eq(self.datapath.rx_idle),
            self.ctrl.misalign.eq(self.datapath.misalign)
        ]
        self.sink, self.source = self.datapath.sink, self.datapath.source

        # Restart/Status.
        # ---------------
        if hasattr(self.phy, "tx_init") and hasattr(self.phy, "rx_init"):
            self.comb += self.phy.tx_init.restart.eq(~self.enable)
            self.comb += self.phy.rx_init.restart.eq(~self.enable | self.ctrl.rx_reset)
        elif hasattr(self.phy, "serdes"):
            self.comb += self.phy.serdes.init.rst.eq(~self.enable)
        self.comb += self.ready.eq(self.phy.ready & self.ctrl.ready)

        # Link events.
        # ------------
        # Debounce threshold in cycles. A runtime CSR rewrites it when the CSR bank is present;
        # each episode latches the value in force when it starts (see LiteSATAPHYLinkEventLogger).
        link_down_cycles              = int(link_down_timeout*clk_freq)
        self.link_down_cycles_reset   = link_down_cycles
        self.link_down_cycles         = Signal(32, reset=link_down_cycles)
        self.link_monitor   = LiteSATAPHYLinkMonitor(self.ready, down_cycles=link_down_cycles)
        self.link_up        = self.link_monitor.link_up
        self.connect_irq    = self.link_monitor.connect
        self.disconnect_irq = self.link_monitor.disconnect

        # Link event logger: full history of the raw ready episodes (transients, disconnects,
        # recoveries) alongside the debounced link state above. Always instantiated; the CSR bank
        # below only exists with with_csr.
        self.link_logger = LiteSATAPHYLinkEventLogger(self.ready, self.link_down_cycles,
            depth=link_event_depth)
        self.link_event_depth = link_event_depth

        # CSRs.
        # -----
        if with_csr:
            self.add_csr()

    def  add_csr(self):
        self._enable = CSRStorage(reset=1)
        self._status = CSRStatus(fields=[
            CSRField("ready", size=1, values=[
                    ("``0b0``", "PHY not initialized."),
                    ("``0b1``", "PHY initialized and ready.")
            ]),
            CSRField("tx_ready", size=1, values=[
                    ("``0b0``", "TX not initialized."),
                    ("``0b1``", "TX initialized and ready.")
            ]),
            CSRField("rx_ready", size=1, values=[
                    ("``0b0``", "RX not initialized."),
                    ("``0b1``", "RX initialized and ready.")
            ]),
            CSRField("ctrl_ready", size=1, values=[
                    ("``0b0``", "Ctrl/OOB not initialized."),
                    ("``0b1``", "Ctrl/OOB initialized and ready.")
            ]),
            CSRField("link_up", size=1, values=[
                    ("``0b0``", "Link down (debounced)."),
                    ("``0b1``", "Link up.")
            ]),
        ])

        self.comb += self.enable.eq(self._enable.storage)
        self.comb += self._status.fields.ready.eq(self.phy.ready & self.ctrl.ready)
        if hasattr(self.phy, "tx_init") and hasattr(self.phy, "rx_init"):
            self.comb += self._status.fields.tx_ready.eq(self.phy.tx_init.done)
            self.comb += self._status.fields.rx_ready.eq(self.phy.rx_init.done)
        elif hasattr(self.phy, "serdes"):
            self.comb += self._status.fields.tx_ready.eq(self.phy.serdes.tx_ready)
            self.comb += self._status.fields.rx_ready.eq(self.phy.serdes.rx_ready)
        else:
            self.comb += self._status.fields.tx_ready.eq(self.phy.ready)
            self.comb += self._status.fields.rx_ready.eq(self.phy.ready)
        self.comb += self._status.fields.ctrl_ready.eq(self.ctrl.ready)
        self.comb += self._status.fields.link_up.eq(self.link_up)

        # Link event logger.
        # ------------------
        logger = self.link_logger

        # Runtime debounce threshold of the logger (the debounced link_up of the monitor keeps its
        # build-time value). An episode evaluates against the value latched when it starts.
        self._link_event_threshold = CSRStorage(32, reset=self.link_down_cycles_reset,
            description="Link event threshold in sys cycles: a ready-low episode below it is a "
            "TRANSIENT, at or above it a DISCONNECT/RECOVERY. Latched per episode at its start.")
        self.comb += self.link_down_cycles.eq(self._link_event_threshold.storage)

        self._link_event_control = CSRStorage(fields=[
            CSRField("pop",   size=1, pulse=True, description="Write 1: pop the head record of the event FIFO."),
            CSRField("clear", size=1, pulse=True, description="Write 1: flush the event FIFO and reset the "
                "sequence/dropped/event counters (the cycle counter keeps running)."),
        ])
        self.comb += [
            logger.pop.eq(self._link_event_control.fields.pop),
            logger.clear.eq(self._link_event_control.fields.clear),
        ]

        self._link_event_status = CSRStatus(fields=[
            CSRField("head_valid", size=1, values=[
                    ("``0b0``", "Event FIFO empty."),
                    ("``0b1``", "A record is available in the event head registers.")
            ]),
            CSRField("overflow",   size=1,
                description="Strobe: the last emitted event was dropped because the FIFO was full."),
            CSRField("level",      size=bits_for(self.link_event_depth),
                description="Records currently held in the event FIFO."),
            CSRField("head_overflow", size=1,
                description="Overflow flag of the head record: an earlier event was already lost."),
        ])
        self.comb += [
            self._link_event_status.fields.head_valid.eq(logger.head_valid),
            self._link_event_status.fields.overflow.eq(logger.overflow),
            self._link_event_status.fields.level.eq(logger.level),
            self._link_event_status.fields.head_overflow.eq(logger.head_ovf),
        ]

        # Head record, packed into three 32-bit words.
        self._link_event_head0 = CSRStatus(32,
            description="Event head word 0: sequence and classification.")
        self.comb += self._link_event_head0.status.eq(Cat(
            logger.head_seq,
            logger.head_type,
            logger.head_ready,
            logger.head_link,
        ))
        self._link_event_head1 = CSRStatus(32,
            description="Event head word 1: duration of the episode in sys cycles.")
        self.comb += self._link_event_head1.status.eq(logger.head_cycles)
        self._link_event_head2 = CSRStatus(32,
            description="Event head word 2: threshold (sys cycles) the episode was judged against.")
        self.comb += self._link_event_head2.status.eq(logger.head_limit)

        # Counters.
        self._link_event_cycles = CSRStatus(32,
            description="Free-running sys cycle counter (wraps, unaffected by clear).")
        self._link_event_dropped = CSRStatus(32,
            description="Events dropped on FIFO overflow since the last clear.")
        self._link_event_event_count = CSRStatus(32,
            description="Events emitted since the last clear, including dropped ones.")
        self.comb += [
            self._link_event_cycles.status.eq(logger.cycle),
            self._link_event_dropped.status.eq(logger.dropped),
            self._link_event_event_count.status.eq(logger.event_count),
        ]
