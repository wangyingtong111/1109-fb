"""Tests for the midpoint arithmetic and its elastic wrapper."""

import pytest

from pymtl3 import *

from ..midpoint import (
    Midpoint,
    MidpointRTL,
    make_midpoint_req_type,
    make_midpoint_resp_type,
)


def floor_mean( a, b, nbits, signed ):
  total = a + b
  if signed:
    if a >= 1 << ( nbits - 1 ):
      a -= 1 << nbits
    if b >= 1 << ( nbits - 1 ):
      b -= 1 << nbits
    total = a + b
  return total // 2


def as_uint( value, nbits ):
  return int( value ) & ( ( 1 << nbits ) - 1 )


def test_midpoint_unsigned_high_end_and_commutes():
  dut = Midpoint( mk_bits( 8 ) )
  dut.elaborate()
  dut.apply( DefaultPassGroup() )
  dut.sim_reset()

  for a, b in [ ( 0xFF, 0xFE ), ( 0xFF, 0xFF ), ( 0xFD, 0xFF ) ]:
    dut.in0 @= a
    dut.in1 @= b
    dut.sim_tick()
    expected = ( a + b ) // 2
    assert as_uint( dut.out, 8 ) == expected
    assert dut.exact == (( a + b ) & 1 == 0)
    assert dut.out_signed == 0

    dut.in0 @= b
    dut.in1 @= a
    dut.sim_tick()
    assert as_uint( dut.out, 8 ) == expected


def test_midpoint_signed_edges_and_exactness():
  dut = Midpoint( mk_bits( 8 ), signed=True )
  dut.elaborate()
  dut.apply( DefaultPassGroup() )
  dut.sim_reset()

  cases = [
    ( 0x7F, 0x7F ),
    ( 0x80, 0x80 ),
    ( 0x80, 0x7F ),
    ( 0xFF, 0x00 ),
    ( 0xFF, 0x01 ),
    ( 0x80, 0xFF ),
  ]

  for a, b in cases:
    signed_a = a - 256 if a & 0x80 else a
    signed_b = b - 256 if b & 0x80 else b
    dut.in0 @= a
    dut.in1 @= b
    dut.sim_tick()
    assert as_uint( dut.out, 8 ) == floor_mean( signed_a, signed_b, 8, True ) & 0xFF
    assert dut.exact == (( signed_a + signed_b ) & 1 == 0)
    assert dut.out_signed == 1


def test_midpoint_signed_16bit_edges_and_zero_crossing():
  dut = Midpoint( mk_bits( 16 ), signed=True )
  dut.elaborate()
  dut.apply( DefaultPassGroup() )
  dut.sim_reset()

  cases = [
    ( 0x7FFF, 0x7FFF ),
    ( 0x8000, 0x8000 ),
    ( 0x8000, 0xFFFF ),
    ( 0x7FFF, 0x8000 ),
    ( 0xFFFF, 0x0001 ),
  ]

  for a, b in cases:
    signed_a = a - 65536 if a & 0x8000 else a
    signed_b = b - 65536 if b & 0x8000 else b
    dut.in0 @= a
    dut.in1 @= b
    dut.sim_tick()
    assert as_uint( dut.out, 16 ) == floor_mean( signed_a, signed_b, 16, True ) & 0xFFFF
    assert dut.exact == (( signed_a + signed_b ) & 1 == 0)
    assert dut.out_signed == 1


def test_midpoint_per_transaction_mode_and_stall_stability():
  dut = Midpoint( mk_bits( 8 ) )
  dut.elaborate()
  dut.apply( DefaultPassGroup() )
  dut.sim_reset()

  # Fill the single entry with one signed transaction and stall it.
  dut.in0 @= 0x81
  dut.in1 @= 0x81
  dut.signed @= 1
  dut.in_val @= 1
  dut.out_rdy @= 0
  dut.sim_tick()
  assert dut.out_val == 1
  assert as_uint( dut.out, 8 ) == 0x81
  assert dut.exact == 1
  assert dut.out_signed == 1
  assert dut.in_rdy == 0

  # A new unsigned transaction must not disturb the accepted result.
  dut.in0 @= 0x01
  dut.in1 @= 0x02
  dut.mode @= 0
  dut.in_val @= 1
  dut.sim_tick()
  assert as_uint( dut.out, 8 ) == 0x81
  assert dut.exact == 1
  assert dut.out_signed == 1

  # Consume the held item; the next item can bypass on the next cycle.
  dut.out_rdy @= 1
  dut.sim_tick()
  dut.in_val @= 0
  dut.sim_tick()
  assert as_uint( dut.out, 8 ) == 1
  assert dut.exact == 0
  assert dut.out_signed == 0


def test_midpoint_mode_change_has_full_throughput():
  dut = Midpoint( mk_bits( 8 ) )
  dut.elaborate()
  dut.apply( DefaultPassGroup() )
  dut.sim_reset()

  dut.in_val @= 1
  dut.out_rdy @= 1

  inputs = [
    ( 0x00, 0x01, 0 ),
    ( 0x81, 0x81, 1 ),
    ( 0xFF, 0xFF, 0 ),
    ( 0x00, 0xFF, 1 ),
  ]

  for a, b, mode in inputs:
    dut.in0 @= a
    dut.in1 @= b
    dut.signed @= mode
    dut.sim_tick()
    assert dut.out_val == 1
    assert as_uint( dut.out, 8 ) == (
      floor_mean( a, b, 8, bool( mode ) ) & 0xFF
    )
    assert dut.exact == ( ( a + b ) & 1 == 0 )
    assert dut.out_signed == mode


@pytest.mark.parametrize( "nbits", [ 8, 16 ] )
def test_midpoint_rtl_stream( nbits ):
  Type = mk_bits( nbits )
  Req = make_midpoint_req_type( Type )
  Rsp = make_midpoint_resp_type( Type )
  dut = MidpointRTL( Type )
  dut.elaborate()
  dut.apply( DefaultPassGroup() )
  dut.sim_reset()

  req = Req( 0, 0, 0 )
  req.a = ( 1 << nbits ) - 1
  req.b = ( 1 << nbits ) - 2
  dut.recv.val @= 1
  dut.recv.msg @= req
  dut.send.rdy @= 1
  dut.sim_tick()

  assert int( dut.send.msg.out ) == req.a // 2 + req.b // 2 + (( req.a & req.b ) & 1)
  assert dut.send.msg.exact == 0
  assert dut.send.msg.signed == 0
