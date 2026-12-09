#
# This file is part of LiteSPI
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import run_simulation

from litespi.core.master import LiteSPIMaster


class TestSPIMaster(unittest.TestCase):
    def test_phyconfig_len_matches_stream_width(self):
        dut = LiteSPIMaster()

        self.assertEqual(len(dut._phyconfig.fields.len), len(dut.source.len))

    def test_queued_entries_keep_admitted_cs_and_configuration(self):
        dut   = LiteSPIMaster(cs_width=2, tx_fifo_depth=4)
        sent  = []
        held  = []

        def drive():
            yield dut.source.ready.eq(0)

            yield dut._cs.storage.eq(0b01)
            yield dut._phyconfig.fields.len.eq(8)
            yield dut._phyconfig.fields.width.eq(1)
            yield dut._phyconfig.fields.mask.eq(0b00000001)
            yield
            yield dut._rxtx.wr_data.eq(0x21)
            yield dut._rxtx.wr_stb.eq(1)
            yield
            yield dut._rxtx.wr_stb.eq(0)

            yield dut._cs.storage.eq(0b10)
            yield dut._phyconfig.fields.len.eq(16)
            yield dut._phyconfig.fields.width.eq(2)
            yield dut._phyconfig.fields.mask.eq(0b00000011)
            yield
            yield dut._rxtx.wr_data.eq(0x39)
            yield dut._rxtx.wr_stb.eq(1)
            yield
            yield dut._rxtx.wr_stb.eq(0)

            for step in range(8):
                yield
                if (yield dut.source.valid):
                    held.append((
                        step,
                        (yield dut.source.data),
                        (yield dut.cs),
                        (yield dut.source.len),
                        (yield dut.source.width),
                    ))

            yield dut.source.ready.eq(1)
            for _ in range(16):
                yield
                if (yield dut.source.valid) and (yield dut.source.ready):
                    sent.append((
                        (yield dut.source.data),
                        (yield dut.cs),
                        (yield dut.source.len),
                        (yield dut.source.width),
                        (yield dut.source.mask),
                        (yield dut.source.clk_div),
                    ))

        run_simulation(dut, drive())

        self.assertEqual(
            sent,
            [
                (33, 0b01, 8, 1, 0b01, 0),
                (57, 0b10, 16, 2, 0b00000011, 0),
            ],
        )
        self.assertEqual([entry[1] for entry in held], [33] * len(held))
        self.assertEqual({entry[2] for entry in held}, {0b01})
        self.assertEqual({(entry[3], entry[4]) for entry in held}, {(8, 1)})

    def test_same_chip_back_to_back_keeps_single_owner_stream(self):
        dut  = LiteSPIMaster(cs_width=2, tx_fifo_depth=4)
        sent = []
        cycles = []

        def drive():
            yield dut.source.ready.eq(1)
            for data, length, width, mask in [
                (0x11, 8, 1, 0x01),
                (0x22, 8, 1, 0x01),
                (0x33, 8, 1, 0x01),
            ]:
                yield dut._cs.storage.eq(0b01)
                yield dut._phyconfig.fields.len.eq(length)
                yield dut._phyconfig.fields.width.eq(width)
                yield dut._phyconfig.fields.mask.eq(mask)
                yield dut._rxtx.wr_data.eq(data)
                yield dut._rxtx.wr_stb.eq(1)
                yield
                yield dut._rxtx.wr_stb.eq(0)
                yield

        def monitor():
            for cycle in range(40):
                yield
                if (yield dut.source.valid) and (yield dut.source.ready):
                    sent.append(((yield dut.source.data), (yield dut.cs)))
                    cycles.append(cycle)

        run_simulation(dut, [drive(), monitor()])
        self.assertEqual(sent, [(17, 1), (34, 1), (51, 1)])
        self.assertEqual(len(cycles), 3)

    def test_tx_ready_reflects_configured_queue_depth(self):
        dut = LiteSPIMaster(cs_width=1, tx_fifo_depth=2)

        def drive():
            yield dut.source.ready.eq(0)
            yield dut._cs.storage.eq(1)
            yield dut._phyconfig.fields.len.eq(8)
            yield dut._phyconfig.fields.width.eq(1)
            yield dut._phyconfig.fields.mask.eq(1)

            for data in [1, 2]:
                yield dut._rxtx.wr_data.eq(data)
                yield dut._rxtx.wr_stb.eq(1)
                yield
                yield dut._rxtx.wr_stb.eq(0)
                yield

            self.assertEqual((yield dut._status.fields.tx_ready), 0)

            yield dut._rxtx.wr_data.eq(3)
            yield dut._rxtx.wr_stb.eq(1)
            yield
            yield dut._rxtx.wr_stb.eq(0)
            yield

            yield dut.source.ready.eq(1)
            for _ in range(8):
                yield

            self.assertEqual((yield dut._status.fields.tx_ready), 1)

        run_simulation(dut, drive())

    def test_slow_reader_preserves_inflight_cs_and_response_owner(self):
        dut             = LiteSPIMaster(cs_width=2, tx_fifo_depth=4, rx_fifo_depth=1)
        heads           = []
        busy_trace      = []
        cs_violations  = []
        responses       = []
        reply_data      = [0xAA000001, 0xBB000002]

        def write_entry(cs, data, length, width, mask):
            yield dut._cs.storage.eq(cs)
            yield dut._phyconfig.fields.len.eq(length)
            yield dut._phyconfig.fields.width.eq(width)
            yield dut._phyconfig.fields.mask.eq(mask)
            yield dut._rxtx.wr_data.eq(data)
            yield dut._rxtx.wr_stb.eq(1)
            yield
            yield dut._rxtx.wr_stb.eq(0)
            yield

        def reader():
            yield from write_entry(0b01, 0x21, 8, 1, 0b00000001)
            yield from write_entry(0b10, 0x39, 16, 2, 0b00000011)

            # Leave the first response unread while the PHY stub progresses.
            for _ in range(40):
                yield

            for expected in reply_data:
                for _ in range(100):
                    if (yield dut._status.fields.rx_ready):
                        break
                    yield
                yield dut._rxtx.rd_stb.eq(1)
                responses.append((yield dut._rxtx.rd_data))
                yield
                yield dut._rxtx.rd_stb.eq(0)
                yield

        def phy_stub():
            yield dut.source.ready.eq(0)
            for _ in range(10):
                yield

            for index, expected_cs in enumerate((0b01, 0b10)):
                while not (yield dut.source.valid):
                    yield

                heads.append((
                    (yield dut.source.data),
                    (yield dut.cs),
                    (yield dut.source.len),
                    (yield dut.source.width),
                ))

                yield dut.source.ready.eq(1)
                yield
                yield dut.source.ready.eq(0)

                # The next queue word is already visible on the stream, but the
                # CS output must remain owned by the transfer being received.
                for cycle in range(8):
                    yield
                    cs = (yield dut.cs)
                    busy_trace.append((index, cycle, cs, (yield dut.source.data)))
                    if cs != expected_cs:
                        cs_violations.append((index, cycle, cs))

                yield dut.sink.data.eq(reply_data[index])
                yield dut.sink.valid.eq(1)
                for _ in range(100):
                    yield
                    if (yield dut.sink.ready):
                        break
                yield dut.sink.valid.eq(0)
                yield

        run_simulation(dut, [reader(), phy_stub()])

        self.assertEqual(heads, [(33, 0b01, 8, 1), (57, 0b10, 16, 2)])
        self.assertEqual(cs_violations, [])
        self.assertEqual(responses, reply_data)

        first_window = [entry for entry in busy_trace if entry[0] == 0]
        self.assertTrue(first_window)
        self.assertTrue(all(entry[2] == 0b01 for entry in first_window))
        self.assertTrue(any(entry[3] == 57 for entry in first_window))
        self.assertTrue(all(entry[2] == 0b10 for entry in busy_trace if entry[0] == 1))
