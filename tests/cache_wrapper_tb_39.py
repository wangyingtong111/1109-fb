from amaranth.sim import Simulator

from pycachegen import ArbitrationScheme, CacheWrapper


def test_cache_wrapper_forwards_arbiter_cancellation_lifecycle():
    # No cache/main memory is generated: dut.be is the directly driven backend
    # stub, while the two FE ports and all lifecycle signals pass through
    # CacheWrapper to its Arbiter.
    dut = CacheWrapper(
        address_width=8,
        cache_configs=[],
        main_memory_data_width=16,
        create_main_memory=False,
        num_ports=2,
        arbitration_scheme=ArbitrationScheme.PRIORITY,
        byte_size=8,
    )
    submitted = []

    async def bench(ctx):
        ctx.set(dut.be.port_ready, 0)
        ctx.set(dut.be.read_data_valid, 0)
        ctx.set(dut.be.read_data, 0)
        ctx.set(dut.cancel_i_0, 0)
        ctx.set(dut.cancel_i_1, 0)

        for port, address in ((dut.fe_0, 12), (dut.fe_1, 39)):
            ctx.set(port.address, address)
            ctx.set(port.write_strobe, 0)
            ctx.set(port.write_data, 0)
            ctx.set(port.request_valid, 1)

        assert ctx.get(dut.fe_0.port_ready) == 1
        assert ctx.get(dut.fe_1.port_ready) == 1
        await ctx.tick()

        ctx.set(dut.fe_0.request_valid, 0)
        ctx.set(dut.fe_1.request_valid, 0)
        assert ctx.get(dut.accepted_o_0) == 1
        assert ctx.get(dut.accepted_o_1) == 1
        assert ctx.get(dut.cancelable_o_0) == 1
        assert ctx.get(dut.cancelable_o_1) == 1

        # Cancel the high-priority port 0 while the backend becomes ready.
        # Port 1 must be granted in this same cycle through CacheWrapper.
        ctx.set(dut.cancel_i_0, 1)
        ctx.set(dut.be.port_ready, 1)
        assert ctx.get(dut.be.request_valid) == 1
        assert ctx.get(dut.be.address) == 39
        submitted.append(ctx.get(dut.be.address))
        await ctx.tick()

        ctx.set(dut.cancel_i_0, 0)
        ctx.set(dut.be.port_ready, 0)
        assert ctx.get(dut.cancel_done_o_0) == 1
        assert ctx.get(dut.cancel_done_o_1) == 0
        assert ctx.get(dut.waiting_o_0) == 0
        assert ctx.get(dut.cancelable_o_0) == 0
        assert ctx.get(dut.fe_0.port_ready) == 1
        assert ctx.get(dut.waiting_o_1) == 1
        assert ctx.get(dut.cancelable_o_1) == 0
        assert submitted == [39]

        for _ in range(2):
            await ctx.tick()

        ctx.set(dut.be.read_data, 0x0039)
        ctx.set(dut.be.read_data_valid, 1)
        ctx.set(dut.be.port_ready, 1)
        await ctx.tick()
        ctx.set(dut.be.read_data_valid, 0)
        ctx.set(dut.be.port_ready, 0)

        assert ctx.get(dut.consumed_o_1) == 1
        assert ctx.get(dut.waiting_o_1) == 0
        assert ctx.get(dut.fe_1.read_data_valid) == 1
        assert ctx.get(dut.fe_1.read_data) == 0x39
        assert ctx.get(dut.consumed_o_0) == 0
        assert ctx.get(dut.fe_0.read_data_valid) == 0

    sim = Simulator(dut)
    sim.add_clock(1e-6)
    sim.add_testbench(bench)
    sim.run()
