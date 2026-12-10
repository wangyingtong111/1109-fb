"""The shape-aware local address map: epochs, holes and two read ports."""

import pytest

from systars.config import SystolicConfig
from systars.memory.local_addr import LocalAddr
from systars.memory.local_addr_map import (
    HOLE,
    LocalAddrMap,
    LocalAddrMapModel,
    PENDING,
    VALID,
)

from ._sim import run_sim, skip_without_yosys


async def start_block(ctx, dut, rows, cols, base=0):
    ctx.set(dut.block_valid, 1)
    ctx.set(dut.block_rows, rows)
    ctx.set(dut.block_cols, cols)
    ctx.set(dut.block_base, base)
    await ctx.tick()
    ctx.set(dut.block_valid, 0)
    await ctx.tick()


async def write(ctx, dut, row, col, data):
    ctx.set(dut.write_valid, 1)
    ctx.set(dut.write_row, row)
    ctx.set(dut.write_col, col)
    ctx.set(dut.write_data, data)
    assert ctx.get(dut.write_ready)
    await ctx.tick()
    ctx.set(dut.write_valid, 0)


async def read(ctx, dut, port, row, col, clocks=4):
    req = getattr(dut, f"read_{port}_req")
    valid = getattr(dut, f"read_{port}_valid")
    ctx.set(req, 1)
    ctx.set(getattr(dut, f"read_{port}_row"), row)
    ctx.set(getattr(dut, f"read_{port}_col"), col)
    assert ctx.get(getattr(dut, f"read_{port}_ready"))
    await ctx.tick()
    ctx.set(req, 0)
    for _ in range(clocks):
        if ctx.get(valid):
            return {
                "state": ctx.get(getattr(dut, f"read_{port}_state")),
                "slot": ctx.get(getattr(dut, f"read_{port}_slot")),
                "phys": ctx.get(getattr(dut, f"read_{port}_phys")),
                "linear": ctx.get(getattr(dut, f"read_{port}_linear")),
                "data": ctx.get(getattr(dut, f"read_{port}_data")),
            }
        await ctx.tick()
    raise AssertionError(f"read port {port} did not respond")


def test_full_block_keeps_word_width_and_linear_order():
    dut = LocalAddrMap(capacity=8, word_bits=13, read_latency=2)
    assert dut.read_a_data.shape().width == 13
    assert dut.read_b_data.shape().width == 13
    rows, cols, base = 2, 4, 0x40
    values = [[0x100 + 4 * r + c for c in range(cols)] for r in range(rows)]

    async def tb(ctx):
        await start_block(ctx, dut, rows, cols, base)
        for r in range(rows):
            for c in range(cols):
                await write(ctx, dut, r, c, values[r][c])
        assert ctx.get(dut.occupancy) == rows * cols
        for r in range(rows):
            for c in range(cols):
                got = await read(ctx, dut, "a", r, c)
                assert got["state"] == VALID and got["data"] == values[r][c]
                assert got["linear"] == base + r * cols + c
                assert got["slot"] < 8 and got["phys"] == base + got["slot"]
        assert ctx.get(dut.occupancy) == rows * cols

    run_sim(dut, tb)


def test_narrow_block_does_not_inherit_the_wide_blocks_tail():
    dut = LocalAddrMap(capacity=8, word_bits=8)
    base = 0

    async def tb(ctx):
        # A wide block fills every legal position with zero.
        await start_block(ctx, dut, 2, 4, base)
        for r in range(2):
            for c in range(4):
                await write(ctx, dut, r, c, 0)
        assert ctx.get(dut.occupancy) == 8

        # A narrow block reaches only two columns.  Its zero-filled (0, 1) is
        # real; (0, 2) and (1, 0) are holes even though the old block left zeroes
        # at those physical positions.
        await start_block(ctx, dut, 1, 2, base)
        await write(ctx, dut, 0, 0, 0)
        await write(ctx, dut, 0, 1, 0)
        assert ctx.get(dut.occupancy) == 2
        real = await read(ctx, dut, "a", 0, 1)
        hole_col = await read(ctx, dut, "b", 0, 2)
        hole_row = await read(ctx, dut, "a", 1, 0)
        assert real["state"] == VALID and real["data"] == 0
        assert hole_col["state"] == HOLE and hole_col["data"] == 0
        assert hole_row["state"] == HOLE and hole_row["data"] == 0

        # Back to the wide shape: new epoch, fresh writes, all valid again.
        await start_block(ctx, dut, 2, 4, base)
        for r in range(2):
            for c in range(4):
                await write(ctx, dut, r, c, 0)
        assert ctx.get(dut.occupancy) == 8
        for r in range(2):
            for c in range(4):
                assert (await read(ctx, dut, "a", r, c))["state"] == VALID

    run_sim(dut, tb)


def test_accepted_read_keeps_its_block_snapshot():
    dut = LocalAddrMap(capacity=8, word_bits=8)

    async def tb(ctx):
        await start_block(ctx, dut, 2, 4, 0)
        await write(ctx, dut, 0, 3, 0xA5)
        ctx.set(dut.read_a_req, 1)
        ctx.set(dut.read_a_row, 0)
        ctx.set(dut.read_a_col, 3)
        await ctx.tick()
        ctx.set(dut.read_a_req, 0)

        # Change the shape before the response is visible.  The accepted read
        # still names the wide block's (0, 3), not a narrow block's hole.
        ctx.set(dut.block_valid, 1)
        ctx.set(dut.block_rows, 1)
        ctx.set(dut.block_cols, 2)
        ctx.set(dut.block_base, 0)
        await ctx.tick()
        ctx.set(dut.block_valid, 0)
        assert ctx.get(dut.read_a_valid)
        assert ctx.get(dut.read_a_state) == VALID
        assert ctx.get(dut.read_a_data) == 0xA5
        assert ctx.get(dut.read_a_linear) == 3

        # The same coordinate is now outside the active block.
        await ctx.tick()
        hole = await read(ctx, dut, "b", 0, 3)
        assert hole["state"] == HOLE and hole["data"] == 0

    run_sim(dut, tb)


def test_two_ports_return_their_own_physical_coordinates():
    dut = LocalAddrMap(capacity=6, word_bits=8)
    rows, cols, base = 2, 3, 0x20

    async def tb(ctx):
        await start_block(ctx, dut, rows, cols, base)
        for r in range(rows):
            for c in range(cols):
                await write(ctx, dut, r, c, 0x30 + 3 * r + c)

        for tag, row, col in (("a", 0, 1), ("b", 1, 2)):
            ctx.set(getattr(dut, f"read_{tag}_req"), 1)
            ctx.set(getattr(dut, f"read_{tag}_row"), row)
            ctx.set(getattr(dut, f"read_{tag}_col"), col)
        await ctx.tick()
        for tag in ("a", "b"):
            ctx.set(getattr(dut, f"read_{tag}_req"), 0)
        await ctx.tick()
        assert ctx.get(dut.read_a_valid) and ctx.get(dut.read_b_valid)
        assert ctx.get(dut.read_a_state) == VALID
        assert ctx.get(dut.read_b_state) == VALID
        assert ctx.get(dut.read_a_data) == 0x31
        assert ctx.get(dut.read_b_data) == 0x35
        assert ctx.get(dut.read_a_linear) == base + 1
        assert ctx.get(dut.read_b_linear) == base + 5
        assert ctx.get(dut.read_a_phys) == base + ctx.get(dut.read_a_slot)
        assert ctx.get(dut.read_b_phys) == base + ctx.get(dut.read_b_slot)
        assert ctx.get(dut.read_a_slot) != ctx.get(dut.read_b_slot)

    run_sim(dut, tb)


def test_a_hole_answers_without_stalling_the_valid_port():
    dut = LocalAddrMap(capacity=4, word_bits=8)

    async def tb(ctx):
        await start_block(ctx, dut, 2, 2, 0)
        await write(ctx, dut, 0, 0, 7)
        ctx.set(dut.read_a_req, 1)
        ctx.set(dut.read_a_row, 2)
        ctx.set(dut.read_a_col, 0)  # past the last row
        ctx.set(dut.read_b_req, 1)
        ctx.set(dut.read_b_row, 0)
        ctx.set(dut.read_b_col, 0)  # known valid
        assert ctx.get(dut.read_a_ready) and ctx.get(dut.read_b_ready)
        await ctx.tick()
        ctx.set(dut.read_a_req, 0)
        ctx.set(dut.read_b_req, 0)
        await ctx.tick()
        assert ctx.get(dut.read_a_valid) and ctx.get(dut.read_b_valid)
        assert ctx.get(dut.read_a_state) == HOLE and ctx.get(dut.read_a_data) == 0
        assert ctx.get(dut.read_b_state) == VALID and ctx.get(dut.read_b_data) == 7

    run_sim(dut, tb)


def test_pending_is_distinct_from_a_zero_valued_valid_word():
    dut = LocalAddrMap(capacity=4, word_bits=8)

    async def tb(ctx):
        await start_block(ctx, dut, 1, 2, 0x10)
        await write(ctx, dut, 0, 0, 0)
        valid = await read(ctx, dut, "a", 0, 0)
        pending = await read(ctx, dut, "b", 0, 1)
        assert valid["state"] == VALID and valid["data"] == 0
        assert pending["state"] == PENDING and pending["data"] == 0
        assert valid["phys"] != 0 and pending["phys"] == 0

    run_sim(dut, tb)


def test_repeated_polling_does_not_allocate_entries():
    dut = LocalAddrMap(capacity=2, word_bits=8)

    async def tb(ctx):
        await start_block(ctx, dut, 1, 1, 0)
        await write(ctx, dut, 0, 0, 0)
        assert ctx.get(dut.occupancy) == 1
        for _ in range(12):
            assert (await read(ctx, dut, "a", 0, 0))["state"] == VALID
            assert ctx.get(dut.occupancy) == 1
        # Holes do not allocate either.
        for _ in range(4):
            assert (await read(ctx, dut, "b", 1, 0))["state"] == HOLE
            assert ctx.get(dut.occupancy) == 1

    run_sim(dut, tb)


def test_wide_narrow_wide_occupancy_is_a_live_union():
    dut = LocalAddrMap(capacity=8, word_bits=8)

    async def tb(ctx):
        await start_block(ctx, dut, 2, 4, 0)
        for r in range(2):
            for c in range(4):
                await write(ctx, dut, r, c, 0)
        assert ctx.get(dut.occupancy) == 8

        await start_block(ctx, dut, 1, 2, 0)
        assert ctx.get(dut.occupancy) == 0
        await write(ctx, dut, 0, 0, 0)
        await write(ctx, dut, 0, 1, 0)
        assert ctx.get(dut.occupancy) == 2

        await start_block(ctx, dut, 2, 4, 0)
        for r in range(2):
            for c in range(4):
                await write(ctx, dut, r, c, 0)
        assert ctx.get(dut.occupancy) == 8

    run_sim(dut, tb)


def test_local_addr_block_helpers():
    la = LocalAddr(SystolicConfig())
    assert la.block_index(0, 0, 4) == 0
    assert la.block_index(1, 3, 4) == 7
    assert la.block_in_bounds(1, 3, 2, 4)
    assert not la.block_in_bounds(0, 4, 2, 4)
    assert not la.block_in_bounds(2, 0, 2, 4)
    assert la.make_block_addr(0x100, 1, 3, 2, 4) == 0x107
    with pytest.raises(ValueError):
        la.make_block_addr(0x100, 2, 0, 2, 4)


def test_model_matches_the_shape_and_epoch_rules():
    model = LocalAddrMapModel(capacity=4, word_bits=8)
    model.begin_block(2, 2, 0x10)
    assert model.write(0, 0, 0)
    assert model.write(0, 1, 0)
    assert model.status(0, 0) == (VALID, 0x10, 0)
    assert model.status(0, 2)[0] == HOLE
    assert model.status(1, 0)[0] == PENDING
    assert model.read(0, 0, 0) == (VALID, 0, 0x10, 0x10, 0)
    model.begin_block(1, 1, 0x10)
    assert model.status(0, 1)[0] == HOLE
    assert model.status(0, 0)[0] == PENDING
    assert model.status(0, 0)[2] == 0


def test_verilog_is_latch_free(tmp_path):
    skip_without_yosys()
    from amaranth._toolchain.yosys import find_yosys

    from amaranth.back import verilog

    source = verilog.convert(LocalAddrMap(capacity=4, word_bits=8), name="LocalAddrMap")
    path = tmp_path / "local_addr_map.v"
    with path.open("w", encoding="utf-8") as f:
        f.write(source)
    yosys = find_yosys(lambda ver: ver >= (0, 40))
    result = yosys.run(
        [
            "-p",
            f"read_verilog {path}; proc; check; stat",
        ]
    )
    assert "LocalAddrMap" in result
    assert "$_DLATCH" not in result
