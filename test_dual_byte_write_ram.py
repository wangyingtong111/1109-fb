import pytest

from amaranth.sim import Simulator, Period

from dual_byte_write_ram import DualByteWriteRAM


WIDTH = 32
GRAN = 8


def init_pattern(row):
    """Distinct, recognizable per-byte initial content for a row."""
    return sum(((row * 16 + lane + 1) & 0xFF) << (8 * lane)
               for lane in range(WIDTH // GRAN))


def byte_of(word, lane):
    return (word >> (8 * lane)) & 0xFF


def replace_byte(word, lane, value):
    mask = 0xFF << (8 * lane)
    return (word & ~mask) | ((value & 0xFF) << (8 * lane))


def make_dut(depth):
    init = [init_pattern(row) for row in range(depth)]
    return DualByteWriteRAM(width=WIDTH, depth=depth, granularity=GRAN,
                            init=init), init


def set_idle(ctx, dut):
    ctx.set(dut.w_a_en, 0)
    ctx.set(dut.w_b_en, 0)
    ctx.set(dut.r_old_en, 0)
    ctx.set(dut.r_new_en, 0)


def run_scenario(dut, scenario, vcd_path=None):
    """Drive clock cycles of writes/reads and sample both read views.

    Reads are issued on the same cycle as the writes, so the non-transparent
    and transparent outputs can be compared directly after the active edge.
    """
    async def testbench(ctx):
        set_idle(ctx, dut)
        await ctx.tick()

        for step in scenario:
            read_addr = step["read_addr"]
            ctx.set(dut.r_old_addr, read_addr)
            ctx.set(dut.r_new_addr, read_addr)
            ctx.set(dut.r_old_en, 1)
            ctx.set(dut.r_new_en, 1)

            ctx.set(dut.w_a_addr, step["a_addr"])
            ctx.set(dut.w_a_data, step["a_data"])
            ctx.set(dut.w_a_en, step["a_en"])
            ctx.set(dut.w_b_addr, step["b_addr"])
            ctx.set(dut.w_b_data, step["b_data"])
            ctx.set(dut.w_b_en, step["b_en"])

            await ctx.tick()

            step["got_old"] = ctx.get(dut.r_old_data)
            step["got_new"] = ctx.get(dut.r_new_data)

            set_idle(ctx, dut)
            await ctx.tick()

    sim = Simulator(dut)
    sim.add_clock(Period(us=1))
    sim.add_testbench(testbench)
    if vcd_path is None:
        sim.run()
    else:
        with sim.write_vcd(vcd_path):
            sim.run()


@pytest.mark.parametrize("depth", [7, 8])
def test_single_byte_collision_deterministic(depth):
    dut, init = make_dut(depth)
    row = 3
    lane = 2
    initial_word = init[row]
    initial_byte = byte_of(initial_word, lane)

    # Three distinct values on the colliding byte: initial, writer a, writer b.
    a_byte = 0xA0
    b_byte = 0xB5
    assert len({initial_byte, a_byte, b_byte}) == 3

    a_data = replace_byte(0, lane, a_byte)
    b_data = replace_byte(0, lane, b_byte)
    lane_en = 1 << lane

    scenario = [{
        "read_addr": row,
        "a_addr": row, "a_data": a_data, "a_en": lane_en,
        "b_addr": row, "b_data": b_data, "b_en": lane_en,
    }]
    run_scenario(dut, scenario)
    step = scenario[0]

    # Non-transparent view: the row exactly as it was before the edge.
    assert step["got_old"] == initial_word

    # Transparent view: b wins the shared lane; other lanes keep old data.
    expected_new = replace_byte(initial_word, lane, b_byte)
    assert step["got_new"] == expected_new
    assert byte_of(step["got_new"], lane) == b_byte


@pytest.mark.parametrize("depth", [7, 8])
def test_collision_distinct_bytes_same_row(depth):
    dut, init = make_dut(depth)
    row = 2
    initial_word = init[row]

    a_lane, b_lane = 0, 3
    a_byte, b_byte = 0x3C, 0x7E
    a_data = replace_byte(0, a_lane, a_byte)
    b_data = replace_byte(0, b_lane, b_byte)

    scenario = [{
        "read_addr": row,
        "a_addr": row, "a_data": a_data, "a_en": 1 << a_lane,
        "b_addr": row, "b_data": b_data, "b_en": 1 << b_lane,
    }]
    run_scenario(dut, scenario)
    step = scenario[0]

    assert step["got_old"] == initial_word
    expected = initial_word
    expected = replace_byte(expected, a_lane, a_byte)
    expected = replace_byte(expected, b_lane, b_byte)
    assert step["got_new"] == expected


@pytest.mark.parametrize("depth", [7, 8])
def test_fully_separated_writes_adjacent_rows(depth):
    dut, init = make_dut(depth)
    row_a = min(1, depth - 1)
    row_b = min(2, depth - 1)
    assert row_a != row_b

    a_lane, b_lane = 1, 2
    a_byte, b_byte = 0x51, 0x62
    scenario = [
        {
        "read_addr": row_a,
        "a_addr": row_a,
        "a_data": replace_byte(0, a_lane, a_byte),
        "a_en": 1 << a_lane,
        "b_addr": row_b,
        "b_data": replace_byte(0, b_lane, b_byte),
        "b_en": 1 << b_lane,
        },
        # Idle cycle: re-read row b to prove b's independent write landed.
        {
        "read_addr": row_b,
        "a_addr": 0, "a_data": 0, "a_en": 0,
        "b_addr": 0, "b_data": 0, "b_en": 0,
        },
    ]
    run_scenario(dut, scenario)
    step_write, step_verify = scenario

    # Adjacent-row writes must not be merged: row a only carries a's update.
    expected_a = replace_byte(init[row_a], a_lane, a_byte)
    assert step_write["got_new"] == expected_a
    assert byte_of(step_write["got_new"], b_lane) == byte_of(init[row_a], b_lane)

    expected_b = replace_byte(init[row_b], b_lane, b_byte)
    assert step_verify["got_new"] == expected_b


@pytest.mark.parametrize("depth", [7, 8])
def test_unwritten_lanes_retain_data(depth):
    dut, init = make_dut(depth)
    row = depth - 1
    lane = 0
    scenario = [{
        "read_addr": row,
        "a_addr": row, "a_data": replace_byte(0, lane, 0xD9),
        "a_en": 1 << lane,
        "b_addr": row, "b_data": 0, "b_en": 0,
    }]
    run_scenario(dut, scenario)
    step = scenario[0]

    expected = replace_byte(init[row], lane, 0xD9)
    assert step["got_new"] == expected


@pytest.mark.parametrize("depth", [7, 8])
def test_read_ports_hold_when_disabled(depth):
    dut, init = make_dut(depth)
    row = 1

    async def testbench(ctx):
        set_idle(ctx, dut)
        await ctx.tick()

        # Prime both read outputs with the row content.
        ctx.set(dut.r_old_addr, row)
        ctx.set(dut.r_new_addr, row)
        ctx.set(dut.r_old_en, 1)
        ctx.set(dut.r_new_en, 1)
        await ctx.tick()
        held_old = ctx.get(dut.r_old_data)
        held_new = ctx.get(dut.r_new_data)
        assert held_old == init[row]
        assert held_new == init[row]

        # Disable both read ports and write the row on the next cycle.
        ctx.set(dut.r_old_en, 0)
        ctx.set(dut.r_new_en, 0)
        ctx.set(dut.w_a_addr, row)
        ctx.set(dut.w_a_data, replace_byte(0, 0, 0xF0))
        ctx.set(dut.w_a_en, 0x1)
        ctx.set(dut.r_old_addr, 0)
        ctx.set(dut.r_new_addr, 0)
        await ctx.tick()

        # Outputs must retain their prior value despite address change + write.
        assert ctx.get(dut.r_old_data) == held_old
        assert ctx.get(dut.r_new_data) == held_new

    sim = Simulator(dut)
    sim.add_clock(Period(us=1))
    sim.add_testbench(testbench)
    sim.run()


def test_default_simple_construction():
    # The default, no-configuration call must still elaborate successfully.
    dut = DualByteWriteRAM()
    sim = Simulator(dut)
    sim.add_clock(Period(us=1))

    async def testbench(ctx):
        set_idle(ctx, dut)
        await ctx.tick()

    sim.add_testbench(testbench)
    sim.run()

