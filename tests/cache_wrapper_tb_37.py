from amaranth.sim import Simulator

from pycachegen.arbiter import Arbiter
from pycachegen.cache_config import ArbitrationScheme
from pycachegen.interfaces import MemoryBusSignature


def _simulate(dut, bench):
    sim = Simulator(dut)
    sim.add_clock(1e-6)
    sim.add_testbench(bench)
    sim.run()


def test_priority_cancel_high_port_and_same_cycle_low_grant():
    """The cancelled high-priority request must not occupy the grant cycle.

    Port 0 holds address 12 and port 1 holds address 39 while the backend is
    busy.  In the cycle in which port 0 is cancelled, the backend becomes
    ready and the arbiter must grant the still-valid port 1 in that same
    cycle (no cancellation bubble).
    """
    dut = Arbiter(2, MemoryBusSignature(8, 32, 4), ArbitrationScheme.PRIORITY)
    fe0, fe1 = dut.fe_0, dut.fe_1
    submitted = []

    async def bench(ctx):
        ctx.set(dut.hit_i, 0)
        ctx.set(dut.be.port_ready, 0)
        ctx.set(dut.be.read_data_valid, 0)
        ctx.set(dut.be.read_data, 0)
        ctx.set(dut.cancel_i_0, 0)
        ctx.set(dut.cancel_i_1, 0)

        # Both requests are accepted by their per-port slots while BE is busy.
        ctx.set(fe0.address, 12)
        ctx.set(fe0.write_strobe, 0)
        ctx.set(fe0.write_data, 0)
        ctx.set(fe0.request_valid, 1)
        ctx.set(fe1.address, 39)
        ctx.set(fe1.write_strobe, 0)
        ctx.set(fe1.write_data, 0)
        ctx.set(fe1.request_valid, 1)

        # The memory interface handshake is combinational before the first clock.
        assert ctx.get(fe0.port_ready) == 1
        assert ctx.get(fe1.port_ready) == 1
        await ctx.tick()

        ctx.set(fe0.request_valid, 0)
        ctx.set(fe1.request_valid, 0)
        assert ctx.get(dut.accepted_o_0) == 1
        assert ctx.get(dut.accepted_o_1) == 1
        assert ctx.get(dut.waiting_o_0) == 1
        assert ctx.get(dut.waiting_o_1) == 1
        assert ctx.get(dut.cancelable_o_0) == 1
        assert ctx.get(dut.cancelable_o_1) == 1

        # Cancel port 0 and make BE ready in the same cycle.
        ctx.set(dut.cancel_i_0, 1)
        ctx.set(dut.be.port_ready, 1)
        if ctx.get(dut.be.request_valid):
            submitted.append(ctx.get(dut.be.address))
        assert ctx.get(dut.be.request_valid) == 1
        assert ctx.get(dut.be.address) == 39

        await ctx.tick()
        ctx.set(dut.cancel_i_0, 0)
        ctx.set(dut.be.port_ready, 0)

        # Port 0's withdrawal is acknowledged and its slot is immediately free.
        assert ctx.get(dut.cancel_done_o_0) == 1
        assert ctx.get(dut.cancel_done_o_1) == 0
        assert ctx.get(dut.waiting_o_0) == 0
        assert ctx.get(dut.cancelable_o_0) == 0
        assert ctx.get(fe0.port_ready) == 1
        assert ctx.get(dut.consumed_o_0) == 0

        # Port 1 was actually submitted and is now in flight, not cancelable.
        assert ctx.get(dut.waiting_o_1) == 1
        assert ctx.get(dut.cancelable_o_1) == 0
        assert ctx.get(dut.consumed_o_1) == 0
        assert submitted == [39], submitted

        # Let the backend wait for several cycles before answering.
        for _ in range(3):
            await ctx.tick()

        # The already-submitted port-1 request completes with its own data.
        ctx.set(dut.be.read_data, 0x00000027)
        ctx.set(dut.be.read_data_valid, 1)
        ctx.set(dut.be.port_ready, 1)
        await ctx.tick()
        ctx.set(dut.be.read_data_valid, 0)
        ctx.set(dut.be.port_ready, 0)

        assert ctx.get(dut.consumed_o_1) == 1
        assert ctx.get(dut.waiting_o_1) == 0
        assert ctx.get(fe1.read_data_valid) == 1
        assert ctx.get(fe1.read_data) == 0x27

        # The cancelled port never receives a response or a consumption event.
        assert ctx.get(dut.consumed_o_0) == 0
        assert ctx.get(fe0.read_data_valid) == 0
        assert ctx.get(dut.waiting_o_0) == 0

    _simulate(dut, bench)
