from amaranth.sim import Simulator

from pycachegen import (
    ArbitrationScheme,
    CacheConfig,
    CacheWrapper,
    DelayConfig,
    ReplacementPolicies,
    WritePolicies,
)


# Testbench for testing that the hit_o signals of a multi port CacheWrapper
# report the hit/miss information of each port's own request and keep it
# until the port sends its next request
def test():
    dut = CacheWrapper(
        num_ports=2,
        arbitration_scheme=ArbitrationScheme.ROUND_ROBIN,
        byte_size=8,
        address_width=8,
        delay_config=DelayConfig(read_delay=4, write_delay=7),
        cache_configs=[
            CacheConfig(
                data_width=16,
                num_ways=2,
                num_sets=2,
                replacement_policy=ReplacementPolicies.LRU,
                write_policy=WritePolicies.WRITE_BACK,
                write_allocate=True,
                block_size=1,
            ),
        ],
        main_memory_data_width=32,
    )

    async def read(ctx, port, address, hit_expected):
        fe = getattr(dut, f"fe_{port}")
        ctx.set(fe.address, address)
        ctx.set(fe.write_strobe, 0)
        ctx.set(fe.request_valid, 1)
        await ctx.tick()
        ctx.set(fe.request_valid, 0)
        while not ctx.get(fe.read_data_valid):
            await ctx.tick()
        assert ctx.get(getattr(dut, f"hit_o_{port}")) == hit_expected
        while not ctx.get(fe.port_ready):
            await ctx.tick()
        # the hit information must still be there after the port is ready again
        assert ctx.get(getattr(dut, f"hit_o_{port}")) == hit_expected

    async def bench(ctx):
        # read from port 0 -> miss
        await read(ctx, 0, 0, 0)
        # read the same address from port 1 -> hit
        await read(ctx, 1, 0, 1)
        # port 0 must still report the miss of its own request
        assert ctx.get(dut.hit_o_0) == 0
        # read another address from port 1 -> miss
        await read(ctx, 1, 4, 0)
        # port 0 must still report the miss of its own request
        assert ctx.get(dut.hit_o_0) == 0
        # read the first address from port 0 again -> hit
        await read(ctx, 0, 0, 1)
        # port 1 must still report the miss of its own request
        assert ctx.get(dut.hit_o_1) == 0

    sim = Simulator(dut)
    sim.add_clock(1e-6)
    sim.add_testbench(bench)
    sim.run()
