#
# This file is part of LiteSATA.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest

from migen import *

from litex.soc.interconnect import stream

from litesata.common import *
from litesata.core.command import LiteSATACommandRX, PIOSetupRangeTracker


# PIOSetupRangeTracker unit tests ------------------------------------------------------------------

class TestPIOSetupRangeTracker(unittest.TestCase):
    def run_tracker(self, sequence):
        """Drive (activate, accept, start, length) tuples and sample the state settled after each edge."""
        dut = PIOSetupRangeTracker()
        samples = []

        def sample():
            samples.append(dict(
                active   = (yield dut.active),
                start    = (yield dut.range_start),
                length   = (yield dut.range_length),
                consumed = (yield dut.range_consumed),
                zero     = (yield dut.is_zero_length),
                in_range = (yield dut.in_range),
                at_end   = (yield dut.at_end),
            ))

        def generator():
            for activate, accept, start, length in sequence:
                # Drive the inputs for one clock edge, then idle the control signals while we
                # read back the state settled by that edge (a read lags the edge by one yield).
                yield dut.activate.eq(activate)
                yield dut.accept.eq(accept)
                yield dut.start.eq(start)
                yield dut.length.eq(length)
                yield
                yield dut.activate.eq(0)
                yield dut.accept.eq(0)
                yield
                yield from sample()

        run_simulation(dut, generator())
        return samples

    def test_full_512_byte_range(self):
        seq = [(1, 0, 0, 512)] + [(0, 1, 0, 0)] * 128
        s = self.run_tracker(seq)
        # After activation the range is effective and all 128 dwords are in range.
        self.assertEqual(s[0]["active"], 1)
        self.assertEqual(s[0]["start"], 0)
        self.assertEqual(s[0]["length"], 512)
        self.assertEqual(s[0]["zero"], 0)
        self.assertEqual(s[0]["in_range"], 1)
        # Each accept consumes four bytes.
        self.assertEqual([s[i]["consumed"] for i in range(1, 5)], [4, 8, 12, 16])
        # The first 128 dwords all lie in range; consumption reaches 512 after the last one.
        self.assertTrue(all(s[i]["in_range"] for i in range(1, 128)))
        self.assertEqual(s[128]["consumed"], 512)
        self.assertEqual(s[128]["at_end"], 1)
        self.assertEqual(s[128]["in_range"], 0)

    def test_zero_length_range_never_in_range(self):
        seq = [(1, 0, 0, 0)] + [(0, 1, 0, 0)] * 4
        s = self.run_tracker(seq)
        self.assertEqual(s[0]["active"], 1)
        self.assertEqual(s[0]["length"], 0)
        self.assertEqual(s[0]["zero"], 1)
        # A zero-length setup is acknowledged as an effective empty range: no dword is in range.
        self.assertTrue(all(r["in_range"] == 0 for r in s))
        self.assertTrue(all(r["consumed"] == 0 for r in s))
        self.assertTrue(all(r["at_end"] for r in s))

    def test_partial_last_dword_seven_bytes(self):
        # 7 bytes span two physical dwords: dword 0 (4 bytes) fully, dword 1 (3 bytes) partially.
        seq = [(1, 0, 0, 7)] + [(0, 1, 0, 0)] * 3
        s = self.run_tracker(seq)
        self.assertEqual(s[0]["in_range"], 1)
        self.assertEqual(s[1]["consumed"], 4)   # first dword fully in range
        self.assertEqual(s[1]["in_range"], 1)   # next dword's first byte is still in range
        self.assertEqual(s[2]["consumed"], 7)   # partial dword: clamp to the range length
        self.assertEqual(s[2]["in_range"], 0)   # the following dword is out of range
        self.assertEqual(s[3]["consumed"], 7)   # out-of-range accepts do not change consumption
        self.assertEqual(s[3]["at_end"], 1)

    def test_nonzero_start_and_adjacent_setup(self):
        # First setup covers [0, 512); the adjacent legal setup starts at a non-zero offset (512).
        seq = [(1, 0, 0, 512)] + [(0, 1, 0, 0)] * 128
        seq += [(1, 0, 512, 7)] + [(0, 1, 0, 0)] * 2
        s = self.run_tracker(seq)
        self.assertEqual(s[128]["start"], 0)
        self.assertEqual(s[128]["length"], 512)
        # The new setup takes over at its own effective position and restarts consumption.
        self.assertEqual(s[129]["active"], 1)
        self.assertEqual(s[129]["start"], 512)
        self.assertEqual(s[129]["length"], 7)
        self.assertEqual(s[129]["consumed"], 0)
        self.assertEqual(s[130]["consumed"], 4)
        self.assertEqual(s[131]["consumed"], 7)
        self.assertEqual(s[131]["in_range"], 0)


# LiteSATACommandRX PIO range integration ----------------------------------------------------------

class TestCommandPIORange(unittest.TestCase):
    def build_dut(self):
        transport = Module()
        transport.source = stream.Endpoint(transport_rx_description(32))
        dut = LiteSATACommandRX(transport)
        return dut, transport

    def pio_setup(self, transport, transfer_count, status=0x58, e_status=0x50):
        # A transport control FIS is a single beat.  On the first valid&ready handshake drop valid at
        # once so the wait state cannot re-handshake the same FIS, but hold the transfer_count payload
        # across the following edge on which the rising-edge capture latches the range.
        yield transport.source.type.eq(fis_types["PIO_SETUP_D2H"])
        yield transport.source.status.eq(status)
        yield transport.source.e_status.eq(e_status)
        yield transport.source.transfer_count.eq(transfer_count)
        yield transport.source.last.eq(1)
        yield transport.source.valid.eq(1)
        yield
        while not (yield transport.source.ready):
            yield
        yield transport.source.valid.eq(0)
        yield  # payload stays valid through the capture edge
        yield transport.source.transfer_count.eq(0)
        yield transport.source.last.eq(0)
        yield

    def data_fis(self, transport, n):
        yield transport.source.type.eq(fis_types["DATA"])
        yield transport.source.valid.eq(1)
        for i in range(n):
            yield transport.source.data.eq(0xa000 + i)
            yield transport.source.last.eq(i == n - 1)
            yield
            while not (yield transport.source.ready):
                yield
        yield transport.source.valid.eq(0)
        yield transport.source.last.eq(0)
        yield

    def reg_d2h(self, transport, status=0x50):
        yield transport.source.type.eq(fis_types["REG_D2H"])
        yield transport.source.status.eq(status)
        yield transport.source.last.eq(1)
        yield transport.source.valid.eq(1)
        yield
        while not (yield transport.source.ready):
            yield
        yield
        yield transport.source.valid.eq(0)
        yield transport.source.last.eq(0)
        yield

    def start_identify(self, dut):
        yield dut.from_tx.identify.eq(1)
        yield
        yield dut.from_tx.identify.eq(0)
        yield

    def test_full_range_presents_512_bytes(self):
        dut, transport = self.build_dut()
        presented = []

        def generator():
            yield from self.start_identify(dut)
            yield from self.pio_setup(transport, 512)
            # The setup's range is queryable before any data is consumed.
            self.assertEqual((yield dut.pio_range_active), 1)
            self.assertEqual((yield dut.pio_range_start), 0)
            self.assertEqual((yield dut.pio_range_length), 512)
            self.assertEqual((yield dut.pio_range_consumed), 0)
            self.assertEqual((yield dut.pio_range_zero_length), 0)
            yield from self.data_fis(transport, 128)
            for _ in range(4):
                yield

        @passive
        def checker():
            yield dut.source.ready.eq(1)
            while True:
                if (yield dut.source.valid):
                    presented.append((
                        (yield dut.source.identify),
                        (yield dut.source.last),
                        (yield dut.source.data),
                    ))
                yield

        run_simulation(dut, [generator(), checker()])
        self.assertEqual(len(presented), 128)
        self.assertEqual([p[2] for p in presented], [0xa000 + i for i in range(128)])

    def test_zero_length_setup_presents_no_data(self):
        dut, transport = self.build_dut()
        presented = []

        def generator():
            yield from self.start_identify(dut)
            yield from self.pio_setup(transport, 0)
            self.assertEqual((yield dut.pio_range_active), 1)
            self.assertEqual((yield dut.pio_range_zero_length), 1)
            # A foreign Data FIS following the zero-length setup must be drained, not received.
            yield from self.data_fis(transport, 4)
            # A legal following control reply is not consumed by the drain.  It is adjacent and
            # starts right after the empty setup, still at offset 0.
            yield from self.pio_setup(transport, 512)
            self.assertEqual((yield dut.pio_range_start), 0)
            yield from self.data_fis(transport, 128)
            for _ in range(4):
                yield

        @passive
        def checker():
            yield dut.source.ready.eq(1)
            while True:
                if (yield dut.source.valid):
                    presented.append((yield dut.source.data))
                yield

        run_simulation(dut, [generator(), checker()])
        # Only the second, 512-byte setup's data is presented; the first setup is empty.
        self.assertEqual(len(presented), 128)
        self.assertEqual(presented, [0xa000 + i for i in range(128)])

    def test_zero_length_setup_then_reg_d2h_is_preserved(self):
        # A zero-length setup is acknowledged as a control transfer; a following Register D2H must
        # not be swallowed by the (empty) data handling and still produces the terminal response.
        dut, transport = self.build_dut()
        presented = []

        def generator():
            yield from self.start_identify(dut)
            yield from self.pio_setup(transport, 0)
            self.assertEqual((yield dut.pio_range_zero_length), 1)
            yield from self.reg_d2h(transport, status=0x50)
            for _ in range(4):
                yield

        @passive
        def checker():
            yield dut.source.ready.eq(1)
            while True:
                if (yield dut.source.valid):
                    presented.append((
                        (yield dut.source.identify),
                        (yield dut.source.last),
                        (yield dut.source.end),
                        (yield dut.source.failed),
                    ))
                yield

        run_simulation(dut, [generator(), checker()])
        # No data beat: the empty setup delivered nothing, so the identify is incomplete and the
        # terminal response reports failure.  The Register D2H itself was preserved (one response).
        self.assertEqual(presented, [(1, 1, 1, 1)])

    def test_short_range_drains_trailing_dwords(self):
        # 7 bytes span two physical dwords (dword 0 full, dword 1 partial); the device pads the
        # Data FIS out to dwords, so the dwords past the range must be drained, not presented.
        dut, transport = self.build_dut()
        presented = []

        def generator():
            yield from self.start_identify(dut)
            yield from self.pio_setup(transport, 7)
            yield from self.data_fis(transport, 4)  # device pads the Data FIS to dwords
            # The exact consumed byte count is 7 even though two dwords carried the range.
            self.assertEqual((yield dut.pio_range_consumed), 7)
            for _ in range(4):
                yield

        @passive
        def checker():
            yield dut.source.ready.eq(1)
            while True:
                if (yield dut.source.valid):
                    presented.append((yield dut.source.data))
                yield

        run_simulation(dut, [generator(), checker()])
        # Dwords 0 and 1 overlap the 7-byte range; dwords 2..3 are drained as out-of-range padding.
        self.assertEqual(presented, [0xa000, 0xa001])

    def test_adjacent_setups_track_their_own_positions(self):
        dut, transport = self.build_dut()
        presented = []

        def generator():
            yield from self.start_identify(dut)
            # First legal setup: a short [0, 4) range so the command stays open (read_done false),
            # followed by an adjacent legal setup that must start at the non-zero offset 4.
            yield from self.pio_setup(transport, 4)
            yield from self.data_fis(transport, 2)   # 1 in-range dword, 1 drained
            # The adjacent setup begins right after the previous range and is independently tracked.
            yield from self.pio_setup(transport, 7)
            yield  # let the registered range start/length settle before querying them
            self.assertEqual((yield dut.pio_range_start), 4)
            self.assertEqual((yield dut.pio_range_length), 7)
            # Padded FIS: two dwords overlap the 7 bytes, two are out-of-range padding.
            yield from self.data_fis(transport, 4)
            self.assertEqual((yield dut.pio_range_consumed), 7)
            for _ in range(4):
                yield

        @passive
        def checker():
            yield dut.source.ready.eq(1)
            while True:
                if (yield dut.source.valid):
                    presented.append((yield dut.source.data))
                yield

        run_simulation(dut, [generator(), checker()])
        # One in-range dword of the [0, 4) setup, then the two overlapping dwords of the [4, 11).
        self.assertEqual(presented, [0xa000, 0xa000, 0xa001])

    def test_out_of_range_data_keeps_next_legal_reply(self):
        dut, transport = self.build_dut()
        presented = []

        def generator():
            yield from self.start_identify(dut)
            yield from self.pio_setup(transport, 4)  # a single dword is in range
            yield from self.data_fis(transport, 3)  # two extra foreign dwords are drained
            # The next legal control reply is still available and properly consumed.
            yield from self.reg_d2h(transport)
            for _ in range(4):
                yield

        @passive
        def checker():
            yield dut.source.ready.eq(1)
            while True:
                if (yield dut.source.valid):
                    presented.append((
                        (yield dut.source.identify),
                        (yield dut.source.last),
                        (yield dut.source.end),
                    ))
                yield

        run_simulation(dut, [generator(), checker()])
        # One in-range data dword, then the terminal response; the drained dwords produce nothing.
        data_beats = [p for p in presented if not p[2]]
        responses  = [p for p in presented if p[2]]
        self.assertEqual(len(data_beats), 1)
        self.assertEqual(len(responses), 1)
        self.assertEqual(responses[0], (1, 1, 1))

    def test_dma_read_without_pio_setup_unchanged(self):
        # Legacy path: no PIO Setup means no range gating; every DATA dword is presented.
        dut, transport = self.build_dut()
        presented = []

        def generator():
            yield dut.from_tx.read.eq(1)
            yield dut.from_tx.count.eq(1)
            yield
            yield dut.from_tx.read.eq(0)
            yield
            yield from self.data_fis(transport, 128)
            yield from self.reg_d2h(transport)
            for _ in range(4):
                yield

        @passive
        def checker():
            yield dut.source.ready.eq(1)
            while True:
                if (yield dut.source.valid):
                    presented.append((
                        (yield dut.source.read),
                        (yield dut.source.last),
                        (yield dut.source.end),
                    ))
                yield

        run_simulation(dut, [generator(), checker()])
        self.assertEqual(len(presented), 129)
        self.assertEqual([p[0] for p in presented], [1] * 129)
        self.assertEqual(presented[-1], (1, 1, 1))


if __name__ == "__main__":
    unittest.main()
