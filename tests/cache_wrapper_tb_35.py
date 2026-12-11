from pycachegen.arbiter import Arbiter
from pycachegen.cache_config import ArbitrationScheme
from pycachegen.interfaces import MemoryBusSignature

from .tb_utils import run_bench


# Testbench for the request life cycle of the arbiter.
# It checks that
# - an accepted request is kept even if the frontend drops request_valid,
# - a request that has not been handed to the backend can be withdrawn,
# - a withdrawn request is never submitted to the backend,
# - withdrawing a request frees its slot without an extra idle cycle,
# - a withdrawn request never produces a response.
def test():
    dut = Arbiter(2, MemoryBusSignature(8, 16, 2), ArbitrationScheme.PRIORITY)
    fe_0, fe_1 = dut.fe_0, dut.fe_1

    async def bench(ctx):
        ctx.set(dut.cancel_i_0, 0)
        ctx.set(dut.cancel_i_1, 0)
        ctx.set(dut.be.port_ready, 0)
        ctx.set(dut.be.read_data_valid, 0)

        # The backend is busy, so both requests are accepted into their input buffers.
        for port, address in ((fe_0, 12), (fe_1, 39)):
            ctx.set(port.address, address)
            ctx.set(port.write_strobe, 0)
            ctx.set(port.request_valid, 1)
        await ctx.tick()

        # The requests were accepted and stay valid even though the frontends drop them.
        ctx.set(fe_0.request_valid, 0)
        ctx.set(fe_1.request_valid, 0)
        assert ctx.get(dut.accepted_o_0)
        assert ctx.get(dut.accepted_o_1)
        assert ctx.get(dut.waiting_o_0)
        assert ctx.get(dut.waiting_o_1)
        assert ctx.get(dut.cancelable_o_0)
        assert ctx.get(dut.cancelable_o_1)

        # Withdraw the request of port 1 before it reaches the backend.
        ctx.set(dut.cancel_i_1, 1)
        await ctx.tick()
        ctx.set(dut.cancel_i_1, 0)
        assert ctx.get(dut.cancel_done_o_1)
        assert not ctx.get(dut.consumed_o_1)
        assert not ctx.get(dut.waiting_o_1)
        assert not ctx.get(dut.cancelable_o_1)
        # Cancelling must not insert an idle cycle: the slot is free right away.
        assert ctx.get(fe_1.port_ready)
        # The request of port 0 is unaffected.
        assert ctx.get(dut.waiting_o_0)
        assert ctx.get(dut.cancelable_o_0)

        # The backend only ever receives the still valid request of port 0 and never the
        # withdrawn request of port 1.
        submitted = []
        for _ in range(6):
            ctx.set(dut.be.port_ready, 1)
            ctx.set(dut.be.read_data, 0x1111)
            ctx.set(dut.be.read_data_valid, 1)
            # sample the combinational handshake before advancing the clock
            if ctx.get(dut.be.request_valid):
                submitted.append(ctx.get(dut.be.address))
            await ctx.tick()
            ctx.set(dut.be.port_ready, 0)
            ctx.set(dut.be.read_data_valid, 0)
            await ctx.tick()
        assert submitted == [12], submitted

        # The withdrawn request never produces a response for port 1 and port 0's request was
        # consumed exactly once.
        assert not ctx.get(dut.consumed_o_1)
        assert not ctx.get(dut.consumed_o_0)
        assert not ctx.get(fe_1.read_data_valid)
        assert not ctx.get(dut.waiting_o_0)
        assert not ctx.get(dut.waiting_o_1)

    run_bench(dut=dut, bench=bench)
