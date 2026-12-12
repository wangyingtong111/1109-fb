#
# This file is part of LitePCIe.
#
# Copyright (c) 2026 Florent Kermarrec <florent@enjoy-digital.fr>
# SPDX-License-Identifier: BSD-2-Clause

import unittest
from types import SimpleNamespace

import pytest

from litex.gen import *
from litex.soc.interconnect import stream
from migen import Signal

from litepcie.common import *
from litepcie.core import LitePCIeEndpoint
from litepcie.core.msi import LitePCIeMSI
from litepcie.frontend.dma import LitePCIeDMAWriter

from test.common import seed_to_data
from test.model.host import *
from test.test_dma import DMADriver, MSIHandler, DMA_WRITER_IRQ, root_id, endpoint_id

DESCRIPTOR_LENGTH = 512
BUFFER_BASE       = 0x1000

class DUT(LiteXModule):
    def __init__(self, data_width=64):
        self.data_width = data_width
        self.host     = Host(data_width, root_id, endpoint_id)
        self.endpoint = LitePCIeEndpoint(self.host.phy, address_width=32)
        dma_writer_port = self.endpoint.crossbar.get_master_port(write_only=True)
        self.dma_writer = LitePCIeDMAWriter(self.endpoint, dma_writer_port, address_width=32)
        self.msi = LitePCIeMSI(2)
        self.comb += self.msi.irqs[log2_int(DMA_WRITER_IRQ)].eq(self.dma_writer.irq)
        self.msi_handler = MSIHandler()
        self.comb += self.msi.source.connect(self.msi_handler.sink)

@pytest.mark.sim
class TestDMAWriterCompletionRecord(unittest.TestCase):
    def run_scenario(self, packet_lengths, data_width=64, timeout_cycles=5000, guard=True):
        dut = DUT(data_width)
        n = len(packet_lengths)
        dws_per_beat = data_width // 32
        packets = []
        seed = 0
        for length in packet_lengths:
            dws = [seed_to_data(seed + i) for i in range(length//4)]
            packets.append(dws)
            seed += len(dws)

        records = []
        state = {"done": False}

        @passive
        def record_monitor(dut):
            w = dut.dma_writer
            while True:
                h = w.completion_history
                if (yield h.sink.valid) and (yield h.sink.ready):
                    row = []
                    for name in ("kind", "index", "loop_count", "address", "length",
                                 "tail_position", "tail_be", "sequence"):
                        row.append((yield getattr(h.sink, name)))
                    records.append(tuple(row))
                yield

        def stream_generator():
            while not (yield dut.dma_writer.enable):
                yield
            for dws in packets:
                swapped = [int.from_bytes(dw.to_bytes(4, "little"), "big") for dw in dws]
                words = [
                    sum(swapped[i + j] << (32*j) for j in range(dws_per_beat))
                    for i in range(0, len(swapped), dws_per_beat)
                ]
                for i, word in enumerate(words):
                    yield dut.dma_writer.sink.valid.eq(1)
                    yield dut.dma_writer.sink.data.eq(word)
                    yield dut.dma_writer.sink.last.eq(i == len(words) - 1)
                    yield
                    while not (yield dut.dma_writer.sink.ready):
                        yield
            yield dut.dma_writer.sink.valid.eq(0)
            yield dut.dma_writer.sink.last.eq(0)

        def main_generator():
            dut.host.malloc(0, BUFFER_BASE + n*DESCRIPTOR_LENGTH)
            dut.host.chipset.enable()
            if guard:
                guard_words = []
                for slot in range(n):
                    guard_words.extend(
                        [0xDEADB000 | ((slot*128 + i) & 0xffff) for i in range(128)])
                dut.host.write_mem(BUFFER_BASE, guard_words)

            driver = DMADriver("dma_writer", dut)
            yield from driver.set_prog_mode()
            yield from driver.flush()
            for i in range(n):
                yield from driver.program_descriptor(
                    BUFFER_BASE + i*DESCRIPTOR_LENGTH, DESCRIPTOR_LENGTH)
            yield dut.msi.enable.storage.eq(DMA_WRITER_IRQ)
            yield from driver.enable()
            for _ in range(timeout_cycles):
                yield
            state["done"] = True

        generators = {
            "sys": [
                main_generator(),
                stream_generator(),
                record_monitor(dut),
                dut.msi_handler.generator(dut),
                dut.host.generator(),
                dut.host.chipset.generator(),
                dut.host.phy.phy_sink.generator(),
                dut.host.phy.phy_source.generator(),
            ]
        }
        run_simulation(dut, generators, {"sys": 10})
        return dut, packets, records

    def test_short_ranges_and_records_64b(self):
        lengths = [64, 32, 96]
        dut, packets, records = self.run_scenario(lengths, data_width=64)
        self.assertEqual(dut.msi_handler.dma_writer_irq_count, 3)
        self.assertEqual(len(records), 3, records)
        for i, (length, dws) in enumerate(zip(lengths, packets)):
            addr = BUFFER_BASE + i*DESCRIPTOR_LENGTH
            written = dut.host.read_mem(addr, length)
            self.assertEqual(written, dws, f"packet {i}")
            slot = dut.host.read_mem(addr, DESCRIPTOR_LENGTH)
            # Guard words after the actual prefix must remain untouched.
            prefix_dwords = length // 4
            for j, value in enumerate(slot[prefix_dwords:]):
                absolute_dword = prefix_dwords + j
                expected_guard = 0xDEADB000 | ((i*128 + absolute_dword) & 0xffff)
                self.assertEqual(value, expected_guard,
                                 f"guard overwritten in slot {i} at DW {absolute_dword}")
            kind, index, loop_count, address, actual, tail_pos, tail_be, seq = records[i]
            self.assertEqual((kind, index, address, actual, tail_pos, tail_be, seq),
                             (1, i, addr, length, length - 8, 0xff, i + 1), records[i])

    def test_short_ranges_and_records_128b(self):
        lengths = [64, 32, 96]
        dut, packets, records = self.run_scenario(lengths, data_width=128)
        self.assertEqual(dut.msi_handler.dma_writer_irq_count, 3)
        self.assertEqual(len(records), 3, records)
        for i, (length, dws) in enumerate(zip(lengths, packets)):
            addr = BUFFER_BASE + i*DESCRIPTOR_LENGTH
            written = dut.host.read_mem(addr, length)
            self.assertEqual(written, dws, f"packet {i}")
            kind, index, loop_count, address, actual, tail_pos, tail_be, seq = records[i]
            self.assertEqual((kind, index, address, actual, tail_pos, tail_be, seq),
                             (1, i, addr, length, length - 16, 0xffff, i + 1), records[i])

    def test_tail_position_accumulates_across_split_requests(self):
        for data_width, tail_position, tail_be in [(64, 184, 0xff), (128, 176, 0xffff)]:
            with self.subTest(data_width=data_width):
                dut, packets, records = self.run_scenario([192], data_width=data_width)
                self.assertEqual(records, [
                    (1, 0, 0, BUFFER_BASE, 192, tail_position, tail_be, 1)
                ])
                self.assertEqual(dut.host.read_mem(BUFFER_BASE, 192), packets[0])

    def test_full_range_uses_absolute_tail_position(self):
        for data_width, tail_position, tail_be in [(64, 504, 0xff), (128, 496, 0xffff)]:
            with self.subTest(data_width=data_width):
                dut, packets, records = self.run_scenario([512], data_width=data_width)
                self.assertEqual(dut.msi_handler.dma_writer_irq_count, 1)
                self.assertEqual(records, [
                    (0, 0, 0, BUFFER_BASE, 512, tail_position, tail_be, 1)
                ])
                self.assertEqual(dut.host.read_mem(BUFFER_BASE, 512), packets[0])

    def test_request_boundary_packets_isolated(self):
        lengths = [128, 128, 128, 128]
        dut, packets, records = self.run_scenario(lengths, data_width=64, guard=False)
        self.assertEqual(dut.msi_handler.dma_writer_irq_count, 4)
        self.assertEqual([r[4] for r in records], lengths, records)
        self.assertEqual([r[1] for r in records], [0, 1, 2, 3], records)
        for i, dws in enumerate(packets):
            written = dut.host.read_mem(BUFFER_BASE + i*DESCRIPTOR_LENGTH, 128)
            self.assertEqual(written, dws, f"packet {i}")


class TestDMAWriterRecordBackpressureCancel(unittest.TestCase):
    def make_writer(self, data_width=64):
        dut = LiteXModule()
        phy = SimpleNamespace(
            data_width=data_width,
            id=0x400,
            max_payload_size=Signal(8, reset=128),
        )
        endpoint = SimpleNamespace(phy=phy)
        port = SimpleNamespace(channel=0, source=stream.Endpoint(request_layout(data_width, 32)))
        dut.writer = LitePCIeDMAWriter(endpoint, port, address_width=32)
        return dut, dut.writer, port

    def program_and_send(self, w, words=8, descriptor_length=DESCRIPTOR_LENGTH, last=True):
        yield from w.table.loop_prog_n.write(0)
        yield from w.table.reset.write(1)
        yield from w.table.value.write(0x1000 | (descriptor_length << 32))
        yield from w.table.we.write(0)
        yield from w._enable.write(1)
        while not (yield w.enable):
            yield
        for i in range(words):
            yield w.sink.valid.eq(1)
            yield w.sink.data.eq(0x100 + i)
            yield w.sink.last.eq(last and (i == words - 1))
            yield
            while not (yield w.sink.ready):
                yield
        yield w.sink.valid.eq(0)
        yield w.sink.last.eq(0)

    def test_full_range_partial_final_word(self):
        dut, w, port = self.make_writer(64)
        records = []

        @passive
        def request_ready():
            while True:
                yield port.source.ready.eq(1)
                yield

        @passive
        def record_monitor():
            h = w.completion_history
            names = ("kind", "index", "address", "length",
                     "tail_position", "tail_be", "sequence")
            while True:
                if (yield h.sink.valid) and (yield h.sink.ready):
                    row = []
                    for name in names:
                        row.append((yield getattr(h.sink, name)))
                    records.append(tuple(row))
                yield

        def stimulus():
            # A 100-byte descriptor ends with a 4-byte fragment in the final 8-byte beat.
            yield from self.program_and_send(w, words=13, descriptor_length=100, last=False)
            for _ in range(80):
                yield

        run_simulation(dut, [stimulus(), request_ready(), record_monitor()], {"sys": 10})
        self.assertEqual(records, [(0, 0, 0x1000, 100, 96, 0x0f, 1)], records)

    def test_backpressure_holds_accepted_frontier_and_record(self):
        dut, w, port = self.make_writer(64)
        accepted = []
        frozen_beat_samples = []
        stall_cycles = {"left": 0}

        @passive
        def request_model():
            cycle = 0
            accepted_count = 0
            while True:
                ready = 1 if stall_cycles["left"] == 0 else 0
                yield port.source.ready.eq(ready)
                if (yield port.source.valid) and (yield port.source.ready):
                    accepted.append((cycle, (yield port.source.last), (yield port.source.len)))
                    accepted_count += 1
                    if accepted_count == 2:
                        stall_cycles["left"] = 25
                if stall_cycles["left"]:
                    stall_cycles["left"] -= 1
                    frozen_beat_samples.append((yield w.beat_count))
                cycle += 1
                yield

        records = []

        @passive
        def record_monitor():
            h = w.completion_history
            names = ("kind", "index", "address", "length",
                     "tail_position", "tail_be", "sequence")
            while True:
                if (yield h.sink.valid) and (yield h.sink.ready):
                    row = []
                    for name in names:
                        row.append((yield getattr(h.sink, name)))
                    records.append(tuple(row))
                yield

        def stimulus():
            yield from self.program_and_send(w)
            for _ in range(500):
                yield

        run_simulation(dut, [stimulus(), request_model(), record_monitor()], {"sys": 10})
        self.assertEqual(len(accepted), 8, accepted)
        self.assertEqual([row[1] for row in accepted], [0]*7 + [1])
        self.assertEqual({row[2] for row in accepted}, {16})
        # While downstream is stalled, the beat counter stops advancing; the final ten sampled
        # stall cycles must all report the same accepted beat index.
        self.assertGreaterEqual(len(frozen_beat_samples), 10)
        self.assertEqual(frozen_beat_samples[-10:], [frozen_beat_samples[-1]]*10)
        self.assertGreaterEqual(frozen_beat_samples[-1], 2)
        self.assertEqual(records, [(1, 0, 0x1000, 64, 56, 0xff, 1)], records)

    def test_cancel_records_accepted_range_without_old_completion(self):
        dut, w, port = self.make_writer(64)
        records = []
        accepted_count = {"n": 0}
        state = {"stalled_beats": 0}

        @passive
        def request_model():
            while True:
                # Accept three beats, then stall indefinitely until cancellation.
                ready = 1 if accepted_count["n"] < 3 else 0
                yield port.source.ready.eq(ready)
                if (yield port.source.valid) and (yield port.source.ready):
                    accepted_count["n"] += 1
                yield

        @passive
        def record_monitor():
            h = w.completion_history
            names = ("kind", "index", "address", "length",
                     "tail_position", "tail_be", "sequence")
            while True:
                if (yield h.sink.valid) and (yield h.sink.ready):
                    row = []
                    for name in names:
                        row.append((yield getattr(h.sink, name)))
                    records.append(tuple(row))
                yield

        def stimulus():
            yield from self.program_and_send(w)
            for _ in range(30):
                yield
            stalled_beats = (yield w.beat_count)
            state["stalled_beats"] = stalled_beats
            self.assertGreaterEqual(stalled_beats, 3)
            yield w.cancel.eq(1)
            yield
            yield w.cancel.eq(0)
            for _ in range(20):
                yield

        run_simulation(dut, [stimulus(), request_model(), record_monitor()], {"sys": 10})
        stalled_beats = state["stalled_beats"]
        self.assertGreaterEqual(accepted_count["n"], 3)
        self.assertEqual(len(records), 1, records)
        kind, index, address, length, tail_pos, tail_be, sequence = records[0]
        self.assertEqual((kind, index, address, length, tail_be, sequence),
                         (2, 0, 0x1000, stalled_beats*8, 0xff, 1), records[0])

    def test_latest_record_visible_within_two_cycles(self):
        dut, w, port = self.make_writer(64)
        trace = []

        @passive
        def request_ready():
            while True:
                yield port.source.ready.eq(1)
                yield

        @passive
        def latency_monitor():
            cycle = 0
            while True:
                push = (yield w.completion_history.sink.valid)
                sequence = (yield w.latest_completion.sequence)
                kind = (yield w.latest_completion.kind)
                length = (yield w.latest_completion.length)
                trace.append((cycle, push, sequence, kind, length))
                cycle += 1
                yield

        def stimulus():
            yield from self.program_and_send(w)
            for _ in range(120):
                yield

        run_simulation(dut, [stimulus(), request_ready(), latency_monitor()], {"sys": 10})
        push_cycles = [cycle for cycle, push, _, _, _ in trace if push]
        latest_cycles = [cycle for cycle, _, sequence, _, _ in trace if sequence == 1]
        self.assertTrue(push_cycles, trace[-10:])
        self.assertTrue(latest_cycles, trace[-10:])
        self.assertLessEqual(latest_cycles[0] - push_cycles[0], 2)
        self.assertEqual((trace[-1][3], trace[-1][4]), (1, 64))
