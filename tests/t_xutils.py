import unittest

import py_misc_utils.utils as pyu

import pyxhdl as X
from pyxhdl import xlib as XL
from pyxhdl import xutils as XU

import test_utils as tu


class SnapTest(X.Entity):

  PORTS = 'A, B, =XOUT'

  @X.hdl_process(sens='A, B')
  def run():
    snap_value = XU.snap(A + B)

    XOUT = snap_value


class SelectTest(X.Entity):

  PORTS = 'A, =XOUT'

  @X.hdl_process(sens='A')
  def run():
    s1 = XU.select(A, range(0, A.dtype.nbits, 2))
    s2 = XU.select(A, range(1, A.dtype.nbits, 2))

    XOUT = s1 @ s2


class SplitTest(X.Entity):

  PORTS = 'A, =XOUT'

  @X.hdl_process(sens='A')
  def run():
    s1, s2, s3 = XU.split(A, 4, 5, A.dtype.nbits - 10, base=1)

    XOUT = s3 @ s1 @ s2


class ReadTest(X.Entity):

  PORTS = 'A, IDX, =XOUT, =XSTAT'

  @X.hdl_process(sens='A, IDX')
  def run():
    value, status = XU.read(A, IDX)

    XOUT = value
    XSTAT = status


class ReadPendingTest(X.Entity):

  PORTS = 'A, IDX, PRESENT, =XOUT, =XSTAT'

  @X.hdl_process(sens='A, IDX, PRESENT')
  def run():
    value, status = XU.read(A, IDX, valid=PRESENT)

    XOUT = value
    XSTAT = status


class ReadNestedTest(X.Entity):

  PORTS = 'A, ROW, COL, =XOUT, =XSTAT'

  @X.hdl_process(sens='A, ROW, COL')
  def run():
    value, status = XU.read(A, ROW, COL)

    XOUT = value
    XSTAT = status


class ReadTwoArraysTest(X.Entity):

  PORTS = 'A, B, IDX, =XOUTA, =XOUTB, =XSTA, =XSTB'

  @X.hdl_process(sens='A, B, IDX')
  def run():
    va, sa = XU.read(A, IDX)
    vb, sb = XU.read(B, IDX)

    XOUTA = va
    XOUTB = vb
    XSTA = sa
    XSTB = sb


class ReadStaticOutOfRangeTest(X.Entity):

  PORTS = 'A, =XOUT, =XSTAT'

  @X.hdl_process(sens='A')
  def run():
    value, status = XU.read(A, 7)

    XOUT = value
    XSTAT = status


class ReadSignedIndexTest(X.Entity):

  PORTS = 'A, IDX, =XOUT, =XSTAT'

  @X.hdl_process(sens='A, IDX')
  def run():
    value, status = XU.read(A, IDX)

    XOUT = value
    XSTAT = status


class ReadBitsMaskTest(X.Entity):

  PORTS = 'A, IDX, PRESENT, =XOUT, =XSTAT'

  @X.hdl_process(sens='A, IDX, PRESENT')
  def run():
    value, status = XU.read(A, IDX, valid=PRESENT)

    XOUT = value
    XSTAT = status


class ReadStatusTest(X.Entity):

  PORTS = 'A, IDX, =XSTAT'

  @X.hdl_process(sens='A, IDX')
  def run():
    XSTAT = XU.read_status(A, IDX)


class ReadDefaultTest(X.Entity):

  PORTS = 'A, IDX, =XOUT, =XSTAT'

  @X.hdl_process(sens='A, IDX')
  def run():
    value, status = XU.read(A, IDX, defval=0xAA)

    XOUT = value
    XSTAT = status


class TestXUtils(unittest.TestCase):

  def test_snap(self):
    inputs = dict(
      A=X.mkwire(X.UINT8),
      B=X.mkwire(X.UINT8),
      XOUT=X.mkreg(X.UINT8),
    )

    tu.run(self, tu.test_name(self, pyu.fname()), SnapTest, inputs)

  def test_select(self):
    inputs = dict(
      A=X.mkwire(X.Bits(32)),
      XOUT=X.mkreg(X.Bits(32)),
    )

    tu.run(self, tu.test_name(self, pyu.fname()), SelectTest, inputs)

  def test_split(self):
    inputs = dict(
      A=X.mkwire(X.Bits(32)),
      XOUT=X.mkreg(X.Bits(32)),
    )

    tu.run(self, tu.test_name(self, pyu.fname()), SplitTest, inputs)

  def test_read(self):
    inputs = dict(
      A=X.mkwire(X.mkarray(X.UINT8, 3)),
      IDX=X.mkwire(X.Uint(2)),
      XOUT=X.mkreg(X.UINT8),
      XSTAT=X.mkreg(X.Uint(XU.READ_STATUS_BITS)),
    )

    tu.run(self, tu.test_name(self, pyu.fname()), ReadTest, inputs)

  def test_read_pending(self):
    inputs = dict(
      A=X.mkwire(X.mkarray(X.UINT8, 3)),
      IDX=X.mkwire(X.Uint(2)),
      PRESENT=X.mkwire(X.mkarray(X.BOOL, 3)),
      XOUT=X.mkreg(X.UINT8),
      XSTAT=X.mkreg(X.Uint(XU.READ_STATUS_BITS)),
    )

    tu.run(self, tu.test_name(self, pyu.fname()), ReadPendingTest, inputs)

  def test_read_nested(self):
    inputs = dict(
      A=X.mkwire(X.mkarray(X.UINT8, 2, 3)),
      ROW=X.mkwire(X.Uint(1)),
      COL=X.mkwire(X.Uint(2)),
      XOUT=X.mkreg(X.UINT8),
      XSTAT=X.mkreg(X.Uint(XU.READ_STATUS_BITS)),
    )

    tu.run(self, tu.test_name(self, pyu.fname()), ReadNestedTest, inputs)

  def test_read_two_arrays(self):
    inputs = dict(
      A=X.mkwire(X.mkarray(X.UINT8, 3)),
      B=X.mkwire(X.mkarray(X.UINT8, 5)),
      IDX=X.mkwire(X.Uint(3)),
      XOUTA=X.mkreg(X.UINT8),
      XOUTB=X.mkreg(X.UINT8),
      XSTA=X.mkreg(X.Uint(XU.READ_STATUS_BITS)),
      XSTB=X.mkreg(X.Uint(XU.READ_STATUS_BITS)),
    )

    tu.run(self, tu.test_name(self, pyu.fname()), ReadTwoArraysTest, inputs)

  def test_read_static_out_of_range(self):
    inputs = dict(
      A=X.mkwire(X.mkarray(X.UINT8, 4)),
      XOUT=X.mkreg(X.UINT8),
      XSTAT=X.mkreg(X.Uint(XU.READ_STATUS_BITS)),
    )

    tu.run(self, tu.test_name(self, pyu.fname()), ReadStaticOutOfRangeTest, inputs)

  def test_read_signed_index(self):
    inputs = dict(
      A=X.mkwire(X.mkarray(X.UINT8, 3)),
      IDX=X.mkwire(X.Sint(3)),
      XOUT=X.mkreg(X.UINT8),
      XSTAT=X.mkreg(X.Uint(XU.READ_STATUS_BITS)),
    )

    tu.run(self, tu.test_name(self, pyu.fname()), ReadSignedIndexTest, inputs)

  def test_read_bits_mask(self):
    inputs = dict(
      A=X.mkwire(X.mkarray(X.UINT8, 3)),
      IDX=X.mkwire(X.Uint(2)),
      PRESENT=X.mkwire(X.Bits(3)),
      XOUT=X.mkreg(X.UINT8),
      XSTAT=X.mkreg(X.Uint(XU.READ_STATUS_BITS)),
    )

    tu.run(self, tu.test_name(self, pyu.fname()), ReadBitsMaskTest, inputs)

  def test_read_status(self):
    inputs = dict(
      A=X.mkwire(X.mkarray(X.UINT8, 3)),
      IDX=X.mkwire(X.Uint(2)),
      XSTAT=X.mkreg(X.Uint(XU.READ_STATUS_BITS)),
    )

    tu.run(self, tu.test_name(self, pyu.fname()), ReadStatusTest, inputs)

  def test_read_default(self):
    inputs = dict(
      A=X.mkwire(X.mkarray(X.UINT8, 3)),
      IDX=X.mkwire(X.Uint(2)),
      XOUT=X.mkreg(X.UINT8),
      XSTAT=X.mkreg(X.Uint(XU.READ_STATUS_BITS)),
    )

    tu.run(self, tu.test_name(self, pyu.fname()), ReadDefaultTest, inputs)

