from amaranth.sim import Simulator

from pycachegen.arbiter import Arbiter
from pycachegen.cache_config import ArbitrationScheme
from pycachegen.interfaces import MemoryBusSignature


def _run(dut, bench):
    sim = Simulator(dut)
    sim.add_clock(1e-6)
    sim.add_testbench(bench)
    sim.run()


def test_round_robin_cancel_falls_back_to_remaining_port():
    dut = Arbiter(2, MemoryBusSignature(8, 32, 4), ArbitrationScheme.ROUND_ROBIN)
    fe0, fe1 = dut.fe_0, dut.fe_1
    submitted = []

    async def bench(ctx):
        ctx.set(dut.hit_i, 1)
        ctx.set(dut.be.port_ready, 0)
        ctx.set(dut.be.read_data_valid, 0)
        ctx.set(dut.cancel_i_0, 0)
        ctx.set(dut.cancel_i_1, 0)

        for port, address in ((fe0, 12), (fe1, 39)):
            ctx.set(port.address, address)
            ctx.set(port.write_strobe, 0)
            ctx.set(port.write_data, 0)
            ctx.set(port.request_valid, 1)
        await ctx.tick()
        ctx.set(fe0.request_valid, 0)
        ctx.set(fe1.request_valid, 0)

        # With previous grant index zero, round robin normally masks port 0 and
        # selects port 1.  Cancelling port 1 must remove it and the fallback
        # priority encoding must accurately select the still-valid port 0.
        ctx.set(dut.cancel_i_1, 1)
        ctx.set(dut.be.port_ready, 1)
        assert ctx.get(dut.be.request_valid) == 1
        assert ctx.get(dut.be.address) == 12
        submitted.append(ctx.get(dut.be.address))
        await ctx.tick()

        ctx.set(dut.cancel_i_1, 0)
        ctx.set(dut.be.port_ready, 0)
        assert ctx.get(dut.cancel_done_o_1) == 1
        assert ctx.get(dut.waiting_o_1) == 0
        assert ctx.get(fe1.port_ready) == 1
        assert ctx.get(dut.waiting_o_0) == 1
        assert ctx.get(dut.cancelable_o_0) == 0
        assert submitted == [12]

        for _ in range(2):
            await ctx.tick()

        ctx.set(dut.be.read_data, 0x0C0C)
        ctx.set(dut.be.read_data_valid, 1)
        ctx.set(dut.be.port_ready, 1)
        await ctx.tick()
        ctx.set(dut.be.read_data_valid, 0)
        ctx.set(dut.be.port_ready, 0)

        assert ctx.get(dut.consumed_o_0) == 1
        assert ctx.get(fe0.read_data_valid) == 1
        assert ctx.get(fe0.read_data) == 0x0C0C
        assert ctx.get(dut.waiting_o_0) == 0

    _run(dut, bench)


def test_single_port_back_to_back_keeps_one_request_per_cycle():
    dut = Arbiter(1, MemoryBusSignature(8, 32, 4), ArbitrationScheme.PRIORITY)
    submitted = []
    counts = {"accepted": 0, "consumed": 0, "cancel_done": 0}

    async def bench(ctx):
        ctx.set(dut.hit_i, 0)
        ctx.set(dut.be.port_ready, 1)
        ctx.set(dut.be.read_data_valid, 1)
        ctx.set(dut.be.read_data, 0x5A5A)
        ctx.set(dut.cancel_i_0, 0)
        ctx.set(dut.fe_0.write_strobe, 0)

        for address in range(10, 18):
            ctx.set(dut.fe_0.address, address)
            ctx.set(dut.fe_0.request_valid, 1)
            if ctx.get(dut.be.request_valid) and ctx.get(dut.be.port_ready):
                submitted.append(ctx.get(dut.be.address))
            await ctx.tick()
            counts["accepted"] += ctx.get(dut.accepted_o_0)
            counts["consumed"] += ctx.get(dut.consumed_o_0)
            counts["cancel_done"] += ctx.get(dut.cancel_done_o_0)

        ctx.set(dut.fe_0.request_valid, 0)
        await ctx.tick()
        counts["consumed"] += ctx.get(dut.consumed_o_0)
        counts["cancel_done"] += ctx.get(dut.cancel_done_o_0)

    _run(dut, bench)
    assert submitted == list(range(10, 18)), submitted
    assert counts == {"accepted": 8, "consumed": 8, "cancel_done": 0}, counts


def test_cancel_buffered_port_while_another_request_is_in_flight():
    dut = Arbiter(3, MemoryBusSignature(8, 16, 2), ArbitrationScheme.PRIORITY)

    async def bench(ctx):
        ctx.set(dut.hit_i, 0)
        ctx.set(dut.be.read_data_valid, 0)
        ctx.set(dut.be.read_data, 0)
        for i in range(3):
            ctx.set(getattr(dut, f"cancel_i_{i}"), 0)

        # Port 0 is accepted and submitted immediately because the backend is ready.
        ctx.set(dut.be.port_ready, 1)
        ctx.set(dut.fe_0.address, 10)
        ctx.set(dut.fe_0.write_strobe, 0)
        ctx.set(dut.fe_0.request_valid, 1)
        assert ctx.get(dut.be.address) == 10
        assert ctx.get(dut.be.request_valid) == 1
        await ctx.tick()
        ctx.set(dut.fe_0.request_valid, 0)
        ctx.set(dut.be.port_ready, 0)
        assert ctx.get(dut.waiting_o_0) == 1
        assert ctx.get(dut.cancelable_o_0) == 0

        # Ports 1 and 2 are buffered while port 0 is in flight and BE is busy.
        for i, address in ((1, 20), (2, 30)):
            fe = getattr(dut, f"fe_{i}")
            ctx.set(fe.address, address)
            ctx.set(fe.write_strobe, 0)
            ctx.set(fe.request_valid, 1)
        await ctx.tick()
        ctx.set(dut.fe_1.request_valid, 0)
        ctx.set(dut.fe_2.request_valid, 0)
        assert ctx.get(dut.cancelable_o_1) == 1
        assert ctx.get(dut.cancelable_o_2) == 1

        # Cancel only port 1; the in-flight port 0 and buffered port 2 stay intact.
        ctx.set(dut.cancel_i_1, 1)
        await ctx.tick()
        ctx.set(dut.cancel_i_1, 0)
        assert ctx.get(dut.cancel_done_o_1) == 1
        assert ctx.get(dut.waiting_o_1) == 0
        assert ctx.get(dut.cancelable_o_1) == 0
        assert ctx.get(dut.fe_1.port_ready) == 1
        assert ctx.get(dut.waiting_o_0) == 1
        assert ctx.get(dut.consumed_o_0) == 0
        assert ctx.get(dut.waiting_o_2) == 1
        assert ctx.get(dut.cancelable_o_2) == 1

        # Completing port 0 and granting port 2 happen in the same cycle.
        ctx.set(dut.be.read_data, 0x0A)
        ctx.set(dut.be.read_data_valid, 1)
        ctx.set(dut.be.port_ready, 1)
        assert ctx.get(dut.be.request_valid) == 1
        assert ctx.get(dut.be.address) == 30
        await ctx.tick()
        ctx.set(dut.be.read_data_valid, 0)
        ctx.set(dut.be.port_ready, 0)
        assert ctx.get(dut.consumed_o_0) == 1
        assert ctx.get(dut.fe_0.read_data_valid) == 1
        assert ctx.get(dut.fe_0.read_data) == 0x0A
        assert ctx.get(dut.waiting_o_0) == 0
        assert ctx.get(dut.waiting_o_2) == 1
        assert ctx.get(dut.cancelable_o_2) == 0

        for _ in range(2):
            await ctx.tick()
        ctx.set(dut.be.read_data, 0x1E)
        ctx.set(dut.be.read_data_valid, 1)
        ctx.set(dut.be.port_ready, 1)
        await ctx.tick()
        assert ctx.get(dut.consumed_o_2) == 1
        assert ctx.get(dut.fe_2.read_data_valid) == 1
        assert ctx.get(dut.fe_2.read_data) == 0x1E
        assert ctx.get(dut.waiting_o_2) == 0

    _run(dut, bench)
