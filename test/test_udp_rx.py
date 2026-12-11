#
# This file is part of LiteEth.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest
import random

from migen import *

from liteeth.common import *
from liteeth.core.udp import LiteEthUDPRX

from test.test_stream import StreamPacket, stream_inserter, stream_collector

# Test UDP RX --------------------------------------------------------------------------------------

class TestUDPRX(unittest.TestCase):
    def run_rx(self, dw, lengths, pads, seed=42):
        """Feed IPv4 payloads (UDP header + data + Ethernet padding) and check the UDP payloads."""
        prng    = random.Random(seed)
        packets = []
        payloads = []
        for length, pad in zip(lengths, pads):
            data   = [prng.randrange(256) for _ in range(length)]
            header = list((0x1234).to_bytes(2, "big") + (0x5678).to_bytes(2, "big") +
                          (udp_header.length + length).to_bytes(2, "big") + bytes(2))
            # IP length excludes the Ethernet padding (the IP layer forwards the padded payload).
            packets.append(StreamPacket(header + data + [0xaa]*pad, {
                "length"     : udp_header.length + length,
                "protocol"   : udp_protocol,
                "ip_address" : 0x12345678,
            }))
            payloads.append(data)
        dut   = LiteEthUDPRX(ip_address=0x12345678, dw=dw)
        recvd = []
        run_simulation(dut, [
            stream_inserter(dut.sink, src=packets, seed=seed),
            stream_collector(dut.source, dest=recvd, expect_npackets=len(packets), seed=seed),
        ])
        self.assertEqual(len(recvd), len(packets))
        for n, (sent, got) in enumerate(zip(payloads, recvd)):
            msg = f"dw={dw} length={lengths[n]} pad={pads[n]}"
            self.assertEqual(got.data, sent, msg)
            self.assertEqual(got.params["length"], lengths[n], msg)

    def test_padded_minimum_frames(self):
        # Minimum Ethernet frame: 60 bytes = 14 (MAC) + 20 (IPv4) + 26 bytes of IPv4 payload, so
        # UDP payloads < 18 bytes are received with padding. When the padding shares the last data
        # word, the IP length (not the padded frame's be) must end the packet (regression:
        # a 17-byte payload was received as 18 bytes on 16/32/64-bit data paths).
        for dw in [8, 16, 32, 64, 128, 256, 512]:
            lengths = list(range(1, 25))
            pads    = [max(0, 26 - (udp_header.length + l)) for l in lengths]
            with self.subTest(dw=dw):
                self.run_rx(dw, lengths, pads)

    def test_extra_padding(self):
        # Trailing bytes beyond the IP length (padding added by other stacks) are dropped.
        prng = random.Random(3)
        for dw in [32, 64, 128, 256, 512]:
            lengths = [prng.randrange(1, 64) for _ in range(24)]
            pads    = [prng.randrange(0, 20) for _ in range(24)]
            with self.subTest(dw=dw):
                self.run_rx(dw, lengths, pads, seed=dw)

    def run_status(self, dw, cases, seed=42, ready_rand=50, valid_rand=50, latency=200):
        """Feed (declared, payload, padding) cases and collect the per-packet receive results.

        ``payload`` is the application bytes really sent and ``padding`` the extra physical bytes
        that follow it (Ethernet padding). Returns the received packets and the result tuples
        (declared, actual, complete, truncated, result_valid, result_count) sampled at each
        ``result_done``.
        """
        packets  = []
        expected = []
        nbytes   = 0
        for declared, payload, padding in cases:
            header = list((0x1234).to_bytes(2, "big") + (0x5678).to_bytes(2, "big") +
                          (udp_header.length + declared).to_bytes(2, "big") + bytes(2))
            packets.append(StreamPacket(header + list(payload) + list(padding), {
                "length"     : udp_header.length + declared,
                "protocol"   : udp_protocol,
                "ip_address" : 0x12345678,
            }))
            expected.append((declared, len(payload)))
            nbytes  += udp_header.length + len(payload) + len(padding)
        dut    = LiteEthUDPRX(ip_address=0x12345678, dw=dw)
        recvd  = []
        results = []
        # One clock per word plus generous slack for the source/consumer stalls.
        cycles  = latency + 8*nbytes//(dw//8)

        def monitor():
            # result_done pulses for one cycle and is registered with the committed result, so
            # sampling on it always reads the status of the packet that just completed.
            for _ in range(cycles):
                yield
                if (yield dut.result_done):
                    results.append((
                        (yield dut.declared_length),
                        (yield dut.actual_length),
                        int((yield dut.complete)),
                        int((yield dut.truncated)),
                        int((yield dut.result_valid)),
                        (yield dut.result_count),
                    ))
                if len(results) == len(cases):
                    break

        run_simulation(dut, [
            stream_inserter(dut.sink, src=packets, seed=seed,
                valid_rand=valid_rand),
            stream_collector(dut.source, dest=recvd, expect_npackets=len(packets),
                seed=seed, ready_rand=ready_rand),
            monitor(),
        ])
        return recvd, results, expected

    def test_result_distinguishes_padding_from_truncation(self):
        # Both packets declare nine application bytes. The first is one byte short of a padded
        # frame: three physical padding bytes share the tail value with the payload. The second
        # is physically truncated after six bytes. The raw tail is identical (0xA5) in both, so
        # only the receipt result can tell a valid padded nine-byte message from a real six-byte
        # one. `source.length` still reports the declared nine for compatibility.
        for dw in [8, 16, 32, 64, 128, 256, 512]:
            with self.subTest(dw=dw):
                cases = [
                    (9, [0xA5]*9, [0xA5]*3),
                    (9, [0xA5]*6, []),
                ]
                recvd, results, expected = self.run_status(dw, cases, seed=dw)
                self.assertEqual([bytes(packet.data) for packet in recvd],
                    [bytes(payload) for _, payload, _ in cases])
                self.assertEqual([packet.params["length"] for packet in recvd], [9, 9])
                self.assertEqual(results, [
                    (9, 9, 1, 0, 1, 1), # Padded nine-byte message: complete at nine.
                    (9, 6, 0, 1, 1, 2), # Six real bytes: declared nine, truncated.
                ])

    def test_result_ignores_zero_payload_and_padding(self):
        # All-zero application bytes must not be confused with padding, and non-zero padding must
        # not extend the application range either. A longer legal packet keeps its declared range
        # and a longer truncated packet reports only the bytes it really brought.
        payload = [(i*13 + 5) & 0xff for i in range(137)]
        for dw in [8, 16, 32, 64, 128]:
            with self.subTest(dw=dw):
                cases = [
                    (9, [0]*9, [0x00, 0xA5, 0xFF, 0x00]), # Zero payload, mixed padding.
                    (137, payload, [0x00, 0x5A, 0xA5]),   # Long legal packet, non-zero padding.
                    (100, payload[:61], []),              # Longer declaration, truncated at 61.
                ]
                recvd, results, expected = self.run_status(dw, cases, seed=dw, ready_rand=60)
                self.assertEqual([bytes(packet.data) for packet in recvd],
                    [bytes(p) for _, p, _ in cases])
                self.assertEqual(results, [
                    (9, 9, 1, 0, 1, 1),
                    (137, 137, 1, 0, 1, 2),
                    (100, 61, 0, 1, 1, 3),
                ])

    def test_result_under_backpressure(self):
        # Stalls on both sides keep the pending output beat and its result consistent: the result
        # only commits on the final output transfer, and a following packet never inherits the
        # previous (successful) result during the stall.
        for dw in [8, 32, 64, 128, 512]:
            with self.subTest(dw=dw):
                cases = [
                    (9, [0xA5]*9, [0xA5]*3),
                    (9, [0xA5]*6, []),
                    (9, [0xA5]*9, [0xA5]*3),
                ]
                recvd, results, expected = self.run_status(dw, cases,
                    seed=dw, ready_rand=80, valid_rand=80)
                self.assertEqual([len(packet.data) for packet in recvd], [9, 6, 9])
                self.assertEqual(results, [
                    (9, 9, 1, 0, 1, 1),
                    (9, 6, 0, 1, 1, 2),
                    (9, 9, 1, 0, 1, 3),
                ])

    def test_normal_packets_keep_order_and_bandwidth(self):
        # Consecutive valid packets keep their content and order, with the declared length as the
        # per-packet `length`; the result counter advances once per packet. Throughput is checked
        # separately by test_accounting_adds_no_bubble.
        for dw in [8, 16, 32, 64, 128, 256, 512]:
            with self.subTest(dw=dw):
                prng  = random.Random(dw)
                cases = [(length, [prng.randrange(256) for _ in range(length)], [])
                         for length in [1, 2, 3, 8, 9, 17, 33]]
                recvd, results, expected = self.run_status(dw, cases, seed=dw, ready_rand=0)
                self.assertEqual([bytes(packet.data) for packet in recvd],
                    [bytes(payload) for _, payload, _ in cases])
                self.assertEqual([r[:4] for r in results],
                    [(declared, declared, 1, 0) for declared, _ in expected])
                self.assertEqual([r[5] for r in results], list(range(1, len(cases) + 1)))

    def test_accounting_adds_no_bubble(self):
        # With the source always ready and the input never starved, consecutive payload beats of a
        # packet are delivered on consecutive cycles: the added result accounting must not insert
        # a wait state on the data path. Only the pre-existing packet-start reload between packets
        # may leave a gap, so a gap is allowed after a `last` beat only. Exercise last-byte
        # positions covering every residue modulo the word size, on several widths.
        for dw in [8, 16, 32, 64, 128, 256, 512]:
            with self.subTest(dw=dw):
                b     = dw//8
                dut   = LiteEthUDPRX(ip_address=0x12345678, dw=dw)
                lengths = sorted({1, b, b + 1, 2*b, 2*b + 1, 5*b + 3})
                words = []
                for n, length in enumerate(lengths):
                    payload = [(0x40 + n + i) & 0xff for i in range(length)]
                    header  = list((0x1234).to_bytes(2, "big") + (0x5678).to_bytes(2, "big") +
                                   (udp_header.length + length).to_bytes(2, "big") + bytes(2))
                    data    = header + payload
                    for start in range(0, len(data), b):
                        chunk = data[start:start + b]
                        word  = sum(x << (8*i) for i, x in enumerate(chunk))
                        words.append(dict(data=word, be=(1 << len(chunk)) - 1,
                            last=int(start + b >= len(data)),
                            length=udp_header.length + length, protocol=udp_protocol,
                            ip_address=0x12345678))
                handshakes = []
                def bench():
                    yield dut.source.ready.eq(1)
                    sent, pending = 0, False
                    for cycle in range(60*len(words)):
                        if not pending and sent < len(words):
                            pending = True
                        yield dut.sink.valid.eq(pending)
                        if pending:
                            for name, value in words[sent].items():
                                yield getattr(dut.sink, name).eq(value)
                        yield
                        if (yield dut.source.valid) and (yield dut.source.ready):
                            handshakes.append((cycle, int((yield dut.source.last))))
                        if pending and (yield dut.sink.ready):
                            sent += 1
                            pending = False
                    self.assertEqual(sent, len(words))
                run_simulation(dut, bench())
                self.assertEqual(sum(last for _, last in handshakes), len(lengths))
                # Inside a packet, consecutive payload beats must be one cycle apart. A gap is only
                # allowed right after a `last` (the pre-existing packet-start reload).
                for (c0, last0), (c1, _) in zip(handshakes, handshakes[1:]):
                    if not last0:
                        self.assertEqual(c1 - c0, 1, f"dw={dw}: bubble inside a packet")
