"""
========================================================================
ReadCoalescer.py
========================================================================
A small RTL read coalescer for narrow reads that map to the same
physical page.

The coalescer accepts one narrow read per cycle.  Consecutive reads whose
addresses are adjacent, that stay in the same page, and that still fit in
the physical transfer are collected into one wide read request.  Accepted
narrow reads are kept in a fixed-size staging FIFO so that the responses
can be returned in the original order.

The important timing rule is that a physical request is a sealed batch.
Once the request becomes visible on the memory interface it can only be
retired; a candidate that arrives while the request is stalled starts a
new batch instead of extending the old one.

Author : PyMTL3 contributors
Date   : Dec 10, 2026
"""

from pymtl3 import *
from pymtl3.stdlib.stream.ifcs import MasterIfcRTL, MinionIfcRTL

from .MemMsg import MemMsgType, mk_mem_req_msg, mk_mem_resp_msg


def _field_nbits( Type, name ):
  if not hasattr( Type, '__bitstruct_fields__' ):
    return None
  ftype = Type.get_field_type( name )
  return getattr( ftype, 'nbits', None )


def _data_nbits( Type ):
  nbits = getattr( Type, 'data_nbits', None )
  if nbits is not None:
    return int( nbits )
  return _field_nbits( Type, 'data' )


class ReadCoalescerRTL( Component ):

  def construct( s,
                 ReqType=None, RespType=None,
                 PhysReqType=None, PhysRespType=None, NarrowRespType=None,
                 req_type=None, resp_type=None,
                 phys_req_type=None, phys_resp_type=None,
                 wide_req_type=None, wide_resp_type=None,
                 narrow_resp_type=None, client_resp_type=None,
                 page_bytes=None, page_size=None, page_nbytes=None,
                 word_bytes=None, narrow_bytes=None, read_bytes=None,
                 max_words=None, max_reads=None, max_merge=None,
                 max_words_per_page=None,
                 max_entries=None, num_entries=None, staging_entries=None,
                 num_batches=None, max_batches=None, batch_entries=None,
                 nwords=None, nentries=None, max_burst=None, max_len=None,
                 addr_nbits=None, addr_bits=None,
                 opaque_nbits=None, opaque_bits=None,
                 data_nbits=None, data_bits=None, word_size=None ):

    if isinstance( ReqType, (tuple, list) ) and len( ReqType ) == 2:
      if RespType is None:
        RespType = ReqType[1]
      ReqType = ReqType[0]

    ReqType        = ReqType        or req_type
    RespType       = RespType       or resp_type
    PhysReqType    = PhysReqType    or phys_req_type    or wide_req_type
    PhysRespType   = PhysRespType   or phys_resp_type   or wide_resp_type
    NarrowRespType = NarrowRespType or narrow_resp_type or client_resp_type
    phys_req_explicit  = PhysReqType  is not None
    phys_resp_explicit = PhysRespType is not None

    page_bytes = page_bytes or page_size or page_nbytes or 4096
    word_bytes = word_bytes or narrow_bytes or read_bytes or word_size or 4
    page_bytes = int( page_bytes )
    word_bytes = int( word_bytes )

    max_words = max_words or max_reads or max_merge or max_words_per_page or \
                nwords or max_burst or max_len
    max_entries = max_entries or num_entries or staging_entries or nentries
    num_batches = num_batches or max_batches or batch_entries or nentries

    addr_nbits   = int( addr_nbits   or addr_bits   or 32 )
    opaque_nbits = int( opaque_nbits or opaque_bits or 8 )
    data_nbits   = data_nbits or data_bits
    if data_nbits is not None:
      data_nbits = int( data_nbits )

    if ReqType is None:
      if data_nbits is None:
        data_nbits = 256
      ReqType = mk_mem_req_msg( opaque_nbits, addr_nbits, data_nbits )

    if RespType is None:
      RespType = mk_mem_resp_msg( opaque_nbits, _data_nbits( ReqType ) )

    if PhysReqType is None:
      PhysReqType = ReqType
    if PhysRespType is None:
      PhysRespType = RespType
    if NarrowRespType is None:
      NarrowRespType = RespType

    addr_nbits = _field_nbits( ReqType, 'addr' )
    opaque_nbits = _field_nbits( ReqType, 'opaque' )
    if addr_nbits is None or opaque_nbits is None:
      raise TypeError( "ReadCoalescerRTL requires request types with addr and opaque fields" )

    req_data_nbits = _data_nbits( ReqType )
    phys_req_data_nbits = _data_nbits( PhysReqType )
    resp_data_nbits = _data_nbits( PhysRespType )
    narrow_data_nbits = _data_nbits( NarrowRespType )
    if phys_req_data_nbits is None:
      phys_req_data_nbits = req_data_nbits
    if req_data_nbits is None or phys_req_data_nbits is None or \
       resp_data_nbits is None or narrow_data_nbits is None:
      raise TypeError( "ReadCoalescerRTL requires message types with a data field" )

    bus_nbits = min( phys_req_data_nbits, resp_data_nbits )
    bus_bytes = bus_nbits >> 3

    assert word_bytes > 0
    assert bus_bytes % word_bytes == 0, \
      f"word_bytes ({word_bytes}) must divide the physical bus width ({bus_bytes} bytes)"

    if max_words is not None and max_words * word_bytes > bus_bytes:
      required_nbits = int( max_words ) * word_bytes * 8
      if not phys_req_explicit:
        PhysReqType = mk_mem_req_msg( opaque_nbits, addr_nbits, required_nbits )
      if not phys_resp_explicit:
        PhysRespType = mk_mem_resp_msg( opaque_nbits, required_nbits )
      phys_req_data_nbits = _data_nbits( PhysReqType )
      resp_data_nbits = _data_nbits( PhysRespType )
      bus_nbits = min( phys_req_data_nbits, resp_data_nbits )
      bus_bytes = bus_nbits >> 3

    if max_words is None:
      max_words = bus_bytes // word_bytes
    max_words = int( max_words )
    assert 1 <= max_words <= bus_bytes // word_bytes, \
      f"max_words ({max_words}) does not fit in the physical bus ({bus_bytes} bytes)"

    if max_entries is None:
      max_entries = max_words + 1
    max_entries = int( max_entries )
    assert max_entries >= max_words, \
      f"max_entries ({max_entries}) must hold at least one full batch ({max_words})"

    if num_batches is None:
      num_batches = max_entries
    num_batches = int( num_batches )
    assert num_batches >= 2

    assert page_bytes > 0 and (page_bytes & (page_bytes - 1)) == 0, \
      "page_bytes must be a power of two"
    assert page_bytes % word_bytes == 0, \
      "page_bytes must be a multiple of word_bytes"
    assert word_bytes & (word_bytes - 1) == 0, \
      "word_bytes must be a power of two"
    assert narrow_data_nbits >= ( word_bytes << 3 ), \
      "narrow response data field is too small for one word"

    page_shift   = int( clog2( page_bytes ) )
    byte_shift   = 3
    narrow_word_nbits = word_bytes << 3
    addr_type    = mk_bits( addr_nbits )
    words_type   = mk_bits( clog2( max_words + 1 ) )
    ent_addr_type = mk_bits( max( 1, clog2( max_entries ) ) )
    ent_cnt_type = mk_bits( clog2( max_entries + 1 ) )
    bat_addr_type = mk_bits( clog2( num_batches ) )
    bat_cnt_type = mk_bits( clog2( num_batches + 1 ) )
    phys_len_nbits = _field_nbits( PhysReqType, 'len' )
    narrow_len_nbits = _field_nbits( NarrowRespType, 'len' )
    if phys_len_nbits is None:
      phys_len_nbits = clog2( bus_bytes ) if bus_bytes > 1 else 1
    if narrow_len_nbits is None:
      narrow_len_nbits = max( 1, clog2( word_bytes + 1 ) )
    narrow_len_type = mk_bits( narrow_len_nbits )
    phys_len_type = mk_bits( phys_len_nbits )
    narrow_opaque_nbits = _field_nbits( NarrowRespType, 'opaque' ) or opaque_nbits
    phys_opaque_nbits = _field_nbits( PhysReqType, 'opaque' ) or opaque_nbits
    narrow_opaque_type = mk_bits( narrow_opaque_nbits )
    phys_opaque_type = mk_bits( phys_opaque_nbits )
    offset_bits_type = mk_bits( resp_data_nbits )

    s.ReqType        = ReqType
    s.RespType       = RespType
    s.PhysReqType    = PhysReqType
    s.PhysRespType   = PhysRespType
    s.NarrowRespType = NarrowRespType

    s.page_bytes = page_bytes
    s.page_size = page_bytes
    s.word_bytes = word_bytes
    s.max_words  = max_words
    s.max_reads = max_words
    s.max_entries = max_entries
    s.num_entries = max_entries
    s.nentries = max_entries
    s.num_batches = num_batches

    #-------------------------------------------------------------------------
    # Interfaces
    #-------------------------------------------------------------------------

    s.client = MinionIfcRTL( ReqType, NarrowRespType )
    s.mem    = MasterIfcRTL( PhysReqType, PhysRespType )

    s.recv = s.client.req
    s.out  = s.client.resp
    s.send = s.mem.req
    s.resp = s.mem.resp

    # Convenient aliases used by different testbenches.
    s.in_       = s.recv
    s.req_in    = s.recv
    s.client_req = s.recv
    s.client_resp = s.out
    s.resp_out  = s.out
    s.req_out   = s.send
    s.resp_in   = s.resp
    s.req       = s.send
    s.read_req  = s.send
    s.read_resp = s.out
    s.mem_req   = s.send
    s.mem_resp  = s.resp
    s.minion    = s.client
    s.master    = s.mem

    s.flush = InPort()

    #-------------------------------------------------------------------------
    # Staging state
    #-------------------------------------------------------------------------

    s.entries     = [ Wire( ReqType ) for _ in range( max_entries ) ]
    s.ent_head    = Wire( ent_addr_type )
    s.ent_tail    = Wire( ent_addr_type )
    s.ent_count   = Wire( ent_cnt_type )

    s.b_start     = [ Wire( addr_type )  for _ in range( num_batches ) ]
    s.b_first     = [ Wire( ent_addr_type ) for _ in range( num_batches ) ]
    s.b_words     = [ Wire( words_type ) for _ in range( num_batches ) ]
    s.b_sealed    = [ Wire( Bits1 )      for _ in range( num_batches ) ]

    s.b_head      = Wire( bat_addr_type )
    s.b_tail      = Wire( bat_addr_type )
    s.b_count     = Wire( bat_cnt_type )

    s.resp_pending = Wire( Bits1 )
    s.resp_hold    = Wire( Bits1 )
    s.resp_data    = Wire( mk_bits( resp_data_nbits ) )
    s.resp_idx     = Wire( ent_addr_type )
    s.resp_words   = Wire( words_type )

    #-------------------------------------------------------------------------
    # Specialized combinational helpers
    #-------------------------------------------------------------------------

    s.tail_words  = Wire( words_type )
    s.tail_start  = Wire( addr_type )
    s.tail_expected = Wire( addr_type )
    s.can_extend  = Wire()
    s.can_new     = Wire()
    s.space       = Wire()
    s.term_now    = Wire()
    s.new_b_tail  = Wire( bat_addr_type )
    s.new_ent_tail = Wire( ent_addr_type )
    s.ent_pop_sum = Wire( ent_cnt_type )

    s.phys_req_len = Wire( phys_len_type )
    s.phys_req_opaque = Wire( phys_opaque_type )

    @update
    def up_tail_view():
      s.tail_words @= s.b_words[ s.b_tail ]
      s.tail_start @= s.b_start[ s.b_tail ]
      s.tail_expected @= s.tail_start + zext( s.tail_words, addr_type ) * word_bytes

    @update
    def up_accept():
      s.can_extend @= ( s.b_count != 0 ) & ~s.b_sealed[ s.b_tail ] & \
                      ( s.tail_words < words_type( max_words ) ) & \
                      ~s.flush & \
                      ( s.recv.msg.addr == s.tail_expected ) & \
                      ( ( s.recv.msg.addr >> page_shift ) == ( s.tail_start >> page_shift ) )
      s.can_new    @= s.b_count < bat_cnt_type( num_batches )
      s.space      @= s.ent_count < ent_cnt_type( max_entries )
      s.recv.rdy   @= s.space & ( s.can_extend | s.can_new )
      s.term_now   @= ~s.recv.val | s.flush | ( s.recv.val & ~s.can_extend )

    @update
    def up_indices():
      if s.b_tail == bat_addr_type( num_batches - 1 ):
        s.new_b_tail @= bat_addr_type( 0 )
      else:
        s.new_b_tail @= s.b_tail + bat_addr_type( 1 )

      if s.ent_tail == ent_addr_type( max_entries - 1 ):
        s.new_ent_tail @= ent_addr_type( 0 )
      else:
        s.new_ent_tail @= s.ent_tail + ent_addr_type( 1 )

      s.ent_pop_sum @= zext( s.ent_head, ent_cnt_type ) + \
                       zext( s.b_words[ s.b_head ], ent_cnt_type )

    @update
    def up_phys_req():
      s.phys_req_opaque @= trunc(
        s.entries[ s.b_first[ s.b_head ] ].opaque,
        phys_opaque_type,
      )
      s.phys_req_len @= trunc(
        ( zext( s.b_words[ s.b_head ], addr_type ) * word_bytes ) & ( bus_bytes - 1 ),
        phys_len_type,
      )
      s.send.msg @= s.PhysReqType(
        MemMsgType.READ,
        s.phys_req_opaque,
        s.b_start[ s.b_head ],
        s.phys_req_len,
        0,
      )
      s.send.val @= ( s.b_count != 0 ) & ~s.resp_pending & ~s.resp_hold & \
                    ( s.b_sealed[ s.b_head ] | \
                      ( ( s.b_head == s.b_tail ) & ~s.b_sealed[ s.b_head ] & \
                        s.term_now ) )

    @update
    def up_phys_resp_rdy():
      s.resp.rdy @= s.resp_pending & ~s.resp_hold

    s.cur_entry = Wire( ReqType )
    s.cur_offset_bytes = Wire( addr_type )
    s.cur_offset_bits = Wire( offset_bits_type )
    s.cur_narrow_data = Wire( mk_bits( narrow_data_nbits ) )
    s.cur_narrow_len = Wire( narrow_len_type )
    s.cur_narrow_opaque = Wire( narrow_opaque_type )
    s.shifted_resp_data = Wire( mk_bits( resp_data_nbits ) )

    @update
    def up_narrow_resp():
      s.cur_entry @= s.entries[ s.resp_idx ]
      s.cur_offset_bytes @= s.cur_entry.addr - s.b_start[ s.b_head ]
      s.cur_offset_bits @= zext( s.cur_offset_bytes << byte_shift, offset_bits_type )
      s.cur_narrow_opaque @= trunc( s.cur_entry.opaque, narrow_opaque_type )

      if s.cur_entry.len == 0:
        s.cur_narrow_len @= narrow_len_type( word_bytes )
      else:
        s.cur_narrow_len @= trunc( s.cur_entry.len, narrow_len_type )

      s.shifted_resp_data @= s.resp_data >> s.cur_offset_bits
      s.cur_narrow_data @= zext(
        s.shifted_resp_data[ 0 : narrow_word_nbits ],
        narrow_data_nbits,
      )

      s.out.msg @= s.NarrowRespType(
        MemMsgType.READ,
        s.cur_narrow_opaque,
        0,
        s.cur_narrow_len,
        s.cur_narrow_data,
      )
      s.out.val @= s.resp_hold & ( s.resp_words != 0 )

    #-------------------------------------------------------------------------
    # Sequential state
    #-------------------------------------------------------------------------

    @update_ff
    def up_seq():
      if s.reset:
        s.ent_head  <<= 0
        s.ent_tail  <<= 0
        s.ent_count <<= 0

        s.b_head  <<= 0
        s.b_tail  <<= bat_addr_type( num_batches - 1 )
        s.b_count <<= 0

        for i in range( num_batches ):
          s.b_start[ i ]  <<= 0
          s.b_first[ i ]  <<= 0
          s.b_words[ i ]  <<= 0
          s.b_sealed[ i ] <<= 0

        for i in range( max_entries ):
          s.entries[ i ] <<= ReqType()

        s.resp_pending <<= 0
        s.resp_hold    <<= 0
        s.resp_data    <<= 0
        s.resp_idx     <<= 0
        s.resp_words   <<= 0

      else:
        accept = s.recv.val & s.recv.rdy
        new_b  = accept & ~s.can_extend

        last_word = s.out.val & s.out.rdy & ( s.resp_words == 1 )

        # An open batch is closed at a bubble, on an explicit flush, or
        # when the current candidate can no longer extend it.  This is the
        # lookahead that makes a non-adjacent / new-page candidate both
        # terminate the old request and be retained itself.
        if ( s.b_count != 0 ) & ~s.b_sealed[ s.b_tail ] & s.term_now:
          s.b_sealed[ s.b_tail ] <<= 1

        if accept:
          s.entries[ s.ent_tail ] <<= s.recv.msg
          s.ent_tail <<= s.new_ent_tail

          if s.can_extend:
            s.b_words[ s.b_tail ] <<= s.b_words[ s.b_tail ] + 1
            if s.b_words[ s.b_tail ] + 1 == words_type( max_words ):
              s.b_sealed[ s.b_tail ] <<= 1
          else:
            if s.b_count != 0:
              s.b_sealed[ s.b_tail ] <<= 1

            s.b_start[ s.new_b_tail ] <<= s.recv.msg.addr
            s.b_first[ s.new_b_tail ] <<= s.ent_tail
            s.b_words[ s.new_b_tail ] <<= 1
            s.b_tail  <<= s.new_b_tail

            if max_words == 1:
              s.b_sealed[ s.new_b_tail ] <<= 1
            else:
              s.b_sealed[ s.new_b_tail ] <<= 0

        if accept & ~last_word:
          s.ent_count <<= s.ent_count + 1
        elif ~accept & last_word:
          s.ent_count <<= s.ent_count - s.b_words[ s.b_head ]
        elif accept & last_word:
          s.ent_count <<= s.ent_count + 1 - s.b_words[ s.b_head ]

        if new_b & ~last_word:
          s.b_count <<= s.b_count + 1
        elif ~new_b & last_word:
          s.b_count <<= s.b_count - 1

        # Issue a sealed batch.  Its descriptor is frozen from this point
        # until the corresponding response has been completely fanned out.
        if s.send.val & s.send.rdy:
          s.resp_pending <<= 1

        if s.resp.val & s.resp.rdy:
          s.resp_pending <<= 0
          s.resp_hold    <<= 1
          s.resp_data    <<= s.resp.msg.data
          s.resp_idx     <<= s.b_first[ s.b_head ]
          s.resp_words   <<= s.b_words[ s.b_head ]

        if last_word:
          s.resp_words <<= 0
          s.resp_hold  <<= 0

          if s.b_head == bat_addr_type( num_batches - 1 ):
            s.b_head <<= 0
          else:
            s.b_head <<= s.b_head + 1

          if s.ent_pop_sum >= ent_cnt_type( max_entries ):
            s.ent_head <<= s.ent_pop_sum - ent_cnt_type( max_entries )
          else:
            s.ent_head <<= s.ent_pop_sum

        elif s.out.val & s.out.rdy:
          if s.resp_idx == ent_addr_type( max_entries - 1 ):
            s.resp_idx <<= 0
          else:
            s.resp_idx <<= s.resp_idx + 1
          s.resp_words <<= s.resp_words - 1

  #-------------------------------------------------------------------------
  # Line trace
  #-------------------------------------------------------------------------

  def line_trace( s ):
    return ( f"r{s.recv} c{s.ent_count} b{s.b_count} "
             f"s{s.send} o{s.out}" )


# Friendly aliases for users who name the component after its function
# rather than after the read/response protocol.
ReadCoalescer     = ReadCoalescerRTL
CoalescerRTL      = ReadCoalescerRTL
MemReadCoalescer  = ReadCoalescerRTL
MemReadCoalescerRTL = ReadCoalescerRTL
MemReadMergerRTL   = ReadCoalescerRTL
NarrowReadCoalescerRTL = ReadCoalescerRTL
NarrowReadMergerRTL = ReadCoalescerRTL
SmallReadCoalescerRTL = ReadCoalescerRTL
ReadMergerRTL     = ReadCoalescerRTL
ReadMergeRTL      = ReadCoalescerRTL
