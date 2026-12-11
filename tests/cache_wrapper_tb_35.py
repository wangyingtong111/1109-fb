from pycachegen import (
    CacheConfig,
    CacheWrapper,
    DelayConfig,
    ReplacementPolicies,
    WritePolicies,
)

from .tb_utils import run_bench


def _make_dut(main_memory_data_width):
    # write-no-allocate + write-through makes partial writes travel only through the write buffer, and the long write
    # latency keeps them pending in the buffer while reads happen.
    return CacheWrapper(
        num_ports=1,
        byte_size=8,
        address_width=8,
        delay_config=DelayConfig(read_delay=3, write_delay=12),
        cache_configs=[
            CacheConfig(
                data_width=32,
                num_ways=1,
                num_sets=8,
                replacement_policy=ReplacementPolicies.FIFO,
                write_policy=WritePolicies.WRITE_THROUGH,
                write_allocate=False,
                block_size=1,
                write_buffer_size=8,
            )
        ],
        main_memory_data_width=main_memory_data_width,
    )


async def _write(ctx, dut, address, data, write_strobe):
    ctx.set(dut.fe_0.address, address)
    ctx.set(dut.fe_0.write_data, data)
    ctx.set(dut.fe_0.write_strobe, write_strobe)
    ctx.set(dut.fe_0.request_valid, 1)
    await ctx.tick()
    ctx.set(dut.fe_0.request_valid, 0)
    while not ctx.get(dut.fe_0.port_ready):
        await ctx.tick()
    assert not ctx.get(dut.fe_0.read_data_valid)


async def _read(ctx, dut, address, expected):
    ctx.set(dut.fe_0.address, address)
    ctx.set(dut.fe_0.write_strobe, 0)
    ctx.set(dut.fe_0.request_valid, 1)
    await ctx.tick()
    ctx.set(dut.fe_0.request_valid, 0)
    while not ctx.get(dut.fe_0.read_data_valid):
        await ctx.tick()
    assert ctx.get(dut.fe_0.read_data) == expected
    while not ctx.get(dut.fe_0.port_ready):
        await ctx.tick()
    # the response has to stay stable until the next request
    assert ctx.get(dut.fe_0.read_data) == expected


async def _exercise(ctx, dut):
    # 1. A full word write establishes the "previously stored" neighbour bytes in the backend
    await _write(ctx, dut, 0x10, 0x11223344, 0b1111)

    # 2. A single byte write is accepted into the buffer while the backend cannot commit it yet. The read-back must
    #    keep the newly accepted byte (byte 0) and the unmodified stored bytes (1..3) independent.
    await _write(ctx, dut, 0x10, 0x000000AA, 0b0001)
    await _read(ctx, dut, 0x10, 0x112233AA)

    # 3. A few consecutive byte writes to the same address, each only changing one byte. The read-back merges all
    #    accepted bytes with the bytes that were genuinely stored in the backend.
    await _write(ctx, dut, 0x10, 0x0000BB00, 0b0010)
    await _write(ctx, dut, 0x10, 0x00CC0000, 0b0100)
    await _read(ctx, dut, 0x10, 0x11CCBBAA)

    # 4. A read from an independent address that was never written returns the backend value (0) and progresses on
    #    its own even while the partial writes above are still draining.
    await _read(ctx, dut, 0x20, 0x00000000)

    # 5. Bytes without a source (never written) come from the backend. First establish a backend value, then only
    #    overwrite the upper half; the lower half must be read back from the backend unchanged.
    await _write(ctx, dut, 0x30, 0xDEADBEEF, 0b1111)
    await _write(ctx, dut, 0x30, 0xCAFE0000, 0b1100)
    await _read(ctx, dut, 0x30, 0xCAFEBEEF)

    # 6. A newer full write to the same address defines the identity that the read must observe; a late response of
    #    the earlier partial request must not resurrect its bytes.
    await _write(ctx, dut, 0x10, 0x88776655, 0b0001)
    await _write(ctx, dut, 0x10, 0x01020304, 0b1111)
    await _read(ctx, dut, 0x10, 0x01020304)


# Testbench for read-back of words with pending partial (byte-enable) writes in the write buffer. The bytes already
# accepted into the buffer, the unmodified bytes read from the backend and bytes that have no source yet are kept
# independent, and a late backend response must not change the identity of a newer write to the same address.
def test():
    # Equal-width backend: the buffer bus word is exactly one frontend word, exercising the per-byte identity merge.
    equal_width_dut = _make_dut(main_memory_data_width=32)

    async def equal_width_bench(ctx):
        await _exercise(ctx, equal_width_dut)

    run_bench(dut=equal_width_dut, bench=equal_width_bench, vcd_filename="cache_wrapper_tb_35_equal_width.vcd")

    # Wider backend: one 64-bit bus word packs two 32-bit frontend words, exercising the lane-preserving path that
    # returns the drained backend word directly instead of merging across byte lanes.
    wider_dut = _make_dut(main_memory_data_width=64)

    async def wider_bench(ctx):
        await _exercise(ctx, wider_dut)

    run_bench(dut=wider_dut, bench=wider_bench, vcd_filename="cache_wrapper_tb_35_wider_backend.vcd")
