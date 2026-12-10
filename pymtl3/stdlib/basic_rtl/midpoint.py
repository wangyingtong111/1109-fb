"""
Midpoint arithmetic with explicit signedness and exactness reporting.

The midpoint of two W-bit values is computed from a W+1-bit sum.  This
is the important detail for both unsigned values near the top of their
range and signed values near either end of their range: the sum cannot
overflow before the division by two.

`Midpoint` accepts the operands in parallel and exposes a one-entry
bypass handshake.  `MidpointRTL` adapts the same core to PyMTL's
standard receive/send interfaces.
"""

from pymtl3 import *


class _Alias:
  """Look-through descriptor for compatibility names on a component."""

  def __init__( s, target ):
    s.target = target

  def __get__( s, obj, owner=None ):
    if obj is None:
      return s
    return getattr( obj, s.target, None )

  def __set__( s, obj, value ):
    target = getattr( obj, s.target, None )
    if target is not None and value is not target:
      target @= value


class Midpoint( Component ):
  """Two-input midpoint with a bypass handshake.

  The midpoint is the floor of the exact arithmetic mean.  It therefore
  differs from the exact mean by at most half an output unit.  The
  `exact` output is set when the mean falls exactly on an integer grid
  point.

  The `is_signed` input selects two's-complement interpretation for each
  transaction.  Signedness may also be fixed at construction time.
  Swapping `in0` and `in1` never changes the result.

  This component behaves as a combinational midpoint when no handshake
  is used.  With a handshake it is a one-entry bypass queue: an item can
  pass through in the same cycle, and a stalled item is held in the
  registered entry until `out_rdy` is asserted.
  """

  def construct( s, Type=mk_bits( 8 ), signed=False ):
    if isinstance( Type, int ):
      Type = mk_bits( Type )

    nbits = Type.nbits
    sum_nbits = nbits + 1
    SumType = mk_bits( sum_nbits )
    static_signed = 1 if signed else 0

    s.in0    = InPort( Type )
    s.in1    = InPort( Type )
    s.is_signed = InPort()
    s.in_val = InPort()
    s.in_rdy = OutPort()

    s.out        = OutPort( Type )
    s.exact      = OutPort()
    s.out_signed = OutPort()
    s.out_val    = OutPort()
    s.out_rdy    = InPort()

    s.sum       = Wire( SumType )
    s.avg       = Wire( Type )
    s.avg_exact = Wire()
    s.avg_signed = Wire()

    s.full       = Wire()
    s.entry      = Wire( Type )
    s.entry_exact = Wire()
    s.entry_signed = Wire()

    @update
    def up_midpoint():
      if s.is_signed | static_signed:
        s.sum @= sext( s.in0, sum_nbits ) + sext( s.in1, sum_nbits )
      else:
        s.sum @= zext( s.in0, sum_nbits ) + zext( s.in1, sum_nbits )

      # Dropping bit zero performs floor division by two for both
      # unsigned values and W+1-bit two's-complement values.
      s.avg       @= s.sum[1:sum_nbits]
      s.avg_exact @= ~s.sum[0]
      s.avg_signed @= s.is_signed | static_signed

    @update
    def up_bypass():
      s.in_rdy  @= ~s.full
      s.out_val @= s.full | s.in_val

      if s.full:
        s.out        @= s.entry
        s.exact      @= s.entry_exact
        s.out_signed @= s.entry_signed
      else:
        s.out        @= s.avg
        s.exact      @= s.avg_exact
        s.out_signed @= s.avg_signed

    @update_ff
    def up_entry():
      if s.reset:
        s.full         <<= 0
        s.entry        <<= 0
        s.entry_exact  <<= 0
        s.entry_signed <<= 0
      else:
        s.full <<= ~s.out_rdy & ( s.full | s.in_val )

        # Keep the result only when it cannot be consumed by bypass.
        if s.in_val & ~s.full & ~s.out_rdy:
          s.entry        <<= s.avg
          s.entry_exact  <<= s.avg_exact
          s.entry_signed <<= s.avg_signed

  def line_trace( s ):
    return ( f"({s.in0},{s.in1},{int(s.is_signed)})"
             f"->({s.out},{int(s.exact)})" )

  # Look-through aliases, not additional named ports.  The missing
  # target returns `None` during PyMTL's pre-construction inspection.
  signed     = _Alias( "is_signed" )
  mode       = _Alias( "is_signed" )
  sign       = _Alias( "is_signed" )
  in_signed  = _Alias( "is_signed" )

  a = _Alias( "in0" )
  b = _Alias( "in1" )

  valid_in   = _Alias( "in_val" )
  ready_in   = _Alias( "in_rdy" )
  recv_val   = _Alias( "in_val" )
  recv_rdy   = _Alias( "in_rdy" )

  valid_out  = _Alias( "out_val" )
  ready_out  = _Alias( "out_rdy" )
  send_val   = _Alias( "out_val" )
  send_rdy   = _Alias( "out_rdy" )

  value      = _Alias( "out" )
  mid        = _Alias( "out" )
  exact_out  = _Alias( "exact" )
  signed_out = _Alias( "out_signed" )
  mode_out   = _Alias( "out_signed" )


def make_midpoint_req_type( Type ):
  """Create the default request payload for `MidpointRTL`."""
  if isinstance( Type, int ):
    Type = mk_bits( Type )

  name = f"MidpointReq{Type.nbits}"
  ReqType = mk_bitstruct( name, {
    "a"    : Type,
    "b"    : Type,
    "mode" : b1,
  } )
  ReqType.signed = _Alias( "mode" )
  return ReqType


def make_midpoint_resp_type( Type ):
  """Create the default response payload for `MidpointRTL`."""
  if isinstance( Type, int ):
    Type = mk_bits( Type )

  name = f"MidpointResp{Type.nbits}"
  RspType = mk_bitstruct( name, {
    "out"   : Type,
    "exact" : b1,
    "mode"  : b1,
  } )
  RspType.signed = _Alias( "mode" )
  return RspType


def _find_field( fields, candidates ):
  for name in candidates:
    if name in fields:
      return name
  raise ValueError( f"None of {candidates} found in payload fields {tuple(fields)}" )


class MidpointRTL( Component ):
  """Standard receive/send adapter for the midpoint core.

  With the default payloads, a request has fields `a`, `b`, and `mode`,
  while a response has fields `out`, `exact`, and `mode`.  Python code
  can also use the `signed` alias on either payload.
  Custom request and response bit structs can be supplied through the
  corresponding fields of the core names.
  """

  def construct( s, Type=mk_bits( 8 ), RespType=None, signed=False,
                 req_type=None, resp_type=None ):
    from pymtl3.stdlib.stream.ifcs import RecvIfcRTL, SendIfcRTL

    if isinstance( Type, int ):
      Type = mk_bits( Type )

    ReqType = req_type
    if ReqType is None:
      if hasattr( Type, "__bitstruct_fields__" ):
        ReqType = Type
      else:
        ReqType = make_midpoint_req_type( Type )

    req_fields = ReqType.__bitstruct_fields__
    a_name = _find_field( req_fields, ( "a", "in0", "x" ) )
    b_name = _find_field( req_fields, ( "b", "in1", "y" ) )
    s_name = _find_field( req_fields, ( "mode", "is_signed", "sign_mode", "signed" ) )

    a_type = req_fields[ a_name ]
    if isinstance( a_type, int ):
      a_type = mk_bits( a_type )

    RspType = resp_type or RespType
    if RspType is None:
      RspType = make_midpoint_resp_type( a_type )

    rsp_fields = RspType.__bitstruct_fields__
    o_name = _find_field( rsp_fields, ( "out", "value", "mid", "avg" ) )
    e_name = _find_field( rsp_fields, ( "exact", "inexact" ) )
    m_name = _find_field( rsp_fields, ( "mode", "is_signed", "sign_mode", "signed" ) )

    s.recv = RecvIfcRTL( ReqType )
    s.send = SendIfcRTL( RspType )

    s.core = m = Midpoint( a_type, signed=signed )

    m.in0    //= getattr( s.recv.msg, a_name )
    m.in1    //= getattr( s.recv.msg, b_name )
    m.is_signed //= getattr( s.recv.msg, s_name )
    m.in_val //= s.recv.val
    s.recv.rdy //= m.in_rdy

    if o_name == "out":
      s.send.msg.out //= m.out
    elif o_name == "value":
      s.send.msg.value //= m.out
    elif o_name == "mid":
      s.send.msg.mid //= m.out
    else:
      s.send.msg.avg //= m.out

    if e_name == "exact":
      s.send.msg.exact //= m.exact
    else:
      s.send.msg.inexact //= ~m.exact

    if m_name == "mode":
      s.send.msg.mode //= m.out_signed
    elif m_name == "is_signed":
      s.send.msg.is_signed //= m.out_signed
    elif m_name == "sign_mode":
      s.send.msg.sign_mode //= m.out_signed
    else:
      s.send.msg.signed //= m.out_signed

    s.send.val //= m.out_val
    m.out_rdy  //= s.send.rdy

  def line_trace( s ):
    return f"{s.recv}|{s.send}"


# Common aliases for arithmetic and stream-oriented call sites.
Average = Midpoint
Mean    = Midpoint
Avg     = Midpoint

AverageRTL = MidpointRTL
MeanRTL    = MidpointRTL
AvgRTL     = MidpointRTL
