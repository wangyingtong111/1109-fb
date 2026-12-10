#
# SPDX-License-Identifier: BSD-3-Clause

"""Tagged transactional queue with candidate, probe and provenance state."""

import unittest

from amaranth import Array, Elaboratable, Module, Mux, Signal
from amaranth.hdl.xfrm import DomainRenamer
from amaranth.sim import Settle

from ..test import GatewareTestCase, sync_test_case


class CandidateProvenanceQueue(Elaboratable):
    """Transactional FIFO that preserves identity and timing of equal values.

    Writes first enter a candidate range.  Only ``write_commit`` moves that
    range into the consumable queue; ``write_discard`` returns the write
    pointer to the last committed boundary and frees every candidate.

    Reads are speculative until ``read_commit``.  Each read step captures the
    immutable entry id, acceptance tick, group and consumer.  A committed read
    segment is available through the sideband report ports; discarding a read
    segment rewinds the probe pointer without counting a completion.

    All in-flight storage is fixed by ``depth``.  Runtime length only changes
    counter values, never the number of slots or probe/report entries.
    """

    def __init__(self, *, width=8, depth=8, id_width=32, time_width=32,
                 group_width=8, count_width=32, consumer_width=2,
                 name=None, domain="sync"):
        if depth < 2:
            raise ValueError("depth must be at least 2")
        if width < 1 or id_width < 1 or time_width < 1 or group_width < 1:
            raise ValueError("all data and metadata widths must be positive")

        self.width = width
        self.depth = depth
        self.id_width = id_width
        self.time_width = time_width
        self.group_width = group_width
        self.count_width = count_width
        self.consumer_width = consumer_width
        self.name = name
        self.domain = domain

        self.write_data = Signal(width)
        self.write_en = Signal()
        self.write_commit = Signal()
        self.write_discard = Signal()
        self.enable = Signal(init=1)
        self.consumer_id = Signal(consumer_width)

        self.read_data = Signal(width)
        self.read_en = Signal()
        self.read_commit = Signal()
        self.read_discard = Signal()
        self.read_entry_id = Signal(id_width)
        self.read_accepted_tick = Signal(time_width)
        self.read_group_id = Signal(group_width)
        self.read_consumer_id = Signal(consumer_width)

        self.write_ready = Signal()
        self.read_valid = Signal()
        self.empty = Signal()
        self.full = Signal()
        self.candidate_present = Signal()
        self.committed_present = Signal()
        self.candidate_count = Signal(range(0, depth + 1))
        self.committed_count = Signal(range(0, depth + 1))
        self.probe_count = Signal(range(0, depth + 1))
        self.occupied_count = Signal(range(0, depth + 1))
        self.space_available = Signal(range(0, depth + 1))
        self.current_group_id = Signal(group_width)
        self.cycle_tick = Signal(time_width)

        self.accepted_total = Signal(count_width)
        self.confirmed_total = Signal(count_width)
        self.revoked_total = Signal(count_width)
        self.observed_total = Signal(count_width)
        self.completed_total = Signal(count_width)
        self.read_discarded_total = Signal(count_width)
        self.last_commit_count = Signal(range(0, depth + 1))
        self.last_commit_tick = Signal(time_width)

        self.report_index = Signal(range(0, depth))
        self.report_valid = Signal()
        self.report_entry_valid = Signal()
        self.report_count = Signal(range(0, depth + 1))
        self.report_commit_tick = Signal(time_width)
        self.report_data = Signal(width)
        self.report_entry_id = Signal(id_width)
        self.report_accepted_tick = Signal(time_width)
        self.report_observed_tick = Signal(time_width)
        self.report_group_id = Signal(group_width)
        self.report_consumer_id = Signal(consumer_width)

    def elaborate(self, platform):
        m = Module()
        depth = self.depth

        slot_data = Array(Signal(self.width) for _ in range(depth))
        slot_entry_id = Array(Signal(self.id_width) for _ in range(depth))
        slot_accepted_tick = Array(Signal(self.time_width) for _ in range(depth))
        slot_group_id = Array(Signal(self.group_width) for _ in range(depth))

        probe_data = Array(Signal(self.width) for _ in range(depth))
        probe_entry_id = Array(Signal(self.id_width) for _ in range(depth))
        probe_accepted_tick = Array(Signal(self.time_width) for _ in range(depth))
        probe_observed_tick = Array(Signal(self.time_width) for _ in range(depth))
        probe_group_id = Array(Signal(self.group_width) for _ in range(depth))
        probe_consumer_id = Array(Signal(self.consumer_width) for _ in range(depth))

        alloc_ptr = Signal(range(0, depth))
        commit_ptr = Signal(range(0, depth))
        probe_ptr = Signal(range(0, depth))
        read_commit_ptr = Signal(range(0, depth))
        log_write_ptr = Signal(range(0, depth))
        segment_start = Signal(range(0, depth))
        report_start = Signal(range(0, depth))
        entry_id_counter = Signal(self.id_width, init=1)
        current_group = Signal(self.group_width, init=1)

        def wrap_pointer(pointer):
            return Mux(pointer == depth - 1, 0, pointer + 1)

        m.d.sync += self.cycle_tick.eq(self.cycle_tick + 1)

        m.d.comb += [
            self.committed_count.eq(self.occupied_count - self.candidate_count),
            self.space_available.eq(depth - self.occupied_count),
            self.full.eq(self.occupied_count == depth),
            self.write_ready.eq(self.enable & (self.occupied_count < depth)),
            self.candidate_present.eq(self.candidate_count != 0),
            self.committed_present.eq(self.committed_count != 0),
            self.current_group_id.eq(current_group),
            self.read_consumer_id.eq(self.consumer_id),
        ]

        read_has_data = self.probe_count < self.committed_count
        m.d.comb += [
            self.read_valid.eq(read_has_data),
            self.empty.eq(~read_has_data),
            self.read_data.eq(slot_data[probe_ptr]),
            self.read_entry_id.eq(slot_entry_id[probe_ptr]),
            self.read_accepted_tick.eq(slot_accepted_tick[probe_ptr]),
            self.read_group_id.eq(slot_group_id[probe_ptr]),
        ]

        report_address_sum = report_start + self.report_index
        report_address = Mux(
            report_address_sum >= depth,
            report_address_sum - depth,
            report_address_sum,
        )
        m.d.comb += [
            self.report_data.eq(probe_data[report_address]),
            self.report_entry_id.eq(probe_entry_id[report_address]),
            self.report_accepted_tick.eq(probe_accepted_tick[report_address]),
            self.report_observed_tick.eq(probe_observed_tick[report_address]),
            self.report_group_id.eq(probe_group_id[report_address]),
            self.report_consumer_id.eq(probe_consumer_id[report_address]),
            self.report_entry_valid.eq(
                self.report_valid & (self.report_index < self.report_count)
            ),
        ]

        write_accept = self.write_en & self.write_ready & ~self.write_discard
        with m.If(write_accept):
            m.d.sync += [
                slot_data[alloc_ptr].eq(self.write_data),
                slot_entry_id[alloc_ptr].eq(entry_id_counter),
                slot_accepted_tick[alloc_ptr].eq(self.cycle_tick),
                slot_group_id[alloc_ptr].eq(current_group),
                alloc_ptr.eq(wrap_pointer(alloc_ptr)),
                entry_id_counter.eq(entry_id_counter + 1),
                self.accepted_total.eq(self.accepted_total + 1),
            ]

        write_commit = self.write_commit & ~self.write_discard
        with m.If(write_commit):
            m.d.sync += [
                commit_ptr.eq(alloc_ptr),
                current_group.eq(current_group + 1),
                self.confirmed_total.eq(self.confirmed_total + self.candidate_count),
            ]

        with m.If(self.write_discard):
            m.d.sync += [
                alloc_ptr.eq(commit_ptr),
                current_group.eq(current_group + 1),
                self.revoked_total.eq(self.revoked_total + self.candidate_count),
            ]

        read_accept = (
            self.read_en
            & self.read_valid
            & self.enable
            & ~self.read_commit
            & ~self.read_discard
        )
        read_commit_now = self.read_commit & ~self.read_discard

        next_candidate_count = Mux(
            self.write_discard,
            0,
            Mux(
                write_commit,
                Mux(write_accept, 1, 0),
                self.candidate_count + Mux(write_accept, 1, 0),
            ),
        )
        next_occupied_count = Mux(
            self.write_discard,
            self.occupied_count - self.candidate_count,
            self.occupied_count + Mux(write_accept, 1, 0),
        )
        next_occupied_count = next_occupied_count - Mux(
            read_commit_now, self.probe_count, 0
        )
        m.d.sync += [
            self.candidate_count.eq(next_candidate_count),
            self.occupied_count.eq(next_occupied_count),
        ]

        with m.If(read_accept):
            m.d.sync += [
                probe_data[log_write_ptr].eq(self.read_data),
                probe_entry_id[log_write_ptr].eq(self.read_entry_id),
                probe_accepted_tick[log_write_ptr].eq(self.read_accepted_tick),
                probe_observed_tick[log_write_ptr].eq(self.cycle_tick),
                probe_group_id[log_write_ptr].eq(self.read_group_id),
                probe_consumer_id[log_write_ptr].eq(self.consumer_id),
                probe_ptr.eq(wrap_pointer(probe_ptr)),
                log_write_ptr.eq(wrap_pointer(log_write_ptr)),
                self.probe_count.eq(self.probe_count + 1),
                self.observed_total.eq(self.observed_total + 1),
            ]

        with m.If(self.read_commit & ~self.read_discard):
            m.d.sync += [
                read_commit_ptr.eq(probe_ptr),
                segment_start.eq(log_write_ptr),
                self.probe_count.eq(0),
                self.report_valid.eq(self.probe_count != 0),
                self.report_count.eq(self.probe_count),
                report_start.eq(segment_start),
                self.report_commit_tick.eq(self.cycle_tick),
                self.last_commit_count.eq(self.probe_count),
                self.last_commit_tick.eq(self.cycle_tick),
                self.completed_total.eq(self.completed_total + self.probe_count),
            ]

        with m.If(self.read_discard):
            m.d.sync += [
                probe_ptr.eq(read_commit_ptr),
                segment_start.eq(log_write_ptr),
                self.probe_count.eq(0),
                self.read_discarded_total.eq(
                    self.read_discarded_total + self.probe_count
                ),
            ]

        if self.domain != "sync":
            m = DomainRenamer({"sync": self.domain})(m)

        return m


class CandidateProvenanceQueueTest(GatewareTestCase):
    FRAGMENT_UNDER_TEST = CandidateProvenanceQueue
    FRAGMENT_ARGUMENTS = {"width": 8, "depth": 16, "consumer_width": 4}

    def initialize_signals(self):
        yield self.dut.enable.eq(1)

    def _tick(self):
        yield
        yield Settle()

    def _pulse(self, signal):
        yield signal.eq(1)
        yield from self._tick()
        yield signal.eq(0)
        yield from self._tick()

    def _write(self, value):
        yield self.dut.write_data.eq(value)
        yield self.dut.write_en.eq(1)
        yield from self._tick()
        yield self.dut.write_en.eq(0)
        yield from self._tick()

    def _read(self, consumer_id=0):
        yield self.dut.consumer_id.eq(consumer_id)
        yield self.dut.read_en.eq(1)
        yield Settle()
        record = {
            "data": (yield self.dut.read_data),
            "entry_id": (yield self.dut.read_entry_id),
            "accepted_tick": (yield self.dut.read_accepted_tick),
            "group_id": (yield self.dut.read_group_id),
            "consumer_id": (yield self.dut.read_consumer_id),
            "tick": (yield self.dut.cycle_tick),
        }
        yield from self._tick()
        yield self.dut.read_en.eq(0)
        yield from self._tick()
        return record

    def _read_report(self, index):
        yield self.dut.report_index.eq(index)
        yield Settle()
        return {
            "valid": (yield self.dut.report_entry_valid),
            "data": (yield self.dut.report_data),
            "entry_id": (yield self.dut.report_entry_id),
            "accepted_tick": (yield self.dut.report_accepted_tick),
            "observed_tick": (yield self.dut.report_observed_tick),
            "group_id": (yield self.dut.report_group_id),
            "consumer_id": (yield self.dut.report_consumer_id),
        }

    @sync_test_case
    def test_candidate_and_committed_ranges(self):
        dut = self.dut

        self.assertEqual((yield dut.empty), 1)
        self.assertEqual((yield dut.read_valid), 0)
        self.assertEqual((yield dut.full), 0)
        self.assertEqual((yield dut.space_available), 16)
        self.assertEqual((yield dut.candidate_count), 0)
        self.assertEqual((yield dut.committed_count), 0)
        self.assertEqual((yield dut.occupied_count), 0)

        yield from self._write(0xAA)
        self.assertEqual((yield dut.candidate_count), 1)
        self.assertEqual((yield dut.committed_count), 0)
        self.assertEqual((yield dut.occupied_count), 1)
        self.assertEqual((yield dut.space_available), 15)
        self.assertEqual((yield dut.empty), 1)
        self.assertEqual((yield dut.write_ready), 1)
        self.assertEqual((yield dut.accepted_total), 1)

        yield from self._pulse(dut.write_commit)
        self.assertEqual((yield dut.candidate_count), 0)
        self.assertEqual((yield dut.committed_count), 1)
        self.assertEqual((yield dut.occupied_count), 1)
        self.assertEqual((yield dut.empty), 0)
        self.assertEqual((yield dut.read_valid), 1)
        self.assertEqual((yield dut.confirmed_total), 1)
        self.assertEqual((yield dut.current_group_id), 2)

        record = yield from self._read(consumer_id=1)
        self.assertEqual(record["data"], 0xAA)
        self.assertEqual(record["entry_id"], 1)
        self.assertEqual(record["group_id"], 1)
        self.assertEqual(record["consumer_id"], 1)
        self.assertEqual((yield dut.probe_count), 1)
        self.assertEqual((yield dut.observed_total), 1)
        self.assertEqual((yield dut.empty), 1)

        yield from self._pulse(dut.read_commit)
        self.assertEqual((yield dut.probe_count), 0)
        self.assertEqual((yield dut.occupied_count), 0)
        self.assertEqual((yield dut.committed_count), 0)
        self.assertEqual((yield dut.space_available), 16)
        self.assertEqual((yield dut.completed_total), 1)
        self.assertEqual((yield dut.last_commit_count), 1)
        self.assertEqual((yield dut.report_valid), 1)
        self.assertEqual((yield dut.report_count), 1)

        report = yield from self._read_report(0)
        self.assertTrue(report["valid"])
        self.assertEqual(report["data"], 0xAA)
        self.assertEqual(report["entry_id"], 1)
        self.assertEqual(report["accepted_tick"], record["accepted_tick"])
        self.assertEqual(report["observed_tick"], record["tick"])
        self.assertEqual(report["group_id"], 1)
        self.assertEqual(report["consumer_id"], 1)

        completed_before = (yield dut.completed_total)
        yield from self._read_report(0)
        yield from self._read_report(0)
        self.assertEqual((yield dut.completed_total), completed_before)

    @sync_test_case
    def test_duplicate_values_keep_distinct_provenance(self):
        dut = self.dut

        yield from self._write(0x5A)
        yield from self._write(0x5A)
        yield from self._pulse(dut.write_commit)

        first = yield from self._read(consumer_id=3)
        second = yield from self._read(consumer_id=4)
        self.assertEqual((first["data"], second["data"]), (0x5A, 0x5A))
        self.assertEqual((first["entry_id"], second["entry_id"]), (1, 2))
        self.assertNotEqual(first["accepted_tick"], second["accepted_tick"])
        self.assertNotEqual(first["tick"], second["tick"])

        yield from self._pulse(dut.read_discard)
        self.assertEqual((yield dut.probe_count), 0)
        self.assertEqual((yield dut.empty), 0)
        self.assertEqual((yield dut.read_discarded_total), 2)
        self.assertEqual((yield dut.completed_total), 0)

        reread_first = yield from self._read(consumer_id=5)
        reread_second = yield from self._read(consumer_id=6)
        self.assertEqual((reread_first["entry_id"], reread_second["entry_id"]), (1, 2))
        self.assertEqual(reread_first["accepted_tick"], first["accepted_tick"])
        self.assertEqual(reread_second["accepted_tick"], second["accepted_tick"])
        self.assertNotEqual(reread_first["tick"], first["tick"])

        yield from self._pulse(dut.read_commit)
        self.assertEqual((yield dut.completed_total), 2)
        self.assertEqual((yield dut.report_count), 2)

        report_zero = yield from self._read_report(0)
        report_one = yield from self._read_report(1)
        self.assertEqual(report_zero["entry_id"], 1)
        self.assertEqual(report_one["entry_id"], 2)
        self.assertEqual(report_zero["data"], 0x5A)
        self.assertEqual(report_one["data"], 0x5A)
        self.assertEqual(report_zero["observed_tick"], reread_first["tick"])
        self.assertEqual(report_one["observed_tick"], reread_second["tick"])
        self.assertEqual(report_zero["consumer_id"], 5)
        self.assertEqual(report_one["consumer_id"], 6)

    @sync_test_case
    def test_revoked_candidates_do_not_join_next_group(self):
        dut = self.dut

        yield from self._write(0x11)
        yield from self._write(0x22)
        self.assertEqual((yield dut.candidate_count), 2)
        yield from self._pulse(dut.write_discard)

        self.assertEqual((yield dut.candidate_count), 0)
        self.assertEqual((yield dut.occupied_count), 0)
        self.assertEqual((yield dut.revoked_total), 2)
        self.assertEqual((yield dut.space_available), 16)
        self.assertEqual((yield dut.current_group_id), 2)

        yield from self._write(0x11)
        yield from self._pulse(dut.write_commit)
        record = yield from self._read(consumer_id=2)

        self.assertEqual(record["data"], 0x11)
        self.assertEqual(record["entry_id"], 3)
        self.assertEqual(record["group_id"], 2)
        yield from self._pulse(dut.read_commit)
        self.assertEqual((yield dut.completed_total), 1)

    @sync_test_case
    def test_packet_commit_and_independent_read_overlap(self):
        dut = self.dut

        yield from self._write(0xA0)
        yield from self._write(0xA1)
        yield from self._pulse(dut.write_commit)
        yield from self._write(0xB0)

        yield dut.write_commit.eq(1)
        yield dut.read_en.eq(1)
        yield dut.consumer_id.eq(7)
        overlapping = {
            "data": (yield dut.read_data),
            "entry_id": (yield dut.read_entry_id),
        }
        yield from self._tick()
        yield dut.write_commit.eq(0)
        yield dut.read_en.eq(0)
        yield from self._tick()

        self.assertEqual(overlapping, {"data": 0xA0, "entry_id": 1})
        self.assertEqual((yield dut.confirmed_total), 3)
        self.assertEqual((yield dut.observed_total), 1)
        self.assertEqual((yield dut.probe_count), 1)
        self.assertEqual((yield dut.candidate_count), 0)
        self.assertEqual((yield dut.occupied_count), 3)

        yield from self._pulse(dut.read_commit)
        self.assertEqual((yield dut.completed_total), 1)

        second = yield from self._read(consumer_id=8)
        self.assertEqual((second["data"], second["entry_id"]), (0xA1, 2))
        yield from self._pulse(dut.read_commit)

        third = yield from self._read(consumer_id=9)
        self.assertEqual((third["data"], third["entry_id"]), (0xB0, 3))
        yield from self._pulse(dut.read_commit)

        self.assertEqual((yield dut.completed_total), 3)
        self.assertEqual((yield dut.occupied_count), 0)
        self.assertEqual((yield dut.space_available), 16)

    @sync_test_case
    def test_back_to_back_throughput_and_report_range(self):
        dut = self.dut
        values = list(range(16))

        yield dut.write_en.eq(1)
        for value in values:
            yield dut.write_data.eq(value)
            yield from self._tick()
        yield dut.write_en.eq(0)
        yield from self._tick()

        self.assertEqual((yield dut.accepted_total), 16)
        self.assertEqual((yield dut.candidate_count), 16)
        self.assertEqual((yield dut.occupied_count), 16)
        self.assertEqual((yield dut.full), 1)

        yield from self._pulse(dut.write_commit)
        self.assertEqual((yield dut.committed_count), 16)

        records = []
        yield dut.read_en.eq(1)
        for expected_id in range(1, 17):
            data = (yield dut.read_data)
            entry_id = (yield dut.read_entry_id)
            records.append((data, entry_id))
            yield from self._tick()
        yield dut.read_en.eq(0)
        yield from self._tick()

        self.assertEqual(records, [(value, value + 1) for value in values])
        self.assertEqual((yield dut.observed_total), 16)
        self.assertEqual((yield dut.probe_count), 16)
        self.assertEqual((yield dut.empty), 1)

        yield from self._pulse(dut.read_commit)
        self.assertEqual((yield dut.completed_total), 16)
        self.assertEqual((yield dut.occupied_count), 0)
        self.assertEqual((yield dut.report_count), 16)

        for index, value in enumerate(values):
            report = yield from self._read_report(index)
            self.assertTrue(report["valid"])
            self.assertEqual(report["data"], value)
            self.assertEqual(report["entry_id"], value + 1)

    @sync_test_case
    def test_simultaneous_ports_keep_one_transfer_per_cycle(self):
        dut = self.dut

        for value in range(0x80, 0x88):
            yield from self._write(value)
        yield from self._pulse(dut.write_commit)

        yield dut.write_en.eq(1)
        yield dut.read_en.eq(1)
        old_values = []
        for index in range(8):
            new_value = 0x40 + index
            yield dut.write_data.eq(new_value)
            yield dut.consumer_id.eq(index)
            yield Settle()

            old_values.append((yield dut.read_data))
            yield from self._tick()

            self.assertEqual((yield dut.accepted_total), 8 + index + 1)
            self.assertEqual((yield dut.observed_total), index + 1)

        yield dut.write_en.eq(0)
        yield dut.read_en.eq(0)
        yield from self._tick()

        self.assertEqual(old_values, list(range(0x80, 0x88)))
        self.assertEqual((yield dut.accepted_total), 16)
        self.assertEqual((yield dut.observed_total), 8)
        self.assertEqual((yield dut.candidate_count), 8)
        self.assertEqual((yield dut.occupied_count), 16)
        self.assertEqual((yield dut.full), 1)
        self.assertEqual((yield dut.probe_count), 8)
        self.assertEqual((yield dut.empty), 1)

        yield from self._pulse(dut.write_commit)
        self.assertEqual((yield dut.candidate_count), 0)
        self.assertEqual((yield dut.committed_count), 16)
        self.assertEqual((yield dut.read_valid), 1)

        yield from self._pulse(dut.read_commit)
        self.assertEqual((yield dut.completed_total), 8)
        self.assertEqual((yield dut.occupied_count), 8)

        new_records = []
        yield dut.read_en.eq(1)
        for index in range(8):
            data = (yield dut.read_data)
            entry_id = (yield dut.read_entry_id)
            new_records.append((data, entry_id))
            yield from self._tick()
        yield dut.read_en.eq(0)
        yield from self._tick()
        self.assertEqual(new_records, [(0x40 + i, 9 + i) for i in range(8)])

        yield from self._pulse(dut.read_commit)
        self.assertEqual((yield dut.completed_total), 16)
        self.assertEqual((yield dut.occupied_count), 0)

    @sync_test_case
    def test_missing_observation_window_preserves_confirmed_range(self):
        dut = self.dut
        values = list(range(0x30, 0x38))

        for value in values:
            yield from self._write(value)
        yield from self._pulse(dut.write_commit)

        for consumer in range(8):
            yield from self._read(consumer_id=consumer)

        for _ in range(24):
            yield from self._tick()

        self.assertEqual((yield dut.observed_total), 8)
        self.assertEqual((yield dut.completed_total), 0)
        yield from self._pulse(dut.read_commit)

        self.assertEqual((yield dut.completed_total), 8)
        self.assertEqual((yield dut.report_count), 8)
        for index, value in enumerate(values):
            report = yield from self._read_report(index)
            self.assertTrue(report["valid"])
            self.assertEqual(report["data"], value)
            self.assertEqual(report["entry_id"], index + 1)
            self.assertEqual(report["consumer_id"], index)

        total = (yield dut.completed_total)
        yield from self._read_report(3)
        yield from self._read_report(3)
        self.assertEqual((yield dut.completed_total), total)

    @sync_test_case
    def test_disable_preserves_state_and_completion(self):
        dut = self.dut

        yield from self._write(0x77)
        yield from self._pulse(dut.write_commit)
        yield from self._read(consumer_id=1)
        yield from self._pulse(dut.read_commit)

        yield from self._write(0x88)
        yield from self._pulse(dut.write_commit)

        completed_before = (yield dut.completed_total)
        report_id_before = (yield dut.report_entry_id)
        yield dut.enable.eq(0)
        for _ in range(5):
            yield from self._tick()

        self.assertEqual((yield dut.write_ready), 0)
        self.assertEqual((yield dut.read_data), 0x88)
        self.assertEqual((yield dut.read_valid), 1)
        self.assertEqual((yield dut.occupied_count), 1)
        self.assertEqual((yield dut.completed_total), completed_before)
        self.assertEqual((yield dut.report_entry_id), report_id_before)

        yield dut.read_en.eq(1)
        yield from self._tick()
        yield dut.read_en.eq(0)
        yield from self._tick()
        self.assertEqual((yield dut.observed_total), 1)
        self.assertEqual((yield dut.probe_count), 0)

        yield dut.enable.eq(1)
        record = yield from self._read(consumer_id=2)
        self.assertEqual(record["data"], 0x88)
        yield from self._pulse(dut.read_commit)
        self.assertEqual((yield dut.completed_total), completed_before + 1)
        self.assertEqual((yield dut.occupied_count), 0)

    @sync_test_case
    def test_long_runtime_keeps_fixed_in_flight_bound(self):
        dut = self.dut
        packets = 40

        for packet in range(packets):
            low = (packet * 2) & 0xFF
            high = (low + 1) & 0xFF
            yield from self._write(low)
            yield from self._write(high)
            self.assertLessEqual((yield dut.occupied_count), 16)
            yield from self._pulse(dut.write_commit)

            first = yield from self._read(consumer_id=packet & 0x03)
            second = yield from self._read(consumer_id=(packet + 1) & 0x03)
            self.assertEqual(first["data"], low)
            self.assertEqual(second["data"], high)
            self.assertLessEqual((yield dut.probe_count), 16)

            yield from self._pulse(dut.read_commit)
            self.assertEqual((yield dut.occupied_count), 0)
            self.assertLessEqual((yield dut.report_count), 16)

        self.assertEqual((yield dut.accepted_total), packets * 2)
        self.assertEqual((yield dut.confirmed_total), packets * 2)
        self.assertEqual((yield dut.completed_total), packets * 2)
        self.assertEqual((yield dut.occupied_count), 0)
        self.assertEqual((yield dut.report_count), 2)


if __name__ == "__main__":
    unittest.main()
