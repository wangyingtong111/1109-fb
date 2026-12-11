"""
#=========================================================================
# MemIfcs
#=========================================================================
#
# Author: Shunning Jiang
# Date  : May 18, 2019
"""
from collections import deque

from greenlet import greenlet

from pymtl3 import *
from pymtl3.stdlib.connects import connect_pairs
from pymtl3.stdlib.ifcs import (
  MasterIfcCL,
  MasterIfcRTL,
  MinionIfcCL,
  MinionIfcRTL,
  RecvCL2SendRTL,
  RecvRTL2SendCL,
)

from .MemMsg import MemMsgType, mk_mem_msg


class MemByteRangeError( ValueError ):
  """A functional memory span cannot be encoded by the MemMsg length field."""


def mem_word_bytes( ReqType ):
  """Number of bytes carried by one full MemReq/MemResp data word."""
  return int( ReqType.data_nbits ) // 8


def encode_mem_len( nbytes, data_nbits ):
  """Encode a functional byte count using the historical MemMsg convention.

  The wire ``len`` field is deliberately tiny.  Its zero value is the
  original reserved encoding for one complete data word (``data_nbits/8``
  bytes); ordinary narrow lengths are encoded directly.  Thus a functional
  zero-byte request must not be folded into the reserved full-word code,
  and a span larger than one word is rejected instead of being truncated.
  """
  word_bytes = int( data_nbits ) // 8
  nbytes    = int( nbytes )

  if nbytes == word_bytes:
    return 0
  if 1 <= nbytes < word_bytes:
    return nbytes
  if nbytes == 0:
    raise MemByteRangeError(
      "zero-byte access is not a distinct MemMsg length encoding: "
      f"wire len=0 is reserved for a {word_bytes}-byte full-word access" )
  raise MemByteRangeError(
    f"memory span of {nbytes} bytes exceeds one {word_bytes}-byte data word; "
    "the truncated low length bits must not be accepted as a narrow access" )


def decode_mem_len( wire_len, data_nbits ):
  """Decode a wire ``len`` field using the historical zero-reserved convention."""
  word_bytes = int( data_nbits ) // 8
  wire_len   = int( wire_len )
  if wire_len == 0:
    return word_bytes
  if 1 <= wire_len < word_bytes:
    return wire_len
  raise MemByteRangeError(
    f"unsupported MemMsg length code {wire_len} for a {word_bytes}-byte word" )


def plan_mem_byte_chunks( addr, nbytes, data_nbits, data=0 ):
  """Split a legal logical byte span into aligned physical word chunks.

  Each returned chunk is contained in one power-of-two word boundary.  The
  ``mask`` is the physical byte-enable mask inside that word; ``payload``
  contains the chunk's logical bytes in the same low-byte-first order used
  by PyMTL's byte-addressable FL memory.
  """
  word_bytes = int( data_nbits ) // 8
  nbytes     = int( nbytes )
  addr       = int( addr )
  data       = int( data )
  encode_mem_len( nbytes, data_nbits )

  if word_bytes & ( word_bytes - 1 ):
    raise MemByteRangeError( f"unsupported non-power-of-two memory word width {word_bytes}" )

  chunks   = []
  consumed = 0

  while consumed < nbytes:
    cur_addr  = addr + consumed
    word_base = cur_addr - ( cur_addr & ( word_bytes - 1 ) )
    lane      = cur_addr - word_base
    end_addr  = min( addr + nbytes, word_base + word_bytes )
    length    = end_addr - cur_addr

    mask    = ( ( 1 << length ) - 1 ) << lane
    payload = 0
    for j in range( length ):
      logical_byte = ( data >> ( 8 * ( consumed + j ) ) ) & 0xff
      payload     |= logical_byte << ( 8 * j )

    chunks.append( {
      "addr"          : cur_addr,
      "word_addr"     : word_base,
      "lane"          : lane,
      "length"        : length,
      "mask"          : mask,
      "wire_len"      : encode_mem_len( length, data_nbits ),
      "payload"       : payload,
      "logical_start" : consumed,
    } )
    consumed += length

  return chunks


class MemMasterIfcFL( Interface ):
  def construct( s, ReqType=None, RespType=None ):
    s.read  = CallerIfcFL()
    s.write = CallerIfcFL()
    s.amo   = CallerIfcFL()

  def __str__( s ):
    return f"r{s.read}|w{s.write}|a{s.amo}"

  def connect( s, other, parent ):
    if isinstance( other, MemMinionIfcCL ):
      m = MemIfcFL2CLAdapter( other.ReqType, other.RespType )

      if hasattr( parent, "MemIfcFL2CL_count" ):
        count = parent.MemIfcFL2CL_count
        setattr( parent, "MemIfcFL2CL_" + str( count ), m )
      else:
        parent.MemIfcFL2CL_count = 0
        parent.MemIfcFL2CL_0 = m

      connect_pairs(
        s,       m.left,
        m.right, other,
      )
      parent.MemIfcFL2CL_count += 1
      return True

    elif isinstance( other, MemMinionIfcRTL ):
      m = MemIfcFL2RTLAdapter( other.ReqType, other.RespType )

      if hasattr( parent, "MemIfcFL2RTL_count" ):
        count = parent.MemIfcFL2RTL_count
        setattr( parent, "MemIfcFL2RTL_" + str( count ), m )
      else:
        parent.MemIfcFL2RTL_count = 0
        parent.MemIfcFL2RTL_0 = m

      connect_pairs(
        s,       m.left,
        m.right, other,
      )
      parent.MemIfcFL2RTL_count += 1
      return True

    return False

class MemMinionIfcFL( Interface ):
  def construct( s, read=None, write=None, amo=None ):
    s.read  = CalleeIfcFL( method=read )
    s.write = CalleeIfcFL( method=write )
    s.amo   = CalleeIfcFL( method=amo )

  def __str__( s ):
    return f"r{s.read}|w{s.write}|a{s.amo}"

  def connect( s, other, parent ):
    if isinstance( other, MemMasterIfcCL ):
      m = MemIfcCL2FLAdapter( other.ReqType, other.RespType )

      if hasattr( parent, "MemIfcCL2FL_count" ):
        count = parent.MemIfcCL2FL_count
        setattr( parent, "MemIfcCL2FL_" + str( count ), m )
      else:
        parent.MemIfcCL2FL_count = 0
        parent.MemIfcCL2FL_0 = m

      connect_pairs(
        other,   m.left,
        m.right, other,
      )
      parent.MemIfcCL2FL_count += 1
      return True

    elif isinstance( other, MemMasterIfcRTL ):
      m = MemIfcRTL2FLAdapter( other.ReqType, other.RespType )

      if hasattr( parent, "MemIfcRTL2FL_count" ):
        count = parent.MemIfcRTL2FL_count
        setattr( parent, "MemIfcRTL2FL_" + str( count ), m )
      else:
        parent.MemIfcRTL2FL_count = 0
        parent.MemIfcRTL2FL_0 = m

      connect_pairs(
        other,   m.left,
        m.right, s,
      )
      parent.MemIfcRTL2FL_count += 1
      return True

    return False

class MemMasterIfcCL( MasterIfcCL ): pass

class MemMinionIfcCL( MinionIfcCL ): pass

class MemMasterIfcRTL( MasterIfcRTL ): pass

class MemMinionIfcRTL( MinionIfcRTL ): pass

class MemIfcCL2FLAdapter( Component ):

  def recv_rdy( s ):
    return s.entry is None

  def recv( s, msg ):
    assert s.entry is None
    s.entry = msg

  def construct( s, ReqType, RespType ):
    s.left  = MemMinionIfcCL( ReqType, RespType, s.recv, s.recv_rdy )
    s.right = MemMasterIfcFL()
    s.entry = None

    @update_once
    def up_memifc_cl_fl_blk():

      if s.entry is not None and s.left.resp.rdy():

        # Dequeue memory request message

        req     = s.entry
        s.entry = None

        len_ = decode_mem_len( req.len, ReqType.data_nbits )

        if   req.type_ == MemMsgType.READ:
          resp = RespType( req.type_, req.opaque, 0, req.len,
                             s.right.read( req.addr, len_ ) )

        elif req.type_ == MemMsgType.WRITE:
          s.right.write( req.addr, len_, req.data )
          # FIXME do we really set len=0 in response when doing subword wr?
          # resp = RespTypees( req.type_, req.opaque, 0, req.len, 0 )
          resp = RespType( req.type_, req.opaque, 0, 0, 0 )

        else: # AMOS
          resp = RespType( req.type_, req.opaque, 0, req.len,
             s.right.amo( req.type_, req.addr, len_, req.data ) )

        # Make line trace look better since s.right might get blocked
        assert s.left.resp.rdy()
        s.left.resp( resp )

    s.add_constraints(
      M(s.left.req) < U(up_memifc_cl_fl_blk), # bypass behavior
    )

class MemIfcFL2CLAdapter( Component ):

  def read( s, addr, nbytes ):

    # TODO refactor this greenlet stuff into some utility API
    while not s.right.req.rdy():
      greenlet.getcurrent().parent.switch(0)

    s.right.req( s.create_req( MemMsgType.READ, 0, addr, nbytes ) )

    while s.entry is None:
      greenlet.getcurrent().parent.switch(0)

    ret = s.entry.data[0:nbytes<<3]
    s.entry = None
    return ret

  def write( s, addr, nbytes, data ):

    while not s.right.req.rdy():
      greenlet.getcurrent().parent.switch(0)

    s.right.req( s.create_req( MemMsgType.WRITE, 0, addr, nbytes, data ) )

    while s.entry is None:
      greenlet.getcurrent().parent.switch(0)

    s.entry = None

  def amo( s, amo, addr, nbytes, data ):

    while not s.right.req.rdy():
      greenlet.getcurrent().parent.switch(0)

    s.right.req( s.create_req( amo, 0, addr, nbytes, data ) )

    while s.entry is None:
      greenlet.getcurrent().parent.switch(0)

    ret = s.entry.data
    s.entry = None
    return ret

  def recv_rdy( s ):
    return s.entry is None

  def recv( s, msg ):
    assert s.entry is None
    s.entry = msg

  def construct( s, ReqType, RespType ):
    s.entry = None # store response

    s.ReqType  = ReqType
    s.RespType = RespType

    Tlen  = ReqType.get_field_type('len')
    Tdata = ReqType.get_field_type('data')
    # Use create_req to handle type mismatch.  Do not use trunc_int on the
    # length: truncation made 4 bytes encode as the reserved zero/full-word
    # code and made 5 bytes alias the legal one-byte encoding.
    def create_req( a, b, c, d, e=0 ):
      wire_len = encode_mem_len( d, ReqType.data_nbits )
      return ReqType( a, b, c, Tlen( wire_len, trunc_int=False ), Tdata( int(e) ) )

    s.create_req = create_req

    s.left  = MemMinionIfcFL( read=s.read, write=s.write, amo=s.amo )
    s.right = MemMasterIfcCL( ReqType, RespType, s.recv, s.recv_rdy )

    s.add_constraints(
      M(s.left.read)  == M(s.right.req),
      M(s.left.write) == M(s.right.req),
      M(s.left.amo)   == M(s.right.req),
      M(s.left.read)  >  M(s.right.resp), # Comb behavior
      M(s.left.write) >  M(s.right.resp), # Comb behavior
      M(s.left.amo)   >  M(s.right.resp), # Comb behavior
    )

#-------------------------------------------------------------------------
# RTL/FL adapters
#-------------------------------------------------------------------------

class MemIfcRTL2FLAdapter( Component ):

  def construct( s, ReqType, RespType ):
    s.left  = MemMinionIfcRTL( ReqType, RespType )
    s.right = MemMasterIfcFL()

    @update_once
    def up_memifc_rtl_fl_blk():

      if s.left.req.en and s.left.resp.rdy:

        req = s.left.req.msg
        nbytes = decode_mem_len( req.len, ReqType.data_nbits )

        if req.type_ == MemMsgType.READ:
          read_data = s.right.read( req.addr, nbytes )
          resp = RespType( req.type_, req.opaque, 0, req.len,
                           zext( Bits( nbytes << 3, int( read_data ) ),
                                 ReqType.data_nbits ) )

        elif req.type_ == MemMsgType.WRITE:
          s.right.write( req.addr, nbytes, req.data[0 : nbytes << 3] )
          resp = RespType( req.type_, req.opaque, 0, req.len, 0 )

        else: # AMOs
          amo_data = s.right.amo( req.type_, req.addr, nbytes,
                                  req.data[0 : nbytes << 3] )
          resp = RespType( req.type_, req.opaque, 0, req.len,
                           zext( Bits( nbytes << 3, int( amo_data ) ),
                                 ReqType.data_nbits ) )

        s.left.resp.en  = Bits1(1)
        s.left.resp.msg = resp

    @update
    def up_memifc_rtl_fl_rdy():
      s.left.req.rdy = s.left.resp.rdy

class MemIfcFL2RTLAdapter( Component ):
  """Bounded byte-ticket adapter from blocking FL memory calls to RTL mem.

  The functional side keeps the historical ``read(addr, nbytes)`` /
  ``write(addr, nbytes, data)`` usage.  Every accepted logical access gets
  one ticket.  A span that crosses a physical word boundary is planned into
  separate aligned word chunks; each chunk receives its own opaque request
  number so reordered RTL responses can be routed back to the exact ticket
  and byte range.  State is sized by ``max_outstanding`` rather than by the
  number of calls observed over the whole simulation.
  """

  def construct( s, ReqType, RespType, max_outstanding=4, **kwargs ):
    s.ReqType        = ReqType
    s.RespType       = RespType
    s.data_nbits     = ReqType.data_nbits
    s.word_bytes     = mem_word_bytes( ReqType )

    capacity_names = (
      "ticket_capacity", "depth", "n_tickets", "num_tickets",
      "max_in_flight", "max_inflight", "in_flight", "inflight",
      "outstanding", "max_pending", "pending_capacity", "queue_depth",
    )
    capacity = int( max_outstanding )
    for name in list( kwargs ):
      if name in capacity_names:
        capacity = int( kwargs.pop( name ) )
    if kwargs:
      raise TypeError( f"unexpected MemIfcFL2RTLAdapter parameters: {sorted(kwargs)}" )
    if capacity < 1:
      raise MemByteRangeError( "max_outstanding must be at least one" )
    s.max_outstanding = capacity
    s.ticket_capacity = capacity
    s.max_in_flight   = capacity
    s.capacity        = capacity

    s.left  = MemMinionIfcFL( read=s.read, write=s.write, amo=s.amo )
    s.right = MemMasterIfcRTL( ReqType, RespType )

    # Compatibility anchor for code that inspects/uses the FL->CL request
    # constructor directly.  The active data path below uses the ticket table.
    s.fl2cl = MemIfcFL2CLAdapter( ReqType, RespType )

    # Bounded active state and a bounded completion view.  Public aliases
    # make the ticket ownership visible to directed testbenches.
    s._tx_queue         = deque()
    s._tickets          = {}
    s._physical         = {}
    s.tickets           = s._tickets
    s.in_flight         = s._tickets
    s.physical_tickets  = s._physical
    s.completed_writes  = deque( maxlen=capacity )
    s.completed         = s.completed_writes
    s._next_ticket      = 0
    s._next_opaque      = 0
    s.completed_count   = 0
    s.orphan_responses  = 0
    s.request_accepted  = 0
    s.response_received = 0
    s.last_completed    = None

    Tlen  = ReqType.get_field_type( "len" )
    Tdata = ReqType.get_field_type( "data" )
    s._Tlen  = Tlen
    s._Tdata = Tdata

    @update
    def up_memifc_fl2rtl_request_drive():
      if s._tx_queue:
        msg = s._tx_queue[0]
        s.right.req.en  @= Bits1( 1 )
        s.right.req.msg @= msg
      else:
        s.right.req.en @= Bits1( 0 )

    @update_once
    def up_memifc_fl2rtl_request_accept():
      # This block only observes the handshake and updates Python ticket
      # state; separating it from the driver avoids a ready/valid SCC.
      if int( s.right.req.en ) and int( s.right.req.rdy ) and s._tx_queue:
        msg = s._tx_queue.popleft()
        s._request_accepted( msg )

    @update
    def up_memifc_fl2rtl_response_ready():
      # The scoreboard has room for every request it emits.  Always present
      # readiness so a delayed/reordered response is not held by the adapter.
      s.right.resp.rdy @= Bits1( 1 )

    @update_once
    def up_memifc_fl2rtl_response_receive():
      if int( s.right.resp.en ):
        s._response_received( s.right.resp.msg )

  #-----------------------------------------------------------------------
  # Ticket bookkeeping
  #-----------------------------------------------------------------------

  def _yield_to_scheduler( s ):
    greenlet.getcurrent().parent.switch( 0 )

  def _active_ticket_count( s ):
    return sum( 1 for ticket in s._tickets.values() if not ticket["done"] )

  def _allocate_opaque( s ):
    Topaque    = s.ReqType.get_field_type( "opaque" )
    opaque_bits = int( getattr( Topaque, "nbits", 8 ) )
    modulus    = 1 << opaque_bits
    pid        = s._next_opaque % modulus
    s._next_opaque += 1
    return Topaque( pid, trunc_int=True ), pid

  def _open_ticket( s, kind, req_type, addr, nbytes, data, chunks ):
    while s._active_ticket_count() >= s.max_outstanding:
      s._yield_to_scheduler()

    ticket_id = s._next_ticket
    s._next_ticket += 1

    ticket = {
      "id"          : ticket_id,
      "kind"        : kind,
      "req_type"    : int( req_type ),
      "addr"        : int( addr ),
      "nbytes"      : int( nbytes ),
      "data"        : int( data ),
      "chunks"      : chunks,
      "physical"    : [],
      "remaining"   : len( chunks ),
      "done"        : False,
      "error"       : None,
      "result"      : 0,
      "confirmed"   : [],
    }
    s._tickets[ ticket_id ] = ticket

    for index, chunk in enumerate( chunks ):
      opaque, _ = s._allocate_opaque()
      msg = s.ReqType(
        int( req_type ),
        opaque,
        chunk["addr"],
        s._Tlen( chunk["wire_len"], trunc_int=False ),
        s._Tdata( chunk["payload"] ),
      )
      pid = int( msg.opaque )
      physical = {
        "pid"           : pid,
        "ticket_id"     : ticket_id,
        "chunk_index"   : index,
        "addr"          : chunk["addr"],
        "word_addr"     : chunk["word_addr"],
        "lane"          : chunk["lane"],
        "length"        : chunk["length"],
        "mask"          : chunk["mask"],
        "wire_len"      : chunk["wire_len"],
        "logical_start" : chunk["logical_start"],
        "sent"          : False,
        "response_test" : None,
      }
      s._physical[ pid ] = physical
      ticket["physical"].append( pid )
      s._tx_queue.append( msg )

    return ticket

  def _wait_ticket( s, ticket ):
    while not ticket["done"]:
      s._yield_to_scheduler()

  def _finish_ticket( s, ticket ):
    ticket["done"] = True
    record = {
      "ticket_id" : ticket["id"],
      "kind"      : ticket["kind"],
      "address"   : ticket["addr"],
      "nbytes"    : ticket["nbytes"],
      "error"     : ticket["error"],
      "ranges"    : list( ticket["confirmed"] ),
    }
    if ticket["error"] is None:
      s.completed_count += 1
      s.last_completed = record
      s.completed.append( record )
    return record

  def _request_accepted( s, msg ):
    pid = int( msg.opaque )
    physical = s._physical.get( pid )
    s.request_accepted += 1
    if physical is not None:
      physical["sent"] = True
      physical["accepted_cycle"] = s.sim_cycle_count() if hasattr( s, "sim_cycle_count" ) else None

  def _response_received( s, resp ):
    s.response_received += 1
    pid = int( resp.opaque )
    physical = s._physical.pop( pid, None )

    # A response for an unknown/retired transaction must never complete an
    # independent newer ticket.
    if physical is None:
      s.orphan_responses += 1
      return

    ticket = s._tickets.get( physical["ticket_id"] )
    if ticket is None:
      s.orphan_responses += 1
      return

    physical["response_test"] = int( resp.test )
    status = int( resp.test )

    if status != 0:
      ticket["error"] = f"RTL response status {status} for opaque {pid}"
    elif ticket["kind"] in ( "READ", "AMO" ):
      nbits   = physical["length"] << 3
      payload = int( resp.data ) & ( ( 1 << nbits ) - 1 ) if nbits else 0
      ticket["result"] |= payload << ( 8 * physical["logical_start"] )

    ticket["confirmed"].append( {
      "opaque"       : pid,
      "address"      : physical["addr"],
      "word_address" : physical["word_addr"],
      "lane"         : physical["lane"],
      "length"       : physical["length"],
      "mask"         : physical["mask"],
      "wire_len"     : physical["wire_len"],
      "status"       : status,
    } )
    ticket["remaining"] -= 1

    if ticket["remaining"] == 0:
      s._finish_ticket( ticket )

  #-----------------------------------------------------------------------
  # Functional-side blocking API (unchanged call shape)
  #-----------------------------------------------------------------------

  def read( s, addr, nbytes ):
    chunks = plan_mem_byte_chunks( addr, nbytes, s.data_nbits )
    ticket = s._open_ticket(
      "READ", MemMsgType.READ, addr, nbytes, 0, chunks )
    try:
      s._wait_ticket( ticket )
      if ticket["error"] is not None:
        raise MemByteRangeError( ticket["error"] )
      return mk_bits( int( nbytes ) << 3 )( ticket["result"] )
    finally:
      s._tickets.pop( ticket["id"], None )

  def write( s, addr, nbytes, data ):
    chunks = plan_mem_byte_chunks( addr, nbytes, s.data_nbits, data )
    ticket = s._open_ticket(
      "WRITE", MemMsgType.WRITE, addr, nbytes, data, chunks )
    try:
      s._wait_ticket( ticket )
      if ticket["error"] is not None:
        raise MemByteRangeError( ticket["error"] )
    finally:
      s._tickets.pop( ticket["id"], None )

  def amo( s, amo_type, addr, nbytes, data ):
    # AMOs retain one message per functional operation; byte-range validation
    # still prevents silent truncation.  Crossing AMO splitting is not part
    # of the read/write byte-ticket path.
    nbytes = int( nbytes )
    encode_mem_len( nbytes, s.data_nbits )
    chunk = {
      "addr"          : int( addr ),
      "word_addr"     : int( addr ) & ~( ( s.word_bytes - 1 ) if s.word_bytes else 0 ),
      "lane"          : int( addr ) & ( s.word_bytes - 1 if s.word_bytes else 0 ),
      "length"        : nbytes,
      "mask"          : ( ( 1 << nbytes ) - 1 ) & ( ( 1 << s.data_nbits ) - 1 ),
      "wire_len"      : encode_mem_len( nbytes, s.data_nbits ),
      "payload"       : int( data ),
      "logical_start" : 0,
    }
    ticket = s._open_ticket(
      "AMO", int( amo_type ), addr, nbytes, data, [ chunk ] )
    try:
      s._wait_ticket( ticket )
      if ticket["error"] is not None:
        raise MemByteRangeError( ticket["error"] )
      return mk_bits( nbytes << 3 )( ticket["result"] )
    finally:
      s._tickets.pop( ticket["id"], None )

  def line_trace( s ):
    return ( f"byte-ticket[{len(s._tickets)}/{s.max_outstanding},"
             f"txq={len(s._tx_queue)},done={s.completed_count}]" )
