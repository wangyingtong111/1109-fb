from pycachegen.arbiter import Arbiter
from pycachegen.cache_config import ArbitrationScheme
from pycachegen.interfaces import MemoryBusSignature

from .tb_utils import run_bench


# Testbench for the arbiter: a request that was already handed to the backend cannot be
# withdrawn and the response of an earlier request is never reported as the result of a
# later request.
def test():
    dut = Arbiter(1, MemoryBusSignature(8, 16, 2), ArbitrationScheme.PRIORITY)
    fe = dut.fe_0

    async def bench(ctx):
        ctx.set(dut.cancel_i_0, 0)
        ctx.set(dut.be.port_ready, 0)
        ctx.set(dut.be.read_data_valid, 0)

        # A request is accepted and handed to the backend because it is ready.
        ctx.set(fe.address, 12)
        ctx.set(fe.write_strobe, 0)
        ctx.set(fe.request_valid, 1)
        await ctx.tick()
        ctx.set(fe.request_valid, 0)
        ctx.set(dut.be.port_ready, 1)
        await ctx.tick()
        # The backend is now busy processing the request.
        ctx.set(dut.be.port_ready, 0)

        # The request is in flight: it can no longer be withdrawn and a cancellation does
        # not produce a withdrawal acknowledgement.
        assert not ctx.get(dut.cancelable_o_0)
        assert ctx.get(dut.waiting_o_0)
        ctx.set(dut.cancel_i_0, 1)
        await ctx.tick()
        ctx.set(dut.cancel_i_0, 0)
        assert not ctx.get(dut.cancel_done_o_0)
        assert ctx.get(dut.waiting_o_0)

        # The backend completes the request: it asserts port_ready and read_data_valid
        # together, exactly like the cache does for a read.
        ctx.set(dut.be.read_data, 0xABCD)
        ctx.set(dut.be.read_data_valid, 1)
        ctx.set(dut.be.port_ready, 1)
        await ctx.tick()
        ctx.set(dut.be.read_data_valid, 0)
        ctx.set(dut.be.port_ready, 0)
        assert ctx.get(dut.consumed_o_0)
        assert not ctx.get(dut.waiting_o_0)
        assert ctx.get(fe.read_data_valid)
        assert ctx.get(fe.read_data) == 0xABCD

        # A new request with the same address must not inherit the data of the old one.
        ctx.set(fe.address, 12)
        ctx.set(fe.write_strobe, 0)
        ctx.set(fe.request_valid, 1)
        await ctx.tick()
        ctx.set(fe.request_valid, 0)
        assert not ctx.get(fe.read_data_valid)

        # The backend answers the new request with different data after a while.
        ctx.set(dut.be.port_ready, 1)
        await ctx.tick()
        ctx.set(dut.be.port_ready, 0)
        await ctx.tick()
        ctx.set(dut.be.read_data, 0x1234)
        ctx.set(dut.be.read_data_valid, 1)
        ctx.set(dut.be.port_ready, 1)
        await ctx.tick()
        ctx.set(dut.be.read_data_valid, 0)
        ctx.set(dut.be.port_ready, 0)
        assert ctx.get(fe.read_data_valid)
        assert ctx.get(fe.read_data) == 0x1234

    run_bench(dut=dut, bench=bench)
