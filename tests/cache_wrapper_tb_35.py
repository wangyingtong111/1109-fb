from pycachegen import CacheWrapper, DelayConfig

from .tb_utils import CacheWrapperBenchHelper, run_bench


# Testbench for delay unit burst mode across burst block boundaries.
# A burst has to keep using the burst timing when sequential accesses cross an aligned burst block boundary while the
# within-block wrap (used by the cache's critical word first block refills) and the restart on non-sequential accesses
# keep working as before.
def test():
    dut = CacheWrapper(
        num_ports=1,
        byte_size=4,
        address_width=8,
        delay_config=DelayConfig(
            read_delay=9,
            write_delay=14,
            burst_block_size=4,
            burst_read_delay=3,
            burst_write_delay=5,
        ),
        cache_configs=[],
        main_memory_data_width=16,
    )

    helper = CacheWrapperBenchHelper(dut)

    async def bench(ctx):
        # linearly burst across a burst block boundary (3 -> 4) and straight through the next block
        await helper.read(ctx, 3, 0x0000, False)
        await helper.read(ctx, 4, 0x0000, False)
        await helper.read(ctx, 5, 0x0000, False)
        await helper.read(ctx, 6, 0x0000, False)
        await helper.read(ctx, 7, 0x0000, False)

        # a non-sequential access has to end the burst and start a new one
        await helper.read(ctx, 0, 0x0000, False)

        # the within-block wrap of a critical word first block refill still has to use the burst timing
        await helper.read(ctx, 10, 0x0000, False)
        await helper.read(ctx, 11, 0x0000, False)
        await helper.read(ctx, 8, 0x0000, False)
        await helper.read(ctx, 9, 0x0000, False)

        # writes also keep bursting across a burst block boundary
        await helper.write(ctx, 15, 0x100F, False)
        await helper.write(ctx, 16, 0x1010, False)
        await helper.write(ctx, 17, 0x1011, False)

    run_bench(dut=dut, bench=bench)
