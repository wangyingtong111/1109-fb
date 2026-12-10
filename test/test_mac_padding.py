#
# This file is part of LiteEth.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest
import random

from migen import *
from litex.gen.fhdl import verilog

from liteeth.common import *
from liteeth.mac.padding import LiteEthMACPaddingInserter, LiteEthMACPaddingChecker

from test.test_stream import StreamPacket, stream_inserter, stream_collector

# Test MAC Padding Inserter ------------------------------------------------------------------------

class TestMACPaddingInserter(unittest.TestCase):
    padding = eth_min_frame_length - eth_fcs_length # 60 bytes.

    def run_inserter(self, dw, lengths, seed=42):
        prng    = random.Random(seed)
        packets = [StreamPacket([prng.randrange(256) for _ in range(l)]) for l in lengths]
        dut     = LiteEthMACPaddingInserter(dw, self.padding)
        recvd   = []
        run_simulation(dut, [
            stream_inserter(dut.sink, src=packets, seed=seed),
            stream_collector(dut.source, dest=recvd, expect_npackets=len(packets), seed=seed),
        ])
        self.assertEqual(len(recvd), len(packets))
        for sent, got in zip(packets, recvd):
            msg      = f"dw={dw} lengths={lengths} length={len(sent.data)}"
            # Every added byte is zero, including unused lanes in the final payload word.
            self.assertEqual(got.data[:len(sent.data)], sent.data, msg)
            self.assertEqual(len(got.data), max(len(sent.data), self.padding), msg)
            self.assertEqual(got.data[len(sent.data):], [0]*max(0, self.padding - len(sent.data)), msg)

    def test_lengths(self):
        for dw in [8, 16, 32, 64, 128, 256, 512]:
            for length in [1, 7, 42, 55, 56, 57, 58, 59, 60, 61, 64, 65, 100]:
                with self.subTest(dw=dw, length=length):
                    self.run_inserter(dw, [length])

    def test_short_frame_after_near_minimum_frame(self):
        # A frame of 57..59 bytes ends in the last padding word with a smaller be: the next
        # short frame must still be padded (regression: counter not reset, next frame sent as a
        # runt).
        for dw in [16, 32, 64, 128, 256, 512]:
            for length in [57, 58, 59]:
                for following in [1, 42, 46, 59]:
                    with self.subTest(dw=dw, length=length, following=following):
                        self.run_inserter(dw, [length, following, following, length, 42])

    def test_random_sequences(self):
        prng = random.Random(7)
        for dw in [8, 32, 64]:
            lengths = [prng.choice([prng.randrange(1, 70), prng.randrange(55, 61)])
                for _ in range(40)]
            with self.subTest(dw=dw):
                self.run_inserter(dw, lengths, seed=dw)

    def test_payload_and_padding_lengths(self):
        # A genuine 60-byte frame can end in zero, and a padded 59-byte frame looks the same on
        # the last beat. The inserter reports both values from their own accepted byte counts.
        for dw in [8, 32]:
            for length in [60, 59, 58, 57, 1, 42, 61, 100]:
                with self.subTest(dw=dw, length=length):
                    packet = StreamPacket([0x5a]*length)
                    packet.data[-1] = 0
                    dut    = LiteEthMACPaddingInserter(dw, self.padding)
                    result = {}
                    def collect():
                        for _ in range(1000):
                            yield dut.source.ready.eq(1)
                            yield
                            if (yield dut.source.valid) and (yield dut.source.last):
                                result["length"]         = (yield dut.source.payload_length)
                                result["padding_length"] = (yield dut.source.padding_length)
                                result["frame_length"]   = (yield dut.source.frame_length)
                                return
                    run_simulation(dut, [
                        stream_inserter(dut.sink, src=[packet], seed=1),
                        collect(),
                    ])
                    expected_padding = max(0, self.padding - length)
                    self.assertEqual(result["length"], length)
                    self.assertEqual(result["padding_length"], expected_padding)
                    self.assertEqual(result["frame_length"], max(length, self.padding))

    def test_length_rows_are_independent(self):
        # A 30-byte payload needs 30 padding bytes: both rows happen to hold the same value.
        # Acknowledging one row must leave the other valid with its own value.
        dut = LiteEthMACPaddingInserter(8, self.padding)
        def bench():
            yield dut.source.ready.eq(1)
            for n in range(30):
                yield dut.sink.valid.eq(1)
                yield dut.sink.data.eq(n)
                yield dut.sink.be.eq(1)
                yield dut.sink.last.eq(n == 29)
                yield
                while not (yield dut.sink.ready):
                    yield
                yield dut.sink.valid.eq(0)
            for _ in range(100):
                yield
                if (yield dut.source.valid) and (yield dut.source.ready) and (yield dut.source.last):
                    break
            for _ in range(2):
                yield
            self.assertEqual((yield dut.payload_length_value), 30)
            self.assertEqual((yield dut.padding_length_value), 30)
            self.assertEqual((yield dut.payload_length_valid), 1)
            self.assertEqual((yield dut.padding_length_valid), 1)
            yield dut.payload_length_ready.eq(1)
            yield
            yield dut.payload_length_ready.eq(0)
            yield
            self.assertEqual((yield dut.payload_length_valid), 0)
            self.assertEqual((yield dut.padding_length_valid), 1)
            self.assertEqual((yield dut.padding_length_value), 30)
            yield dut.padding_length_ready.eq(1)
            yield
            yield dut.padding_length_ready.eq(0)
            yield
            self.assertEqual((yield dut.padding_length_valid), 0)
        run_simulation(dut, bench())

    def test_synthesis_is_latch_free(self):
        for dw in [8, 32]:
            with self.subTest(dw=dw):
                dut = LiteEthMACPaddingInserter(dw, self.padding)
                dut.clock_domains.cd_sys = ClockDomain("sys")
                verilog.convert(dut,
                    ios       = {dut.cd_sys.clk, dut.cd_sys.rst},
                    name      = "dut",
                    comb_cycle_policy = "error",
                )


class TestMACPaddingChecker(unittest.TestCase):
    def run_checker(self, dw, length):
        dut = LiteEthMACPaddingChecker(dw, 60)
        result = {}
        def bench():
            yield dut.source.ready.eq(1)
            lanes = dw//8
            for offset in range(0, length, lanes):
                nbytes = min(lanes, length - offset)
                yield dut.sink.valid.eq(1)
                yield dut.sink.data.eq(0)
                yield dut.sink.be.eq((1 << nbytes) - 1)
                yield dut.sink.last.eq(offset + lanes >= length)
                yield
                while not (yield dut.sink.ready):
                    yield
                if (yield dut.source.valid) and (yield dut.source.last):
                    result["error"]  = (yield dut.source.error)
                yield dut.sink.valid.eq(0)
            for _ in range(4):
                yield
            result["length"] = (yield dut.length_value)
        run_simulation(dut, bench())
        return result

    def test_short_and_long_frames(self):
        for dw in [8, 32, 128, 512]:
            for length in [1, 59, 60, 61, 2060]:
                with self.subTest(dw=dw, length=length):
                    result = self.run_checker(dw, length)
                    self.assertEqual(result["length"], length)
                    self.assertEqual(result["error"], (1 << (dw//8)) - 1 if length < 60 else 0)
