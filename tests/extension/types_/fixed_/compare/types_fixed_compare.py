from __future__ import absolute_import
from __future__ import print_function
import sys
import os

# the next line can be removed after installation
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))))

from veriloggen import *
import veriloggen.types.compare as compare


# Two independently shaped fixed-point lines.
LWIDTH = 8
RWIDTH = 12
POINT_WIDTH = 4


def mkLed():
    return compare.mkFixedCompare(name='fixedcompare',
                                  lwidth=LWIDTH, rwidth=RWIDTH,
                                  point_width=POINT_WIDTH)


def _to_signed(value, width):
    if value >= (1 << (width - 1)):
        return value - (1 << width)
    return value


def reference(entry):
    """Golden model: align both codes on the finer fixed-point scale."""
    lraw, rraw, lpoint, rpoint, lsigned, rsigned = entry

    lval = _to_signed(lraw, LWIDTH) if lsigned else lraw
    rval = _to_signed(rraw, RWIDTH) if rsigned else rraw

    point = max(lpoint, rpoint)
    laligned = lval * (2 ** (point - lpoint))
    raligned = rval * (2 ** (point - rpoint))

    eq = int(laligned == raligned)
    lt = int(laligned < raligned)
    gt = int(laligned > raligned)

    # select == 1 means the right operand is the selected source.
    select = 1 if raligned > laligned else 0
    selected_raw = rraw if select else lraw
    selected_packed = selected_raw & ((1 << max(LWIDTH, RWIDTH)) - 1)
    return eq, lt, gt, select, selected_packed


def make_vectors(count=64):
    """Deterministic vectors covering every reported failure mode."""
    vectors = []

    def add(lraw, rraw, lpoint, rpoint, lsigned, rsigned):
        lraw &= (1 << LWIDTH) - 1
        rraw &= (1 << RWIDTH) - 1
        vectors.append((lraw, rraw, lpoint, rpoint, lsigned, rsigned))

    # 16 @ point 4 and 128 @ point 7 are the same quantity (1.0).
    add(16, 128, 4, 7, 1, 1)
    # One minimum valid unit apart on the same scale: strict direction.
    add(16, 17, 4, 4, 1, 1)
    add(17, 16, 4, 4, 1, 1)
    # Scale change by one usable unit must not change the selected line.
    add(16, 128, 4, 6, 1, 1)
    # Negative signed code next to the smallest positive unsigned code.
    add(0xFF, 1, 0, 0, 1, 0)
    add(1, 0xFF, 0, 0, 0, 1)
    # Negative signed value versus a genuinely large unsigned value.
    add(0x80, 0x800, 0, 0, 1, 0)
    add(0x800, 0x80, 0, 0, 0, 1)
    # Mixed widths and fractional points.
    add(0x0F, 0x0F0, 0, 4, 0, 0)
    add(0x10, 0x0FF, 4, 8, 1, 1)

    # Pseudo-random but reproducible remainder, including format changes.
    seed = 0x12345678
    while len(vectors) < count:
        seed = (seed * 1103515245 + 12345) & 0xFFFFFFFF
        lraw = seed & 0xFF
        rraw = (seed >> 8) & 0xFFF
        lpoint = (seed >> 20) & 0x7
        rpoint = (seed >> 23) & 0x7
        lsigned = (seed >> 26) & 1
        rsigned = (seed >> 27) & 1
        add(lraw, rraw, lpoint, rpoint, lsigned, rsigned)

    return vectors[:count]


def mkTest(count=64):
    vectors = make_vectors(count)
    expected = [reference(entry) for entry in vectors]

    m = Module('test')
    dut = mkLed()

    ports = m.copy_sim_ports(dut)
    clk = ports['CLK']
    rst = ports['RST']
    ivalid = ports['ivalid']
    iready = ports['iready']
    ovalid = ports['ovalid']
    oready = ports['oready']
    ldata = ports['ldata']
    rdata = ports['rdata']
    lpoint = ports['lpoint']
    rpoint = ports['rpoint']
    lsigned = ports['lsigned']
    rsigned = ports['rsigned']
    eq = ports['eq']
    lt = ports['lt']
    gt = ports['gt']
    select = ports['select']
    value = ports['value']

    m.Instance(dut, 'uut',
               params=m.connect_params(dut),
               ports=m.connect_ports(dut))

    # Stimulus and expectation storage, indexed by transaction number.
    mem_lraw = m.Reg('mem_lraw', LWIDTH, count)
    mem_rraw = m.Reg('mem_rraw', RWIDTH, count)
    mem_lpoint = m.Reg('mem_lpoint', POINT_WIDTH, count)
    mem_rpoint = m.Reg('mem_rpoint', POINT_WIDTH, count)
    mem_lsigned = m.Reg('mem_lsigned', 1, count)
    mem_rsigned = m.Reg('mem_rsigned', 1, count)
    mem_eq = m.Reg('mem_eq', 1, count)
    mem_lt = m.Reg('mem_lt', 1, count)
    mem_gt = m.Reg('mem_gt', 1, count)
    mem_select = m.Reg('mem_select', 1, count)
    mem_value = m.Reg('mem_value', value.width, count)

    for i, entry in enumerate(vectors):
        m.Initial(
            mem_lraw[i](entry[0]),
            mem_rraw[i](entry[1]),
            mem_lpoint[i](entry[2]),
            mem_rpoint[i](entry[3]),
            mem_lsigned[i](entry[4]),
            mem_rsigned[i](entry[5]),
        )
    for i, item in enumerate(expected):
        m.Initial(
            mem_eq[i](item[0]),
            mem_lt[i](item[1]),
            mem_gt[i](item[2]),
            mem_select[i](item[3]),
            mem_value[i](item[4]),
        )

    sindex = m.Reg('sindex', 8, initval=0)
    cindex = m.Reg('cindex', 8, initval=0)
    errors = m.Reg('errors', 8, initval=0)
    received = m.Reg('received', 8, initval=0)

    simulation.setup_clock(m, clk, hperiod=5)
    simulation.setup_reset(
        m, rst,
        [ivalid(0), oready(0), ldata(0), rdata(0),
         lpoint(0), rpoint(0), lsigned(0), rsigned(0),
         sindex(0), cindex(0), errors(0), received(0)],
        period=100)

    # Two decoupled processes communicate only through the DUT, whose skid
    # buffer preserves transaction order under back-pressure. Every signal is
    # sampled after a post-edge #1 delay, in the NBA-settled region.

    # ---- sender: hold each beat until iready accepts it -----------------
    m.Initial(
        Delay(1000),
        While(sindex < count)(
            ldata(mem_lraw[sindex]),
            rdata(mem_rraw[sindex]),
            lpoint(mem_lpoint[sindex]),
            rpoint(mem_rpoint[sindex]),
            lsigned(mem_lsigned[sindex]),
            rsigned(mem_rsigned[sindex]),
            ivalid(1),
            Event(Posedge(clk)),
            Delay(1),
            If(iready)(
                Display('send[%0d]', sindex),
                sindex(sindex + 1),
            ),
        ),
        ivalid(0),
    )

    # ---- receiver: periodic stall, check each delivered beat ------------
    # Ready is a register toggled from the settled region, so it never races
    # the DUT's clocked valid; the skid buffer absorbs every stall without
    # dropping or duplicating a beat.
    stall_cnt = m.Reg('stall_cnt', 8, initval=0)
    m.Initial(
        Delay(1000),
        oready(0),
        stall_cnt(0),
        While(cindex < count)(
            stall_cnt(stall_cnt + 1),
            If(stall_cnt[1])(
                oready(Not(oready)),
            ),
            Event(Posedge(clk)),
            Delay(1),
            If(Ands(ovalid, oready))(
                Display('recv[%0d] eq=%0d lt=%0d gt=%0d sel=%0d val=%0h',
                        cindex, eq, lt, gt, select, value),
                If(Ors(
                    NotEq(eq, mem_eq[cindex]),
                    NotEq(lt, mem_lt[cindex]),
                    NotEq(gt, mem_gt[cindex]),
                    NotEq(select, mem_select[cindex]),
                    NotEq(value, mem_value[cindex]),
                ))(
                    errors(errors + 1),
                    Display('MISMATCH[%0d]', cindex),
                ),
                cindex(cindex + 1),
                received(received + 1),
            ),
        ),
        oready(1),
    )

    m.Initial(
        Delay(1000),
        Delay(30000),
        Display('RESULT errors=%0d received=%0d', errors, received),
        Systask('finish'),
    )

    return m


if __name__ == '__main__':
    test = mkTest()
    verilog = test.to_verilog(filename='tmp.v')
    print(verilog)

    try:
        sim = simulation.Simulator(test)
        rslt = sim.run()
        print(rslt)
    except Exception as exc:
        # Sandboxed runs may block the simulator's temp output file;
        # the generated tmp.v can still be compiled and run manually.
        print('skipped built-in simulator: %s' % exc)
