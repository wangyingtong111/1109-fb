from __future__ import absolute_import
from __future__ import print_function
import os
import sys

# the next line can be removed after installation
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))))

from veriloggen import *
import veriloggen.core.vtypes as vtypes
import veriloggen.types.ram as ram
from veriloggen.types.memmove import mkMemmoveDefinition


DATAWIDTH = 32
ADDRWIDTH = 6          # 64 words
MEM_SIZE = 64

# (name, src, dst, length)
SCENARIOS = [
    ('non_overlap', 0, 16, 12),
    ('forward_overlap', 8, 12, 16),
    ('backward_overlap', 20, 16, 16),
    ('identical', 32, 32, 8),
    ('zero_length', 40, 48, 0),
    ('full_window', 0, 0, MEM_SIZE),
]

P_ISSUE = 0
P_WAIT = 1
P_UPDATE = 2
P_VERIFY = 3
PHASE_STEP = 4


def mkMain():
    m = Module('main')
    clk = m.Input('CLK')
    rst = m.Input('RST')

    initvals = [(i * 7 + 3) & 0xffffffff for i in range(MEM_SIZE)]

    # working RAM: port 0 engine read, port 1 engine write, port 2 checker read
    mem = ram.SyncRAM(m, 'mem', clk, DATAWIDTH, ADDRWIDTH, numports=3,
                      initvals=initvals)
    # reference RAM: port 0 read, port 1 write; mirrors software memmove
    ref = ram.SyncRAM(m, 'ref', clk, DATAWIDTH, ADDRWIDTH, numports=2,
                      initvals=initvals)

    uut = mkMemmoveDefinition('memmove_uut', DATAWIDTH, ADDRWIDTH)

    # engine command / status wiring
    start = m.Reg('start', initval=0)
    pause = m.Reg('pause', initval=0)
    src_addr = m.Reg('src_addr', ADDRWIDTH, initval=0)
    dst_addr = m.Reg('dst_addr', ADDRWIDTH, initval=0)
    length_r = m.Reg('length_r', ADDRWIDTH + 1, initval=0)
    mem_size_r = m.Reg('mem_size_r', ADDRWIDTH + 1, initval=MEM_SIZE)
    busy = m.Wire('busy')
    done = m.Wire('done')
    error_w = m.Wire('error')
    progress = m.Wire('progress', ADDRWIDTH + 1)
    raddr = m.Wire('raddr', ADDRWIDTH)
    ren = m.Wire('ren')
    rdata = m.Wire('rdata', DATAWIDTH)
    waddr = m.Wire('waddr', ADDRWIDTH)
    wen = m.Wire('wen')
    wdata = m.Wire('wdata', DATAWIDTH)

    m.Instance(uut, 'uut', params=(),
               ports=[clk, rst, start, pause, src_addr, dst_addr,
                      length_r, mem_size_r, busy, done, error_w, progress,
                      raddr, ren, rdata, waddr, wen, wdata])

    mem.connect(0, raddr, Int(0, DATAWIDTH), ren)
    mem.connect(1, waddr, wdata, wen)
    rdata.assign(mem.rdata(0))

    # reference RAM port controls (all driven from the driver sequence)
    ref_raddr = m.Reg('ref_raddr', ADDRWIDTH, initval=0)
    ref_ren = m.Reg('ref_ren', initval=0)
    ref_waddr = m.Reg('ref_waddr', ADDRWIDTH, initval=0)
    ref_wen = m.Reg('ref_wen', initval=0)
    ref_wdata = m.Reg('ref_wdata', DATAWIDTH, initval=0)
    ref.connect(0, ref_raddr, Int(0, DATAWIDTH), ref_ren)
    ref.connect(1, ref_waddr, ref_wdata, ref_wen)
    ref_rdata = ref.rdata(0)

    # working-RAM checker port controls
    check_addr = m.Reg('check_addr', ADDRWIDTH, initval=0)
    check_ren = m.Reg('check_ren', initval=0)
    mem.connect(2, check_addr, Int(0, DATAWIDTH), check_ren)
    check_rdata = mem.rdata(2)

    phase = m.Reg('phase', 8, initval=0)
    cur_src = m.Reg('cur_src', ADDRWIDTH, initval=0)
    cur_dst = m.Reg('cur_dst', ADDRWIDTH, initval=0)
    cur_len = m.Reg('cur_len', ADDRWIDTH + 1, initval=0)
    cnt = m.Reg('cnt', ADDRWIDTH + 1, initval=0)
    lag = m.Reg('lag', ADDRWIDTH + 1, initval=0)
    all_ok = m.Reg('all_ok', initval=1)

    seq = Seq(m, 'driver_seq', clk, rst)

    for idx, (name, src, dst, length_val) in enumerate(SCENARIOS):
        base = idx * PHASE_STEP

        # issue command
        seq.If(phase == base + P_ISSUE)(
            cur_src(src),
            cur_dst(dst),
            cur_len(length_val),
            src_addr(src),
            dst_addr(dst),
            length_r(length_val),
            start(1),
            cnt(0),
            lag(0),
            phase(base + P_WAIT),
        )

        # wait for engine completion; zero-length completes while staying idle
        seq.If(vtypes.Ands(phase == base + P_WAIT, start))(
            start(0),
            vtypes.If(vtypes.Ors(done, cur_len == 0))(
                cnt(0),
                lag(0),
                ref_wen(0),
                ref_ren(0),
                check_ren(0),
                phase(base + P_UPDATE),
            )
        )

        # refresh expectation window: present source address, then write the
        # data that comes back one cycle later into the destination window
        seq.If(vtypes.Ands(phase == base + P_UPDATE, lag == cur_len))(
            ref_ren(0),
            ref_wen(0),
            cnt(0),
            lag(0),
            phase(base + P_VERIFY),
        ).Elif(phase == base + P_UPDATE)(
            ref_ren(vtypes.Not(cnt == cur_len)),
            ref_raddr(cur_src + cnt),
            vtypes.If(vtypes.Ands(lag > 0, lag <= cur_len))(
                ref_wen(1),
                ref_waddr(cur_dst + lag - 1),
                ref_wdata(ref_rdata),
            ).Else(
                ref_wen(0),
            ),
            vtypes.If(cnt < cur_len)(
                cnt.inc(),
            ),
            vtypes.If(lag < cur_len)(
                lag.inc(),
            ),
        )

        # compare every word; both RAMs return data one cycle after the
        # address is presented, so comparison uses the lagging index
        seq.If(vtypes.Ands(phase == base + P_VERIFY, lag == MEM_SIZE))(
            check_ren(0),
            ref_ren(0),
            cnt(0),
            lag(0),
            phase((idx + 1) * PHASE_STEP),
        ).Elif(phase == base + P_VERIFY)(
            check_ren(vtypes.Not(cnt == MEM_SIZE)),
            ref_ren(vtypes.Not(cnt == MEM_SIZE)),
            check_addr(cnt),
            ref_raddr(cnt),
            vtypes.If(vtypes.Ands(lag > 0,
                                  vtypes.NotEql(check_rdata, ref_rdata)))(
                all_ok(0),
                Systask('display',
                        'mismatch %s addr=%d got=%d exp=%d',
                        name, lag - 1, check_rdata, ref_rdata),
            ),
            vtypes.If(cnt < MEM_SIZE)(
                cnt.inc(),
            ),
            lag.inc(),
        )

    final_phase = len(SCENARIOS) * PHASE_STEP
    seq.If(phase == final_phase)(
        vtypes.If(all_ok)(
            Display('# verify: PASSED')
        ).Else(
            Display('# verify: FAILED')
        ),
        phase(final_phase + 1),
    )

    seq.make_always()

    return m


def mkTest(memimg_name=None):
    m = Module('test')

    main = mkMain()

    ports = m.copy_sim_ports(main)
    clk = ports['CLK']
    rst = ports['RST']

    m.Instance(main, 'uut',
               params=m.connect_params(main),
               ports=m.connect_ports(main))

    simulation.setup_clock(m, clk, hperiod=5)
    init = simulation.setup_reset(m, rst, m.make_reset(), period=100)

    init.add(
        Delay(1000 * 100),
        Systask('finish'),
    )

    return m


def run(filename='tmp.v', simtype='iverilog', outputfile=None):
    if outputfile is None:
        outputfile = os.path.splitext(os.path.basename(__file__))[0] + '.out'

    memimg_name = 'memimg_' + outputfile
    test = mkTest(memimg_name=memimg_name)

    if filename is not None:
        test.to_verilog(filename)

    sim = simulation.Simulator(test, sim=simtype)
    rslt = sim.run(outputfile=outputfile)

    return rslt


if __name__ == '__main__':
    rslt = run(filename='tmp.v')
    print(rslt)
