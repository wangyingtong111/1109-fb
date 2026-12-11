# amaranth: UnusedElaboratable=no

import unittest

from amaranth import *
from amaranth.back import verilog
from amaranth.sim import Simulator

from amaranth_stdio.serial import (
    AsyncSerialRX,
    AsyncSerial,
    FrameDiagnosticHistory,
    Parity,
    _FrameRecordLayout,
)


def odd_parity_bit(data, data_bits=8):
    """Standard odd parity bit: the total number of 1 bits (data + parity) is odd."""
    ones = 0
    for index in range(data_bits):
        ones += (data >> index) & 1
    return 1 ^ (ones & 1)


def even_parity_bit(data, data_bits=8):
    ones = 0
    for index in range(data_bits):
        ones += (data >> index) & 1
    return ones & 1


def frame_bits(data, parity=Parity.NONE, *, parity_bit=None, stop_bit=1, data_bits=8):
    """Build the line level sequence for one frame (start, data LSB first, parity, stop)."""
    bits = [0]  # start bit
    for index in range(data_bits):
        bits.append((data >> index) & 1)
    if parity != Parity.NONE:
        if parity_bit is None:
            if parity == Parity.ODD:
                parity_bit = odd_parity_bit(data, data_bits)
            elif parity == Parity.EVEN:
                parity_bit = even_parity_bit(data, data_bits)
            elif parity == Parity.MARK:
                parity_bit = 1
            elif parity == Parity.SPACE:
                parity_bit = 0
            else:  # pragma: no cover
                raise ValueError(parity)
        bits.append(parity_bit)
    bits.append(stop_bit)
    return bits


def run_sim(dut, testbench):
    sim = Simulator(dut)
    sim.add_clock(1e-6)
    sim.add_testbench(testbench)
    sim.run()


def read_record(ctx, record, *, retain_data=True):
    values = {
        "seq":      int(ctx.get(record.seq)),
        "stamp":    int(ctx.get(record.stamp)),
        "parity":   int(ctx.get(record.parity)),
        "frame":    int(ctx.get(record.frame)),
        "overflow": int(ctx.get(record.overflow)),
    }
    if retain_data:
        values["data"] = int(ctx.get(record.data))
    return values


async def send_frame(ctx, dut, bits, divisor, *, retain_data=True):
    """Drive one frame with one bit cell per ``divisor`` clocks.

    Returns one snapshot of the newest record for every ``diag_update`` pulse
    observed while the frame is transmitted. The poll runs every clock edge so
    the one-cycle commit strobe is never missed.
    """
    snapshots = []
    for bit in bits:
        ctx.set(dut.i, bit)
        for _ in range(divisor):
            await ctx.tick()
            if ctx.get(dut.diag_update):
                snapshot = read_record(ctx, dut.diag_history[0],
                                      retain_data=retain_data)
                snapshot["rdy"] = int(ctx.get(dut.rdy))
                snapshot["out_data"] = int(ctx.get(dut.data))
                snapshot["leg_parity"] = int(ctx.get(dut.err.parity))
                snapshot["leg_frame"] = int(ctx.get(dut.err.frame))
                snapshot["leg_overflow"] = int(ctx.get(dut.err.overflow))
                snapshots.append(snapshot)
    return snapshots


async def idle_line(ctx, dut, divisor, cells=2):
    ctx.set(dut.i, 1)
    await ctx.tick().repeat(divisor * cells)


class FrameDiagnosticHistoryTestCase(unittest.TestCase):
    def _log(self, depth=2, data_bits=8, retain_data=True):
        return FrameDiagnosticHistory(
            layout=_FrameRecordLayout(data_bits, retain_data=retain_data),
            depth=depth)

    def test_reset_is_empty(self):
        dut = self._log(depth=2)

        async def testbench(ctx):
            await ctx.tick()
            self.assertEqual(ctx.get(dut.level), 0)
            self.assertEqual(ctx.get(dut.evicted), 0)
            self.assertEqual(ctx.get(dut.update), 0)
            for index in range(2):
                record = dut.history[index]
                self.assertEqual(
                    tuple(int(ctx.get(getattr(record, name)))
                          for name in ("seq", "stamp", "parity", "frame",
                                       "overflow", "data")),
                    (0, 0, 0, 0, 0, 0))

        run_sim(dut, testbench)

    def test_push_is_newest_first_with_one_cycle_update(self):
        dut = self._log(depth=3)

        async def testbench(ctx):
            for seq, data in ((0, 0x11), (1, 0x22), (2, 0x33)):
                ctx.set(dut.record.seq, seq)
                ctx.set(dut.record.stamp, 100 + seq)
                ctx.set(dut.record.data, data)
                ctx.set(dut.record.parity, seq & 1)
                ctx.set(dut.record.frame, 0)
                ctx.set(dut.record.overflow, 0)
                ctx.set(dut.push, 1)
                await ctx.tick()
                ctx.set(dut.push, 0)
                # The commit strobe and the updated head are visible together.
                self.assertEqual(ctx.get(dut.update), 1)
                self.assertEqual(ctx.get(dut.level), seq + 1)
                head = read_record(ctx, dut.history[0])
                self.assertEqual(head["seq"], seq)
                self.assertEqual(head["stamp"], 100 + seq)
                self.assertEqual(head["data"], data)
                await ctx.tick()
                self.assertEqual(ctx.get(dut.update), 0)
            self.assertEqual(ctx.get(dut.level), 3)
            self.assertEqual(ctx.get(dut.history[0].seq), 2)
            self.assertEqual(ctx.get(dut.history[1].seq), 1)
            self.assertEqual(ctx.get(dut.history[2].seq), 0)

        run_sim(dut, testbench)

    def test_capacity_is_bounded_and_eviction_is_counted(self):
        dut = self._log(depth=2)

        async def testbench(ctx):
            for seq in range(4):
                ctx.set(dut.record.seq, seq)
                ctx.set(dut.record.stamp, seq)
                ctx.set(dut.record.data, 0x10 + seq)
                ctx.set(dut.record.parity, 0)
                ctx.set(dut.record.frame, 0)
                ctx.set(dut.record.overflow, 0)
                ctx.set(dut.push, 1)
                await ctx.tick()
                ctx.set(dut.push, 0)
                await ctx.tick()
            self.assertEqual(ctx.get(dut.level), 2)
            self.assertEqual(ctx.get(dut.evicted), 2)
            self.assertEqual(ctx.get(dut.history[0].seq), 3)
            self.assertEqual(ctx.get(dut.history[0].data), 0x13)
            self.assertEqual(ctx.get(dut.history[1].seq), 2)
            self.assertEqual(ctx.get(dut.history[1].data), 0x12)

        run_sim(dut, testbench)

    def test_clear_empties_history(self):
        dut = self._log(depth=2)

        async def testbench(ctx):
            for seq in (0, 1):
                ctx.set(dut.record.seq, seq)
                ctx.set(dut.record.data, 0x40 + seq)
                ctx.set(dut.push, 1)
                await ctx.tick()
                ctx.set(dut.push, 0)
                await ctx.tick()
            self.assertEqual(ctx.get(dut.level), 2)
            ctx.set(dut.clear, 1)
            await ctx.tick()
            ctx.set(dut.clear, 0)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.level), 0)
            for index in range(2):
                self.assertEqual(int(ctx.get(dut.history[index].seq)), 0)
                self.assertEqual(int(ctx.get(dut.history[index].data)), 0)
            # A later push works normally after clearing.
            ctx.set(dut.record.seq, 9)
            ctx.set(dut.record.data, 0x77)
            ctx.set(dut.push, 1)
            await ctx.tick()
            ctx.set(dut.push, 0)
            self.assertEqual(ctx.get(dut.level), 1)
            self.assertEqual(ctx.get(dut.history[0].seq), 9)
            self.assertEqual(ctx.get(dut.history[0].data), 0x77)

        run_sim(dut, testbench)

    def test_clear_coincident_with_push_keeps_new_record(self):
        dut = self._log(depth=2)

        async def testbench(ctx):
            # Old record A.
            ctx.set(dut.record.seq, 0)
            ctx.set(dut.record.stamp, 1)
            ctx.set(dut.record.data, 0xAA)
            ctx.set(dut.record.parity, 1)
            ctx.set(dut.record.frame, 0)
            ctx.set(dut.record.overflow, 0)
            ctx.set(dut.push, 1)
            await ctx.tick()
            ctx.set(dut.push, 0)
            await ctx.tick()
            # Clear old state and commit the next frame B on the same edge.
            ctx.set(dut.record.seq, 1)
            ctx.set(dut.record.stamp, 2)
            ctx.set(dut.record.data, 0xBB)
            ctx.set(dut.record.parity, 1)
            ctx.set(dut.record.frame, 0)
            ctx.set(dut.record.overflow, 1)
            ctx.set(dut.push, 1)
            ctx.set(dut.clear, 1)
            await ctx.tick()
            ctx.set(dut.push, 0)
            ctx.set(dut.clear, 0)
            self.assertEqual(ctx.get(dut.level), 1)
            self.assertEqual(ctx.get(dut.update), 1)
            head = read_record(ctx, dut.history[0])
            self.assertEqual(head["seq"], 1)
            self.assertEqual(head["data"], 0xBB)
            self.assertEqual(head["parity"], 1)
            self.assertEqual(head["overflow"], 1)
            # The displaced/cleared tail slot is zero, not old record A.
            self.assertEqual(int(ctx.get(dut.history[1].seq)), 0)
            self.assertEqual(int(ctx.get(dut.history[1].data)), 0)

        run_sim(dut, testbench)

    def test_parameter_validation(self):
        layout = _FrameRecordLayout(8)
        with self.assertRaises(TypeError):
            FrameDiagnosticHistory(layout=layout, depth=0)
        with self.assertRaises(TypeError):
            FrameDiagnosticHistory(layout=layout, depth=2.0)
        with self.assertRaises(TypeError):
            FrameDiagnosticHistory(layout=layout, depth=True)


class AsyncSerialRXDiagnosticsTestCase(unittest.TestCase):
    def test_prompt_frame_timely_vs_short_read_pause(self):
        # Exact frame from the field report: data byte 1 ("一"), corrupted odd
        # parity bit (correct odd parity for 0x01 is 0, line carries 1), stop
        # bit normal. The batch observation probe uses divisor 8 and this bit
        # sequence; the leading/trailing ones are idle cells.
        prompt_bits = [1, 0, 1, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1]

        def scenario(ack):
            rx = AsyncSerialRX(divisor=8, data_bits=8, parity="odd")
            result = {}

            async def testbench(ctx):
                ctx.set(rx.ack, ack)
                snapshots = await send_frame(ctx, rx, prompt_bits, 8)
                await ctx.tick().repeat(8)
                result["snapshots"] = snapshots
                result["level"] = int(ctx.get(rx.diag_level))
                result["head"] = read_record(ctx, rx.diag_history[0])
                result["legacy"] = {
                    "data":     int(ctx.get(rx.data)),
                    "parity":   int(ctx.get(rx.err.parity)),
                    "frame":    int(ctx.get(rx.err.frame)),
                    "overflow": int(ctx.get(rx.err.overflow)),
                }

            run_sim(rx, testbench)
            return result

        timely = scenario(True)
        self.assertEqual(len(timely["snapshots"]), 1)
        good_read = timely["snapshots"][0]
        record_fields = ("seq", "stamp", "data", "parity", "frame", "overflow")
        self.assertEqual((good_read["seq"], good_read["data"]), (0, 1))
        self.assertEqual((good_read["parity"], good_read["frame"],
                          good_read["overflow"]), (1, 0, 0))
        self.assertEqual(timely["level"], 1)
        self.assertEqual(timely["head"],
                         {name: good_read[name] for name in record_fields})
        # The legacy interface reports the parity fault to a timely reader.
        self.assertEqual(timely["legacy"],
                         {"data": 1, "parity": 1, "frame": 0, "overflow": 0})

        paused = scenario(False)
        self.assertEqual(len(paused["snapshots"]), 1)
        paused_record = paused["snapshots"][0]
        # The line-side fault is not lost by the read pause: the very same
        # frame carries both the real parity failure and the overflow fact.
        self.assertEqual((paused_record["seq"], paused_record["data"]), (0, 1))
        self.assertEqual((paused_record["parity"], paused_record["frame"],
                          paused_record["overflow"]), (1, 0, 1))
        self.assertEqual(paused["level"], 1)
        self.assertEqual(paused["head"],
                         {name: paused_record[name] for name in record_fields})
        # The unchanged legacy round only exposes overflow and keeps the old
        # residual data/parity; the diagnostic history is what recovers the
        # true line classification of that frame.
        self.assertEqual(paused["legacy"]["overflow"], 1)
        self.assertEqual(paused["legacy"]["parity"], 0)
        self.assertEqual(paused["legacy"]["data"], 0)

    def test_paused_bad_frame_stays_verifiable_after_resume(self):
        rx = AsyncSerialRX(divisor=5, data_bits=8, parity="odd", diag_depth=4)
        bad_frame = frame_bits(0x01, Parity.ODD, parity_bit=1)

        async def testbench(ctx):
            ctx.set(rx.ack, 0)  # reader is paused for the whole frame
            snapshots = await send_frame(ctx, rx, bad_frame, 5)
            self.assertEqual(len(snapshots), 1)
            recorded = snapshots[0]
            self.assertEqual((recorded["data"], recorded["parity"],
                               recorded["overflow"]), (1, 1, 1))
            # Time passes and the reader resumes; the record is still the same
            # frame and still correlates both facts.
            await ctx.tick().repeat(40)
            head = read_record(ctx, rx.diag_history[0])
            self.assertEqual(head["seq"], recorded["seq"])
            self.assertEqual((head["data"], head["parity"],
                              head["frame"], head["overflow"]), (1, 1, 0, 1))
            ctx.set(rx.ack, 1)
            await ctx.tick().repeat(10)
            head = read_record(ctx, rx.diag_history[0])
            self.assertEqual((head["parity"], head["overflow"]), (1, 1))

        run_sim(rx, testbench)

    def test_adjacent_parity_frame_and_stop_and_overflow_are_distinct(self):
        rx = AsyncSerialRX(divisor=5, data_bits=8, parity="odd", diag_depth=8)
        frame_parity = frame_bits(0x01, Parity.ODD, parity_bit=1)        # parity fault
        frame_stop = frame_bits(0x55, Parity.ODD, stop_bit=0)             # bad stop
        frame_overflow = frame_bits(0xA5, Parity.ODD)                    # good line

        async def testbench(ctx):
            ctx.set(rx.ack, 1)
            a = await send_frame(ctx, rx, frame_parity, 5)
            await idle_line(ctx, rx, 5)
            b = await send_frame(ctx, rx, frame_stop, 5)
            await idle_line(ctx, rx, 5)
            ctx.set(rx.ack, 0)  # consumer capacity unavailable for frame C
            c = await send_frame(ctx, rx, frame_overflow, 5)
            await ctx.tick().repeat(10)

            self.assertEqual(len(a) == len(b) == len(c) == 1, True)
            self.assertEqual(ctx.get(rx.diag_level), 3)
            self.assertEqual(ctx.get(rx.diag_evicted), 0)

            newest = read_record(ctx, rx.diag_history[0])
            middle = read_record(ctx, rx.diag_history[1])
            oldest = read_record(ctx, rx.diag_history[2])
            # Newest-first ordering: C (overflow), B (bad stop), A (bad parity).
            self.assertEqual((newest["seq"], newest["data"], newest["parity"],
                               newest["frame"], newest["overflow"]),
                             (2, 0xA5, 0, 0, 1))
            self.assertEqual((middle["seq"], middle["data"], middle["parity"],
                              middle["frame"], middle["overflow"]),
                             (1, 0x55, 0, 1, 0))
            self.assertEqual((oldest["seq"], oldest["data"], oldest["parity"],
                              oldest["frame"], oldest["overflow"]),
                             (0, 0x01, 1, 0, 0))
            # Determinable time/source order from completion stamps.
            self.assertLess(oldest["stamp"], middle["stamp"])
            self.assertLess(middle["stamp"], newest["stamp"])
            # The per-update snapshots agree with the retained history.
            self.assertEqual(a[0]["seq"], oldest["seq"])
            self.assertEqual(b[0]["seq"], middle["seq"])
            self.assertEqual(c[0]["seq"], newest["seq"])

        run_sim(rx, testbench)

    def test_plain_read_pause_on_good_line_reports_no_false_parity(self):
        rx = AsyncSerialRX(divisor=5, data_bits=8, parity="odd", diag_depth=8)
        good_frames = [
            frame_bits(0x01, Parity.ODD),   # correct odd parity bit is 0
            frame_bits(0x55, Parity.ODD),
            frame_bits(0xA5, Parity.ODD),
        ]

        async def testbench(ctx):
            ctx.set(rx.ack, 0)  # ordinary read pause, line stays correct
            records = []
            for frame in good_frames:
                records.extend(await send_frame(ctx, rx, frame, 5))
                await idle_line(ctx, rx, 5)
            self.assertEqual(len(records), 3)
            for record in records:
                self.assertEqual(record["parity"], 0, record)
                self.assertEqual(record["frame"], 0, record)
                self.assertEqual(record["overflow"], 1, record)
            self.assertEqual(ctx.get(rx.diag_level), 3)
            # Resume consumption: a correct frame is delivered through the
            # original data/rdy/err path with all legacy error flags clear.
            ctx.set(rx.ack, 1)
            resumed = await send_frame(ctx, rx, frame_bits(0x3C, Parity.ODD), 5)
            await ctx.tick().repeat(6)
            self.assertEqual(len(resumed), 1)
            record = resumed[0]
            self.assertEqual((record["data"], record["parity"], record["frame"],
                              record["overflow"]), (0x3C, 0, 0, 0))
            self.assertEqual(record["rdy"], 1)
            self.assertEqual(record["out_data"], 0x3C)
            self.assertEqual((record["leg_parity"], record["leg_frame"],
                              record["leg_overflow"]), (0, 0, 0))

        run_sim(rx, testbench)

    def test_identical_consecutive_bytes_are_distinct_events_at_line_rate(self):
        rx = AsyncSerialRX(divisor=5, data_bits=8, parity="odd", diag_depth=4)
        frame = frame_bits(0x55, Parity.ODD)

        async def testbench(ctx):
            ctx.set(rx.ack, 1)
            first = await send_frame(ctx, rx, frame, 5)
            # Back-to-back frames with no idle gap, matching continuous traffic.
            second = await send_frame(ctx, rx, frame, 5)
            await ctx.tick().repeat(6)

            self.assertEqual(len(first), 1)
            self.assertEqual(len(second), 1)
            a, b = first[0], second[0]
            # Same residual-looking byte value must not merge the two events.
            self.assertEqual(a["data"], b["data"], 0x55)
            self.assertEqual((a["seq"], b["seq"]), (0, 1))
            self.assertEqual((a["parity"], a["frame"], a["overflow"]), (0, 0, 0))
            self.assertEqual((b["parity"], b["frame"], b["overflow"]), (0, 0, 0))
            # Original output usage and one frame of physical bit time per frame:
            # 1 start + 8 data + 1 parity + 1 stop = 11 cells * divisor 5.
            self.assertEqual(a["rdy"], 1)
            self.assertEqual(b["rdy"], 1)
            self.assertEqual(a["out_data"], 0x55)
            self.assertEqual(b["out_data"], 0x55)
            self.assertEqual(b["stamp"] - a["stamp"], 11 * 5)
            self.assertEqual(ctx.get(rx.diag_level), 2)
            self.assertEqual(ctx.get(rx.diag_history[0].seq), 1)
            self.assertEqual(ctx.get(rx.diag_history[1].seq), 0)

        run_sim(rx, testbench)

    def test_history_is_bounded_by_configured_capacity(self):
        rx = AsyncSerialRX(divisor=5, data_bits=8, parity="none", diag_depth=3)

        async def testbench(ctx):
            ctx.set(rx.ack, 1)
            for data in (0x00, 0x11, 0x22, 0x33, 0x44, 0x55):
                await send_frame(ctx, rx, frame_bits(data, Parity.NONE), 5)
                await idle_line(ctx, rx, 1)
            await ctx.tick().repeat(6)
            self.assertEqual(ctx.get(rx.diag_level), 3)
            self.assertEqual(ctx.get(rx.diag_evicted), 3)
            self.assertEqual(int(ctx.get(rx.diag_history[0].seq)), 5)
            self.assertEqual(int(ctx.get(rx.diag_history[0].data)), 0x55)
            self.assertEqual(int(ctx.get(rx.diag_history[1].seq)), 4)
            self.assertEqual(int(ctx.get(rx.diag_history[1].data)), 0x44)
            self.assertEqual(int(ctx.get(rx.diag_history[2].seq)), 3)
            self.assertEqual(int(ctx.get(rx.diag_history[2].data)), 0x33)

        run_sim(rx, testbench)

    def test_clear_resets_retained_records_but_not_frame_identity(self):
        rx = AsyncSerialRX(divisor=5, parity="odd", diag_depth=4)

        async def testbench(ctx):
            ctx.set(rx.ack, 1)
            await send_frame(ctx, rx, frame_bits(0x11, Parity.ODD), 5)
            await idle_line(ctx, rx, 1)
            await send_frame(ctx, rx, frame_bits(0x22, Parity.ODD), 5)
            self.assertEqual(ctx.get(rx.diag_level), 2)
            ctx.set(rx.diag_clear, 1)
            await ctx.tick()
            ctx.set(rx.diag_clear, 0)
            await ctx.tick()
            self.assertEqual(ctx.get(rx.diag_level), 0)
            for index in range(4):
                self.assertEqual(int(ctx.get(rx.diag_history[index].seq)), 0)
            # The next real arrival is still the next frame in the monotonic
            # sequence; clearing old state does not renumber it as frame zero.
            snapshots = await send_frame(ctx, rx, frame_bits(0x33, Parity.ODD), 5)
            self.assertEqual(snapshots[0]["seq"], 2)
            self.assertEqual(ctx.get(rx.diag_level), 1)
            self.assertEqual(int(ctx.get(rx.diag_history[0].data)), 0x33)

        run_sim(rx, testbench)

    def test_clear_coincident_with_new_bad_frame_attributes_event_to_next_frame(self):
        rx = AsyncSerialRX(divisor=5, data_bits=8, parity="odd", diag_depth=4)
        frame_a = frame_bits(0x01, Parity.ODD, parity_bit=1)  # old bad frame
        frame_b = frame_bits(0x02, Parity.ODD, parity_bit=1)  # next bad frame
        updates = []

        async def drive_with_race(ctx, bits):
            clear_armed = False
            for bit in bits:
                ctx.set(rx.i, bit)
                for _ in range(5):
                    await ctx.tick()
                    # diag_done is high in the real DONE cycle of the frame;
                    # raise clear in that same cycle so it is sampled on the
                    # commit edge together with the new record push.
                    if ctx.get(rx.diag_done):
                        ctx.set(rx.diag_clear, 1)
                        clear_armed = True
                    elif clear_armed and ctx.get(rx.diag_update):
                        ctx.set(rx.diag_clear, 0)
                        clear_armed = False
                    if ctx.get(rx.diag_update):
                        updates.append(read_record(ctx, rx.diag_history[0]))

        async def testbench(ctx):
            ctx.set(rx.ack, 1)
            await drive_with_race(ctx, frame_a)
            await idle_line(ctx, rx, 2)
            await drive_with_race(ctx, frame_b)
            await ctx.tick().repeat(8)
            self.assertEqual(len(updates), 2)
            self.assertEqual(updates[0]["seq"], 0)
            self.assertEqual(updates[0]["data"], 1)
            # After the coincident clear/commit edge only frame B is observable.
            self.assertEqual(ctx.get(rx.diag_level), 1)
            head = read_record(ctx, rx.diag_history[0])
            self.assertEqual(head["seq"], 1)
            self.assertEqual(head["data"], 2)
            self.assertEqual(head["parity"], 1)
            self.assertEqual(head["frame"], 0)
            self.assertEqual(head["overflow"], 0)

        run_sim(rx, testbench)

    def test_payload_retention_can_be_disabled(self):
        rx = AsyncSerialRX(divisor=5, data_bits=8, parity="odd",
                           diag_depth=4, diag_retain_data=False)
        self.assertNotIn("data", rx.signature.diag_layout._fields)

        async def testbench(ctx):
            ctx.set(rx.ack, 1)
            snapshots = await send_frame(ctx, rx, frame_bits(0x01, Parity.ODD, parity_bit=1),
                                         5, retain_data=False)
            await ctx.tick().repeat(6)
            self.assertEqual(len(snapshots), 1)
            self.assertEqual(snapshots[0]["parity"], 1)
            self.assertEqual(snapshots[0]["frame"], 0)
            self.assertEqual(snapshots[0]["overflow"], 0)
            # The legacy byte output keeps its ordinary decoding.
            self.assertEqual(ctx.get(rx.data), 1)

        run_sim(rx, testbench)

    def test_diag_ports_propagate_through_async_serial(self):
        design = Module()
        design.submodules.dut = dut = AsyncSerial(divisor=5, parity="odd")
        captured = []

        async def testbench(ctx):
            ctx.set(dut.rx.ack, 1)
            for bit in frame_bits(0x01, Parity.ODD, parity_bit=1):
                ctx.set(dut.rx.i, bit)
                for _ in range(5):
                    await ctx.tick()
                    if ctx.get(dut.rx.diag_update):
                        record = dut.rx.diag_history[0]
                        captured.append((
                            int(ctx.get(record.seq)),
                            int(ctx.get(record.data)),
                            int(ctx.get(record.parity)),
                            int(ctx.get(record.frame)),
                            int(ctx.get(record.overflow)),
                        ))
            await ctx.tick().repeat(8)
            self.assertEqual(captured, [(0, 1, 1, 0, 0)])
            self.assertEqual(ctx.get(dut.rx.diag_level), 1)
            self.assertEqual(ctx.get(dut.rx.data), 1)
            self.assertEqual(ctx.get(dut.rx.err.parity), 1)

        sim = Simulator(design)
        sim.add_clock(1e-6)
        sim.add_testbench(testbench)
        sim.run()

    def test_diag_configuration_validation(self):
        with self.assertRaises(TypeError):
            AsyncSerialRX(divisor=10, diag_depth=0)
        with self.assertRaises(TypeError):
            AsyncSerialRX(divisor=10, diag_depth=3.0)
        with self.assertRaises(TypeError):
            AsyncSerialRX(divisor=10, diag_retain_data="yes")
        with self.assertRaises(TypeError):
            AsyncSerialRX.Signature(divisor=10, diag_depth=-1)

    def test_extended_receiver_emits_verilog(self):
        for kwargs in (
            dict(divisor=10, data_bits=8, parity="odd", diag_depth=4),
            dict(divisor=10, data_bits=7, parity="even", diag_depth=2,
                 diag_retain_data=False),
        ):
            dut = AsyncSerialRX(**kwargs)
            source = verilog.convert(dut, name="AsyncSerialRX")
            self.assertIn("module AsyncSerialRX", source)
            # The arrayed diagnostic record ports are flattened by the backend.
            self.assertIn("diag_history__0", source)
            self.assertIn("diag_clear", source)


if __name__ == "__main__":
    unittest.main()
