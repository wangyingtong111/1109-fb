import unittest

from amaranth import Module
from amaranth.lib import memory
from amaranth.sim import Simulator

from ..arch.opcode import Instr, NOP, R0, STW
from ..gateware.core import CoreFSM, WindowReadQueue, WindowReadStatus


CANONICAL = [
    # reader id, window base (r_w), logical slot, physical address
    (1, 0, 7, 0x0007),
    (2, 1, 7, 0x000F),
    (3, 8191, 7, 0xFFFF),
]


def build_queue(values=None, depth=8, **kwargs):
    """Build a queue attached to a 64 KiB combinational window memory."""
    values = {} if values is None else dict(values)
    init = [0] * (1 << 16)
    for address, value in values.items():
        init[address] = value

    dut = WindowReadQueue(depth=depth, **kwargs)
    design = Module()
    design.submodules.dut = dut

    mem_data = memory.MemoryData(shape=16, depth=1 << 16, init=init)
    mem = memory.Memory(mem_data)
    design.submodules.mem = mem
    read_port = mem.read_port(domain="comb")
    design.d.comb += [
        read_port.addr.eq(dut.o_mem_addr),
        dut.i_mem_data.eq(read_port.data),
    ]
    return dut, design


def run_testbench(design, testbench):
    sim = Simulator(design)
    sim.add_clock(1e-6)
    sim.add_testbench(testbench)
    sim.run()


async def submit(ctx, dut, qid, base, slot, *, valid=1):
    ctx.set(dut.i_valid, valid)
    ctx.set(dut.i_id, qid)
    ctx.set(dut.i_base, base)
    ctx.set(dut.i_slot, slot)
    await ctx.tick()
    ctx.set(dut.i_valid, 0)


async def drain_one(ctx, dut):
    status = ctx.get(dut.o_status)
    if hasattr(status, "value"):
        status = status.value
    assert ctx.get(dut.o_valid), "response queue was empty"
    record = {
        "id": ctx.get(dut.o_id),
        "base": ctx.get(dut.o_base),
        "slot": ctx.get(dut.o_slot),
        "addr": ctx.get(dut.o_addr),
        "data": ctx.get(dut.o_data),
        "status": status,
        "end": ctx.get(dut.o_at_window_end),
        "level": ctx.get(dut.o_level),
    }
    ctx.set(dut.i_ready, 1)
    await ctx.tick()
    ctx.set(dut.i_ready, 0)
    return record


class WindowReadQueueAddressTestCase(unittest.TestCase):
    def test_canonical_last_slots_have_real_physical_identities(self):
        dut, design = build_queue({
            0x0007: 0x1111,
            0x000F: 0x2222,
            0xFFFF: 0x3333,
        })

        async def tb(ctx):
            ctx.set(dut.i_ready, 0)
            for qid, base, slot, _addr in CANONICAL:
                await submit(ctx, dut, qid, base, slot)

            expected_data = [0x1111, 0x2222, 0x3333]
            for index, ((qid, base, slot, addr), data) in enumerate(
                    zip(CANONICAL, expected_data)):
                record = await drain_one(ctx, dut)
                self.assertEqual(record["id"], qid)
                self.assertEqual(record["base"], base)
                self.assertEqual(record["slot"], slot)
                self.assertEqual(record["addr"], addr)
                self.assertEqual(record["data"], data)
                self.assertEqual(record["status"], WindowReadStatus.OK.value)
                self.assertEqual(record["end"], 1)
                self.assertEqual(record["level"], 3 - index)

        run_testbench(design, tb)

    def test_equal_low_bits_and_equal_data_do_not_merge_ownership(self):
        # Both last slots have low three bits = 7 and both words are equal.
        # Their full window bases and physical addresses must still differ.
        dut, design = build_queue({0x0007: 0xBEEF, 0x000F: 0xBEEF})

        async def tb(ctx):
            ctx.set(dut.i_ready, 0)
            await submit(ctx, dut, qid=10, base=0, slot=7)
            await submit(ctx, dut, qid=11, base=1, slot=7)

            first = await drain_one(ctx, dut)
            second = await drain_one(ctx, dut)
            self.assertEqual((first["id"], first["base"], first["addr"]),
                             (10, 0, 7))
            self.assertEqual((second["id"], second["base"], second["addr"]),
                             (11, 1, 15))
            self.assertEqual(first["data"], second["data"], 0xBEEF)
            self.assertNotEqual((first["base"], first["addr"]),
                                (second["base"], second["addr"]))

        run_testbench(design, tb)

    def test_legal_global_end_and_out_of_range_have_distinct_status(self):
        dut, design = build_queue({0xFFFF: 0xCAFE}, depth=4)

        async def tb(ctx):
            ctx.set(dut.i_ready, 0)
            await submit(ctx, dut, qid=1, base=8191, slot=7)
            await submit(ctx, dut, qid=2, base=0, slot=8)
            await submit(ctx, dut, qid=3, base=0, slot=255)

            end = await drain_one(ctx, dut)
            self.assertEqual(end["status"], WindowReadStatus.OK.value)
            self.assertEqual((end["base"], end["slot"], end["addr"]),
                             (8191, 7, 0xFFFF))
            self.assertEqual(end["data"], 0xCAFE)
            self.assertEqual(end["end"], 1)

            outside_eight = await drain_one(ctx, dut)
            self.assertEqual(outside_eight["status"],
                             WindowReadStatus.OUT_OF_RANGE.value)
            self.assertEqual((outside_eight["id"], outside_eight["slot"]),
                             (2, 8))

            outside_wide = await drain_one(ctx, dut)
            self.assertEqual(outside_wide["status"],
                             WindowReadStatus.OUT_OF_RANGE.value)
            self.assertEqual((outside_wide["id"], outside_wide["slot"]),
                             (3, 255))

        run_testbench(design, tb)

    def test_unmapped_configuration_does_not_read_adjacent_window(self):
        # Slot 7 is absent from this configuration's slot map, even though
        # the default Boneless geometry would make address 7 the last slot.
        dut, design = build_queue(
            {0x0007: 0x9999, 0x0000: 0x0000},
            depth=2, slot_mask=0b0111_1111)

        async def tb(ctx):
            ctx.set(dut.i_ready, 0)
            await submit(ctx, dut, qid=7, base=0, slot=7)
            record = await drain_one(ctx, dut)
            self.assertEqual(record["status"],
                             WindowReadStatus.UNMAPPED.value)
            self.assertEqual(record["id"], 7)
            self.assertEqual(record["base"], 0)
            self.assertEqual(record["slot"], 7)
            self.assertEqual(record["data"], 0)
            self.assertEqual(record["end"], 0)
            # The queue must not present the unmapped address to storage.
            self.assertEqual(ctx.get(dut.o_mem_addr), 0)

        run_testbench(design, tb)


class WindowReadQueueHandoffTestCase(unittest.TestCase):
    def test_pre_switch_query_keeps_old_window_after_base_changes(self):
        dut, design = build_queue({
            0x0007: 0x1111,
            0x000F: 0x2222,
        }, depth=4)

        async def tb(ctx):
            ctx.set(dut.i_ready, 0)

            # Admitted while window base 0 is active.
            await submit(ctx, dut, qid=1, base=0, slot=7)

            # The handoff makes base 1 active before the next admission.
            ctx.set(dut.i_base, 1)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.o_level), 1)

            # This query is admitted under the new window.
            await submit(ctx, dut, qid=2, base=1, slot=7)
            ctx.set(dut.i_base, 1)

            old = await drain_one(ctx, dut)
            new = await drain_one(ctx, dut)
            self.assertEqual((old["id"], old["base"], old["addr"], old["data"]),
                             (1, 0, 7, 0x1111))
            self.assertEqual((new["id"], new["base"], new["addr"], new["data"]),
                             (2, 1, 15, 0x2222))

        run_testbench(design, tb)

    def test_reader_pause_keeps_published_record(self):
        dut, design = build_queue({0x0007: 0x1234}, depth=2)

        async def tb(ctx):
            ctx.set(dut.i_ready, 0)
            await submit(ctx, dut, qid=42, base=0, slot=7)

            for _ in range(5):
                await ctx.tick()
                self.assertEqual(ctx.get(dut.o_valid), 1)
                self.assertEqual(ctx.get(dut.o_id), 42)
                self.assertEqual(ctx.get(dut.o_addr), 7)
                self.assertEqual(ctx.get(dut.o_data), 0x1234)

            record = await drain_one(ctx, dut)
            self.assertEqual(record["id"], 42)
            self.assertEqual(ctx.get(dut.o_valid), 0)
            self.assertEqual(ctx.get(dut.o_level), 0)

        run_testbench(design, tb)

    def test_queue_is_bounded_and_backpressures_ingress(self):
        dut, design = build_queue(depth=2)

        async def tb(ctx):
            ctx.set(dut.i_ready, 0)
            await submit(ctx, dut, qid=1, base=0, slot=0)
            await submit(ctx, dut, qid=2, base=0, slot=1)
            self.assertEqual(ctx.get(dut.o_level), 2)
            self.assertEqual(ctx.get(dut.o_ready), 0)

            # A third query cannot overwrite or evict the two retained records.
            ctx.set(dut.i_valid, 1)
            ctx.set(dut.i_id, 3)
            ctx.set(dut.i_base, 1)
            ctx.set(dut.i_slot, 7)
            await ctx.tick()
            self.assertEqual(ctx.get(dut.o_level), 2)
            self.assertEqual(ctx.get(dut.o_accepted), 2)

            # Drain the oldest record, then admit a replacement while the
            # reader is otherwise paused.  Occupancy never exceeds depth two.
            oldest = await drain_one(ctx, dut)
            self.assertEqual(oldest["id"], 1)
            await submit(ctx, dut, qid=3, base=1, slot=7)
            self.assertEqual(ctx.get(dut.o_level), 2)
            self.assertEqual(ctx.get(dut.o_accepted), 3)

            second = await drain_one(ctx, dut)
            third = await drain_one(ctx, dut)
            self.assertEqual([second["id"], third["id"]], [2, 3])
            self.assertEqual(ctx.get(dut.o_valid), 0)
            self.assertEqual(ctx.get(dut.o_level), 0)

        run_testbench(design, tb)

    def test_flush_evicts_waiting_queries_without_later_window_reply(self):
        dut, design = build_queue({0xFFFF: 0x7777}, depth=4)

        async def tb(ctx):
            ctx.set(dut.i_ready, 0)
            await submit(ctx, dut, qid=1, base=0, slot=7)
            await submit(ctx, dut, qid=2, base=1, slot=7)
            self.assertEqual(ctx.get(dut.o_level), 2)

            ctx.set(dut.i_flush, 1)
            await ctx.tick()
            ctx.set(dut.i_flush, 0)
            self.assertEqual(ctx.get(dut.o_valid), 0)
            self.assertEqual(ctx.get(dut.o_level), 0)
            self.assertEqual(ctx.get(dut.o_evicted), 2)

            # A query admitted after the flush belongs to the current window
            # and receives a normal trace response.
            await submit(ctx, dut, qid=9, base=8191, slot=7)
            record = await drain_one(ctx, dut)
            self.assertEqual(record["id"], 9)
            self.assertEqual(record["base"], 8191)
            self.assertEqual(record["addr"], 0xFFFF)
            self.assertEqual(record["data"], 0x7777)
            self.assertEqual(record["status"], WindowReadStatus.OK.value)

        run_testbench(design, tb)

    def test_evicted_old_query_keeps_identity_and_gets_evicted_status(self):
        dut, design = build_queue({
            0x0007: 0x1111,
            0x000F: 0x2222,
        }, depth=4)

        async def tb(ctx):
            ctx.set(dut.i_ready, 0)
            await submit(ctx, dut, qid=1, base=0, slot=7)
            await submit(ctx, dut, qid=2, base=1, slot=7)

            # Evict only the query admitted under the old window.
            ctx.set(dut.i_evict_valid, 1)
            ctx.set(dut.i_evict_id, 1)
            await ctx.tick()
            ctx.set(dut.i_evict_valid, 0)
            self.assertEqual(ctx.get(dut.o_evicted), 1)

            old = await drain_one(ctx, dut)
            self.assertEqual(old["status"], WindowReadStatus.EVICTED.value)
            self.assertEqual((old["id"], old["base"], old["addr"]),
                             (1, 0, 7))
            self.assertEqual(old["data"], 0)

            new = await drain_one(ctx, dut)
            self.assertEqual(new["status"], WindowReadStatus.OK.value)
            self.assertEqual((new["id"], new["base"], new["addr"],
                              new["data"]),
                             (2, 1, 15, 0x2222))

        run_testbench(design, tb)

    def test_continuous_queries_keep_one_response_per_cycle_order(self):
        values = {addr: 0x1000 + addr for addr in range(8)}
        dut, design = build_queue(values, depth=8)

        async def tb(ctx):
            ctx.set(dut.i_ready, 1)
            seen = []
            for qid in range(8):
                await submit(ctx, dut, qid=qid, base=0, slot=qid)
                # With ready asserted, the record admitted on the previous edge
                # is popped and the just-admitted record is at the output.
                seen.append((ctx.get(dut.o_id), ctx.get(dut.o_addr),
                             ctx.get(dut.o_data)))
            self.assertEqual(seen, [
                (qid, qid, 0x1000 + qid) for qid in range(8)
            ])

        run_testbench(design, tb)


class CoreWindowObservationIntegrationTestCase(unittest.TestCase):
    def test_core_debug_port_uses_same_memory_and_current_r_w(self):
        nop = Instr.assemble([NOP(0)])[0]
        init = [nop] * (1 << 16)
        init[0x0007] = 0x1111
        init[0x000F] = 0x2222
        init[0xFFFF] = 0x3333
        mem_data = memory.MemoryData(shape=16, depth=1 << 16, init=init)
        dut = CoreFSM(reset_pc=0, reset_w=0xFFFF, mem_data=mem_data,
                     window_queue_depth=8)

        async def tb(ctx):
            ctx.set(dut.i_win_rsp_ready, 0)
            for qid, base, _slot, addr in CANONICAL:
                ctx.set(dut.r_w, base)
                ctx.set(dut.i_win_req, 1)
                ctx.set(dut.i_win_id, qid)
                ctx.set(dut.i_win_slot, 7)
                await ctx.tick()
                ctx.set(dut.i_win_req, 0)

            expected = [
                (1, 0, 7, 0x0007, 0x1111),
                (2, 1, 7, 0x000F, 0x2222),
                (3, 8191, 7, 0xFFFF, 0x3333),
            ]
            for qid, base, slot, addr, data in expected:
                self.assertEqual(ctx.get(dut.o_win_rsp_valid), 1)
                self.assertEqual(ctx.get(dut.o_win_rsp_id), qid)
                self.assertEqual(ctx.get(dut.o_win_rsp_base), base)
                self.assertEqual(ctx.get(dut.o_win_rsp_slot), slot)
                self.assertEqual(ctx.get(dut.o_win_rsp_addr), addr)
                self.assertEqual(ctx.get(dut.o_win_rsp_data), data)
                status = ctx.get(dut.o_win_rsp_status)
                if hasattr(status, "value"):
                    status = status.value
                self.assertEqual(status, WindowReadStatus.OK.value)
                self.assertEqual(ctx.get(dut.o_win_rsp_end), 1)
                ctx.set(dut.i_win_rsp_ready, 1)
                await ctx.tick()
                ctx.set(dut.i_win_rsp_ready, 0)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(tb)
        sim.run()

    def test_actual_stw_handoff_snapshots_queries_to_real_windows(self):
        nop = Instr.assemble([NOP(0)])[0]
        stw = Instr.assemble([STW(R0)])[0]
        words = [0] * 32

        # Initial window base W=0: R0 points at physical window base 0x10,
        # and R7 (logical slot 7) contains the old window's boundary word.
        words[0] = 0x0010
        words[7] = 0x1111
        words[8] = stw  # reset_pc=8, matching the core test memory layout
        for address in range(9, 32):
            if address != 23:
                words[address] = nop
        # New window base r_w=2 -> W=0x10; its last slot is physical 23.
        words[23] = 0x2222

        mem_data = memory.MemoryData(shape=16, depth=32, init=words)
        dut = CoreFSM(reset_pc=8, reset_w=0, mem_data=mem_data,
                     window_queue_depth=4)

        async def tb(ctx):
            ctx.set(dut.i_win_rsp_ready, 0)

            # Admit the old-window read before STW changes r_w.
            ctx.set(dut.i_win_id, 1)
            ctx.set(dut.i_win_slot, 7)
            ctx.set(dut.i_win_req, 1)
            await ctx.tick()
            ctx.set(dut.i_win_req, 0)
            self.assertEqual(ctx.get(dut.o_win_rsp_base), 0)

            # Wait for the ordinary STW instruction to update the window
            # register (the existing two-cycle window instruction timing is
            # untouched).
            switched = False
            for _ in range(50):
                if ctx.get(dut.r_w) == 2:
                    switched = True
                    break
                await ctx.tick()
            self.assertTrue(switched, "STW did not switch r_w to 2")

            # A query admitted after the handoff uses the new physical window.
            ctx.set(dut.i_win_id, 2)
            ctx.set(dut.i_win_slot, 7)
            ctx.set(dut.i_win_req, 1)
            await ctx.tick()
            ctx.set(dut.i_win_req, 0)

            self.assertEqual(ctx.get(dut.o_win_rsp_valid), 1)
            self.assertEqual(ctx.get(dut.o_win_rsp_id), 1)
            self.assertEqual(ctx.get(dut.o_win_rsp_base), 0)
            self.assertEqual(ctx.get(dut.o_win_rsp_addr), 7)
            self.assertEqual(ctx.get(dut.o_win_rsp_data), 0x1111)
            ctx.set(dut.i_win_rsp_ready, 1)
            await ctx.tick()
            ctx.set(dut.i_win_rsp_ready, 0)

            self.assertEqual(ctx.get(dut.o_win_rsp_valid), 1)
            self.assertEqual(ctx.get(dut.o_win_rsp_id), 2)
            self.assertEqual(ctx.get(dut.o_win_rsp_base), 2)
            self.assertEqual(ctx.get(dut.o_win_rsp_addr), 23)
            self.assertEqual(ctx.get(dut.o_win_rsp_data), 0x2222)
            status = ctx.get(dut.o_win_rsp_status)
            if hasattr(status, "value"):
                status = status.value
            self.assertEqual(status, WindowReadStatus.OK.value)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(tb)
        sim.run()

    def test_core_without_embedded_memory_uses_external_window_data(self):
        dut = CoreFSM(reset_w=0, window_queue_depth=2)

        async def tb(ctx):
            ctx.set(dut.i_win_rsp_ready, 0)
            ctx.set(dut.i_win_mem_data, 0x5678)
            ctx.set(dut.r_w, 0)
            ctx.set(dut.i_win_id, 5)
            ctx.set(dut.i_win_slot, 7)
            ctx.set(dut.i_win_req, 1)
            await ctx.tick()
            ctx.set(dut.i_win_req, 0)

            self.assertEqual(ctx.get(dut.o_win_rsp_valid), 1)
            self.assertEqual(ctx.get(dut.o_win_rsp_id), 5)
            self.assertEqual(ctx.get(dut.o_win_rsp_base), 0)
            self.assertEqual(ctx.get(dut.o_win_rsp_addr), 7)
            self.assertEqual(ctx.get(dut.o_win_rsp_data), 0x5678)
            status = ctx.get(dut.o_win_rsp_status)
            if hasattr(status, "value"):
                status = status.value
            self.assertEqual(status, WindowReadStatus.OK.value)

        sim = Simulator(dut)
        sim.add_clock(1e-6)
        sim.add_testbench(tb)
        sim.run()


if __name__ == "__main__":
    unittest.main()
