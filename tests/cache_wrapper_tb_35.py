from pycachegen import (
    CacheConfig,
    CacheWrapper,
    DelayConfig,
    ReplacementPolicies,
    WritePolicies,
)

from .tb_utils import CacheWrapperBenchHelper, run_bench


# Testbench for the write no-allocate policy.
#
# It verifies that:
#   * a write miss never allocates (the unfinished/unrelated line must not turn into a hit),
#   * a read of a not-allocated address misses first and then returns the real main memory value,
#   * a partial (byte) write to an already cached line only changes the selected bytes while the
#     unselected bytes keep their previously cached contents, both locally and in main memory,
#   * a previously cached address with low-order bits close to a write-miss address stays a hit,
#   * full tags (and not just the index/low-order bits) decide about a hit,
#   * an explicitly written zero value is distinguishable from a valid line holding zero,
#   * hits and write-no-allocate misses keep their one-cycle throughput.
def test_write_through_no_allocate():
    dut = CacheWrapper(
        num_ports=1,
        byte_size=8,
        address_width=8,
        delay_config=DelayConfig(read_delay=9, write_delay=14),
        cache_configs=[
            CacheConfig(
                data_width=32,
                num_ways=2,
                num_sets=4,
                replacement_policy=ReplacementPolicies.FIFO,
                write_policy=WritePolicies.WRITE_THROUGH,
                write_allocate=False,
                block_size=1,
            )
        ],
        main_memory_data_width=32,
    )

    helper = CacheWrapperBenchHelper(dut)

    # word addresses (no byte offset bits); index = address[2:3], tag = address[4:7]
    # the groups below use distinct sets so that allocations in one group cannot evict
    # the lines that another group relies on.
    async def bench(ctx):
        # =====================================================================
        # Group 1 (set 0): write no-allocate miss isolation and partial writes
        # addresses 0 and 16 share index 0 but have a different tag and fill the
        # two ways of set 0.
        # =====================================================================
        cached_addr = 0
        alias_addr = 16
        # ---- prepare a known pattern in main memory without touching the cache ----
        ctx.set(dut.main_memory.data_memory.data[cached_addr], 0xAABBCCDD)
        ctx.set(dut.main_memory.data_memory.data[alias_addr], 0x11223344)
        await ctx.tick()

        # ---- bring an address into the cache by reading it ----
        await helper.read(ctx, cached_addr, 0xAABBCCDD, False)
        # the previously read address now hits
        await helper.read(ctx, cached_addr, 0xAABBCCDD, True)

        # ---- a write miss with write no-allocate must only update main memory ----
        # the address has low-order bits close to the cached one but a different tag,
        # so it must not allocate and must not disturb the already cached line
        await helper.write(ctx, alias_addr, 0x55667788, False)
        # the previously cached address is still a hit with its unchanged contents
        await helper.read(ctx, cached_addr, 0xAABBCCDD, True)
        # the freshly written address is not cached: reading it misses first and then
        # returns the real main memory value; this read allocates the second way of set 0
        await helper.read(ctx, alias_addr, 0x55667788, False)
        # only now the line is present in the cache
        await helper.read(ctx, alias_addr, 0x55667788, True)

        # ---- partial byte write to an already cached line ----
        # strobe 0b0010 only selects byte 1: only that byte may change, both the local
        # hit data and main memory must keep the unselected bytes from the old copy
        await helper.write(ctx, cached_addr, 0x00009900, True, 0b0010)
        # selected byte 1 becomes 0x99, the other bytes stay 0xAA/0xCC/0xDD
        await helper.read(ctx, cached_addr, 0xAABB99DD, True)
        # strobe 0b1000 only selects byte 3
        await helper.write(ctx, cached_addr, 0x77000000, True, 0b1000)
        await helper.read(ctx, cached_addr, 0x77BB99DD, True)
        # two more byte writes combined through main memory
        await helper.write(ctx, cached_addr, 0x00000066, True, 0b0001)
        await helper.write(ctx, cached_addr, 0x00CC0000, True, 0b0100)
        await helper.read(ctx, cached_addr, 0x77CC9966, True)

        # let the delayed write-through requests settle in main memory
        await ctx.tick().repeat(20)
        # main memory has the merged value: every byte not selected by a strobe is untouched
        assert ctx.get(dut.main_memory.data_memory.data[cached_addr]) == 0x77CC9966

        # ---- an explicitly written zero still hits and reads back as zero ----
        await helper.write(ctx, cached_addr, 0x00000000, True, 0b1111)
        await helper.read(ctx, cached_addr, 0x00000000, True)

        # ---- full tags, not just equal index/low-order bits, decide about a hit ----
        # both lines of set 0 are cached and must stay independent hits
        await helper.read(ctx, alias_addr, 0x55667788, True)
        await helper.read(ctx, cached_addr, 0x00000000, True)
        # writing the alias address must not touch the cached zero line
        await helper.write(ctx, alias_addr, 0xDEADBEEF, True)
        await helper.read(ctx, cached_addr, 0x00000000, True)
        await helper.read(ctx, alias_addr, 0xDEADBEEF, True)

        # =====================================================================
        # Group 2 (set 1): a write miss to an untouched set never allocates.
        # address 4 maps to index 1 and was never read, so it stays absent.
        # =====================================================================
        other_addr = 4
        await helper.write(ctx, other_addr, 0x0F0F0F0F, False)
        # the set 0 lines are still hits
        await helper.read(ctx, cached_addr, 0x00000000, True)
        await helper.read(ctx, alias_addr, 0xDEADBEEF, True)
        # the other address is still absent: miss first, then the real memory value
        await helper.read(ctx, other_addr, 0x0F0F0F0F, False)
        await helper.read(ctx, other_addr, 0x0F0F0F0F, True)
        # the write-miss value made it to main memory
        await ctx.tick().repeat(20)
        assert ctx.get(dut.main_memory.data_memory.data[other_addr]) == 0x0F0F0F0F

        # =====================================================================
        # Group 3 (set 2): no-contention path keeps its one-cycle throughput.
        # addresses 8 and 24 share index 2 and fill the two ways of a fresh set.
        # =====================================================================
        fast_addr_a = 8
        fast_addr_b = 24
        await helper.read(ctx, fast_addr_a, 0, False)
        await helper.read(ctx, fast_addr_b, 0, False)
        start = helper.elapsed_time
        await helper.read(ctx, fast_addr_a, 0, True)
        await helper.read(ctx, fast_addr_a, 0, True)
        await helper.read(ctx, fast_addr_b, 0, True)
        await helper.read(ctx, fast_addr_b, 0, True)
        assert helper.elapsed_time - start == 4
        # write hits are still hits even though write through also forwards them to memory
        await helper.write(ctx, fast_addr_a, 0x1234, True)
        await helper.write(ctx, fast_addr_b, 0x5678, True)
        await helper.read(ctx, fast_addr_a, 0x1234, True)
        await helper.read(ctx, fast_addr_b, 0x5678, True)

    run_bench(dut=dut, bench=bench, vcd_filename="cache_wrapper_tb_35_write_through.vcd")


# Same write no-allocate semantics for a write back cache. Here write misses go straight to
# lower memory and never become a (dirty) local line, while partial write hits are merged
# locally and only reach main memory once the dirty line is flushed.
def test_write_back_no_allocate():
    dut = CacheWrapper(
        num_ports=1,
        byte_size=8,
        address_width=6,
        delay_config=DelayConfig(read_delay=9, write_delay=14),
        cache_configs=[
            CacheConfig(
                data_width=16,
                num_ways=2,
                num_sets=2,
                replacement_policy=ReplacementPolicies.LRU,
                write_policy=WritePolicies.WRITE_BACK,
                write_allocate=False,
                block_size=1,
            )
        ],
        main_memory_data_width=16,
    )

    helper = CacheWrapperBenchHelper(dut)

    # index = address[1:2], tag = address[3:5]; addresses 0 and 4 share index 0
    cached_addr = 0
    alias_addr = 4

    async def bench(ctx):
        # ---- write no-allocate miss: accepted in one cycle, never allocates ----
        start = helper.elapsed_time
        await helper.write(ctx, alias_addr, 0xBEEF, False)
        assert helper.elapsed_time - start == 1
        # the written address is not cached: read misses and gets the real memory value
        await helper.read(ctx, alias_addr, 0xBEEF, False)
        await helper.read(ctx, alias_addr, 0xBEEF, True)

        # ---- bring an address in and confirm one-cycle hit throughput ----
        await helper.read(ctx, cached_addr, 0, False)
        start = helper.elapsed_time
        await helper.read(ctx, cached_addr, 0, True)
        await helper.write(ctx, cached_addr, 0x1234, True)
        await helper.read(ctx, cached_addr, 0x1234, True)
        assert helper.elapsed_time - start == 3

        # ---- partial byte write hit merges only the selected bytes locally ----
        await helper.write(ctx, cached_addr, 0x0056, True, 0b01)
        await helper.read(ctx, cached_addr, 0x1256, True)
        await helper.write(ctx, cached_addr, 0x7800, True, 0b10)
        await helper.read(ctx, cached_addr, 0x7856, True)

        # the dirty, merged line stays a hit and must not have reached memory before a flush
        assert ctx.get(dut.main_memory.data_memory.data[cached_addr]) == 0
        await helper.flush(ctx)
        await ctx.tick().repeat(20)
        assert ctx.get(dut.main_memory.data_memory.data[cached_addr]) == 0x7856
        # flushing does not invalidate the line: it is still a hit afterwards
        await helper.read(ctx, cached_addr, 0x7856, True)

        # ---- another write miss must not allocate or disturb cached lines ----
        await helper.write(ctx, 8, 0xCAFE, False)
        await helper.read(ctx, cached_addr, 0x7856, True)
        await helper.read(ctx, alias_addr, 0xBEEF, True)
        await helper.read(ctx, 8, 0xCAFE, False)

    run_bench(dut=dut, bench=bench, vcd_filename="cache_wrapper_tb_35_write_back.vcd")
