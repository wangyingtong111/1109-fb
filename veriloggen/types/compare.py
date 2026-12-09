from __future__ import absolute_import
from __future__ import print_function

import veriloggen.core.vtypes as vtypes
from veriloggen.core import module
from .skidbuffer import SkidBuffer


def _sign_extend(m, value, width, signed, prefix):
    """Reinterpret *value* as a *width*-bit fixed-point code.

    The original signedness is honored: a signed operand is sign extended,
    while an unsigned operand is zero extended, so a negative code can never
    be confused with a large unsigned magnitude.
    """
    src_width = vtypes.get_width(value)
    if src_width is None:
        src_width = 1
    if width <= src_width:
        return value
    ext_width = width - src_width
    sign_bit = vtypes.Slice(value, src_width - 1, src_width - 1)
    fill = vtypes.Mux(signed,
                      vtypes.Repeat(sign_bit, ext_width),
                      vtypes.Repeat(vtypes.Int(0, width=1), ext_width))
    return vtypes.Cat(fill, value)


class FixedCompare(object):
    """Streaming fixed-point comparator with run-time scale metadata.

    Each accepted transaction carries its own fixed-point format
    (fractional point position and signedness) for both operands, so the
    scale can change between beats and every already accepted beat keeps
    the interpretation it arrived with.

    Outputs, registered once and protected by a skid buffer, are:
      * lt / gt : strict direction, mutually exclusive with equal
      * eq      : the aligned values represent the same quantity
      * select  : which operand is the selected source (0 = left)
      * value   : raw code of the selected source
      * ovalid  : output valid flag
    """

    def __init__(self, m, name, clk, rst,
                 ldata, rdata,
                 lpoint, rpoint,
                 lsigned, rsigned,
                 ivalid, oready,
                 point_width=8, select_when_equal=0,
                 with_skid=True, prefix=None):

        if prefix is None:
            prefix = name

        self.m = m
        self.clk = clk
        self.rst = rst

        lwidth = vtypes.get_width(ldata) or 1
        rwidth = vtypes.get_width(rdata) or 1
        max_data_width = max(lwidth, rwidth)

        # Align on the finer scale. The operand with the smaller point is
        # shifted left by at most point_width-1 positions; a single guard bit
        # keeps every shifted, sign-extended code representable. This stays
        # within roughly twice the wider operand, matching the resource budget.
        max_shift = 2 ** point_width - 1
        common_width = max_data_width + max_shift + 1

        # ---- combinational alignment on the common signed scale ---------
        lext = m.TmpWire(common_width, signed=True,
                         prefix=prefix + '_lext')
        rext = m.TmpWire(common_width, signed=True,
                         prefix=prefix + '_rext')
        lext.assign(_sign_extend(m, ldata, common_width, lsigned, prefix))
        rext.assign(_sign_extend(m, rdata, common_width, rsigned, prefix))

        lshift = m.TmpWire(point_width, prefix=prefix + '_lshift')
        rshift = m.TmpWire(point_width, prefix=prefix + '_rshift')
        lshift.assign(vtypes.Mux(rpoint > lpoint, rpoint - lpoint,
                                 vtypes.Int(0, width=point_width)))
        rshift.assign(vtypes.Mux(lpoint > rpoint, lpoint - rpoint,
                                 vtypes.Int(0, width=point_width)))

        laligned = m.TmpWire(common_width, signed=True,
                             prefix=prefix + '_laligned')
        raligned = m.TmpWire(common_width, signed=True,
                             prefix=prefix + '_raligned')
        laligned.assign(vtypes.Sll(lext, lshift))
        raligned.assign(vtypes.Sll(rext, rshift))

        eq_w = m.TmpWire(prefix=prefix + '_eq_comb')
        lt_w = m.TmpWire(prefix=prefix + '_lt_comb')
        gt_w = m.TmpWire(prefix=prefix + '_gt_comb')
        eq_w.assign(laligned == raligned)
        lt_w.assign(laligned < raligned)
        gt_w.assign(laligned > raligned)

        sel_w = m.TmpWire(prefix=prefix + '_select_comb')
        if select_when_equal == 0:
            sel_w.assign(vtypes.Mux(laligned < raligned, 1, 0))
        else:
            sel_w.assign(vtypes.Mux(laligned > raligned, 0, 1))

        # The delivered value is the selected operand's raw code, kept in its
        # original bit pattern and zero-packed to the wider data width.
        value_width = max_data_width
        lpack = m.TmpWire(value_width, prefix=prefix + '_lpack')
        rpack = m.TmpWire(value_width, prefix=prefix + '_rpack')
        lpack.assign(_sign_extend(m, ldata, value_width, False,
                                  prefix + '_lpack'))
        rpack.assign(_sign_extend(m, rdata, value_width, False,
                                  prefix + '_rpack'))
        value_w = m.TmpWire(value_width, prefix=prefix + '_value_comb')
        value_w.assign(vtypes.Mux(sel_w, rpack, lpack))

        # ---- one-cycle registered stage: fixed comparison latency -------
        stage_valid = m.TmpReg(prefix=prefix + '_stage_valid', initval=0)
        stage_eq = m.TmpReg(prefix=prefix + '_stage_eq', initval=0)
        stage_lt = m.TmpReg(prefix=prefix + '_stage_lt', initval=0)
        stage_gt = m.TmpReg(prefix=prefix + '_stage_gt', initval=0)
        stage_sel = m.TmpReg(prefix=prefix + '_stage_select', initval=0)
        stage_value = m.TmpReg(value_width, signed=False,
                               prefix=prefix + '_stage_value', initval=0)

        if not with_skid:
            stage_take = m.TmpWire(prefix=prefix + '_stage_take')
            stage_take.assign(1)
            iready_w = m.TmpWire(prefix=prefix + '_iready')
            iready_w.assign(1)
            self.ovalid = stage_valid
            self.eq = stage_eq
            self.lt = stage_lt
            self.gt = stage_gt
            self.select = stage_sel
            self.value = stage_value
            self.iready = iready_w
        else:
            # ---- skid buffer: pause without dropping or duplicating ----
            # The skid buffer is instantiated first so its input-side ready
            # governs the registered stage; the two buffers together absorb
            # a downstream stall without losing or repeating a beat.
            sb = SkidBuffer(m, clk, rst,
                            stage_valid, oready,
                            stage_eq, stage_lt, stage_gt,
                            stage_sel, stage_value,
                            prefix=prefix + '_skid')

            stage_take = m.TmpWire(prefix=prefix + '_stage_take')
            stage_take.assign(vtypes.Ors(vtypes.Not(stage_valid), sb.ready))

            iready_w = m.TmpWire(prefix=prefix + '_iready')
            iready_w.assign(stage_take)

            self.iready = iready_w
            self.ovalid = sb.valid
            # Payload order mirrors the s_values argument order.
            self.eq = sb.values[0]
            self.lt = sb.values[1]
            self.gt = sb.values[2]
            self.select = sb.values[3]
            self.value = sb.values[4]

        from veriloggen.seq.seq import TmpSeq
        seq = TmpSeq(m, clk, rst, prefix=prefix + '_stage_seq')

        seq.If(stage_take)(
            stage_valid(ivalid),
            stage_eq(eq_w),
            stage_lt(lt_w),
            stage_gt(gt_w),
            stage_sel(sel_w),
            stage_value(value_w),
        )


def mkFixedCompare(name='fixedcompare',
                   lwidth=16, rwidth=16,
                   point_width=8,
                   select_when_equal=0):
    """Construct a standalone, port-based fixed-point comparator module."""
    m = module.Module(name)

    clk = m.Input('CLK')
    rst = m.Input('RST')

    ivalid = m.Input('ivalid')
    iready = m.Output('iready')
    ovalid = m.Output('ovalid')
    oready = m.Input('oready')

    ldata = m.Input('ldata', lwidth)
    rdata = m.Input('rdata', rwidth)
    lpoint = m.Input('lpoint', point_width)
    rpoint = m.Input('rpoint', point_width)
    lsigned = m.Input('lsigned')
    rsigned = m.Input('rsigned')

    eq = m.Output('eq')
    lt = m.Output('lt')
    gt = m.Output('gt')
    select = m.Output('select')
    value_width = max(lwidth, rwidth)
    value = m.Output('value', value_width)

    cmp_ = FixedCompare(m, name + '_core', clk, rst,
                        ldata, rdata,
                        lpoint, rpoint,
                        lsigned, rsigned,
                        ivalid, oready,
                        point_width=point_width,
                        select_when_equal=select_when_equal)

    m.Assign(iready(cmp_.iready))
    m.Assign(ovalid(cmp_.ovalid))
    m.Assign(eq(cmp_.eq))
    m.Assign(lt(cmp_.lt))
    m.Assign(gt(cmp_.gt))
    m.Assign(select(cmp_.select))
    m.Assign(value(cmp_.value))

    return m
