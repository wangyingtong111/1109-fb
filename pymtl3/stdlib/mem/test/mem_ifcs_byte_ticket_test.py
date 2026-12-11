"""Byte-ticket behavior for MemIfcFL2RTLAdapter.

These tests exercise the public FL call shape through the real PyMTL
simulation scheduling and a scripted RTL memory minion.
"""

from collections import deque

import greenlet
import pytest

from pymtl3 import (
  Bits1,
  Bits32,
  Component,
  DefaultPassGroup,
  connect,
  mk_bits,
  update,
  update_once,
  zext,
)
from pymtl3.stdlib.mem import MemMasterIfcFL, MemMinionIfcRTL, mk_mem_msg
from pymtl3.stdlib.mem.mem_ifcs import (
  MemByteRangeError,
  MemIfcFL2CLAdapter,
  MemIfcFL2RTLAdapter,
  MemMsgType,
  decode_mem_len,
  encode_mem_len,
  plan_mem_byte_chunks,
)


REQ_TYPE, RESP_TYPE = mk_mem_msg( 8, 32, 32 )
WORD_BYTES = 4


def pack_bytes( storage, addr, value, nbytes ):
  for i in range( nbytes ):
    storage[ addr + i ] = ( int( value ) >> ( 8 * i ) ) & 0xff


def unpack_bytes( storage, addr, nbytes ):
  value = 0
  for i in range( nbytes ):
    value |= storage[ addr + i ] << ( 8 * i )
  return value


class ScriptedRTLMemory( Component ):
  """RTL memory with byte-accurate storage and scripted ready/response timing."""

  def construct(
    s,
    storage,
    ready_schedule=None,
    response_delay=0,
    delay_by_address=None,
  ):
    s.mem = MemMinionIfcRTL( REQ_TYPE, RESP_TYPE )
    s.storage = storage
    s.ready_schedule = list( ready_schedule or [ 1 ] * 4096 )
    s.default_delay = int( response_delay )
    s.delay_by_address = dict( delay_by_address or {} )

    s.cycle = 0
    s.req_log = []
    s.write_events = []
    s.resp_log = []
    s.pending_responses = []
    s.response_queue = deque()

    @update_once
    def up_clock():
      s.cycle += 1

    @update
    def up_req_rdy():
      index = min( s.cycle, len( s.ready_schedule ) - 1 )
      s.mem.req.rdy @= Bits1( int( s.ready_schedule[ index ] ) )

    @update_once
    def up_req_accept():
      if int( s.mem.req.en ) and int( s.mem.req.rdy ):
        req = s.mem.req.msg
        wire_len = int( req.len )
        nbytes = WORD_BYTES if wire_len == 0 else wire_len
        addr = int( req.addr )
        pid = int( req.opaque )
        s.req_log.append( {
          "cycle": s.cycle,
          "opaque": pid,
          "type": int( req.type_ ),
          "addr": addr,
          "len": wire_len,
          "nbytes": nbytes,
          "data": int( req.data ),
        } )

        if int( req.type_ ) == MemMsgType.WRITE:
          data = int( req.data )
          for i in range( nbytes ):
            s.storage[ addr + i ] = ( data >> ( 8 * i ) ) & 0xff
          mask = ( ( 1 << nbytes ) - 1 ) << ( addr & ( WORD_BYTES - 1 ) )
          s.write_events.append( {
            "cycle": s.cycle,
            "opaque": pid,
            "addr": addr,
            "nbytes": nbytes,
            "mask": mask,
            "data": data,
          } )
          response_data = Bits32( 0 )
        else:
          value = unpack_bytes( s.storage, addr, nbytes )
          response_data = zext(
            mk_bits( nbytes << 3 )( value ),
            REQ_TYPE.data_nbits,
          )

        response = RESP_TYPE(
          req.type_, req.opaque, 0, req.len, response_data )
        delay = int( s.delay_by_address.get( addr, s.default_delay ) )
        s.pending_responses.append( {
          "due": s.cycle + delay,
          "msg": response,
        } )

    @update_once
    def up_response_schedule():
      waiting = []
      for item in s.pending_responses:
        if s.cycle >= item[ "due" ]:
          s.response_queue.append( item[ "msg" ] )
        else:
          waiting.append( item )
      s.pending_responses = waiting

    @update
    def up_response_drive():
      if s.response_queue:
        msg = s.response_queue[ 0 ]
        s.mem.resp.en @= Bits1( 1 )
        s.mem.resp.msg @= msg
      else:
        s.mem.resp.en @= Bits1( 0 )

    @update_once
    def up_response_accept():
      if int( s.mem.resp.en ) and int( s.mem.resp.rdy ) and s.response_queue:
        msg = s.response_queue.popleft()
        s.resp_log.append( int( msg.opaque ) )


class SequenceDriver( Component ):
  """Blocking FL master executing a fixed list of ordinary calls."""

  def construct( s, operations ):
    s.mem = MemMasterIfcFL()
    s.operations = list( operations )
    s.results = []
    s.finished = False

    @update_once
    def up_run_sequence():
      for operation in s.operations:
        kind = operation[ 0 ]
        if kind == "w":
          _, addr, nbytes, data = operation
          s.mem.write( addr, nbytes, data )
        elif kind == "r":
          _, addr, nbytes = operation
          value = s.mem.read( addr, nbytes )
          s.results.append( int( value ) )
        else:
          raise AssertionError( f"unknown operation {operation}" )
      s.finished = True
      # Keep the testbench greenlet alive so PyMTL's greenlet wrapper does
      # not restart the one-shot sequence on a later scheduling tick.
      while True:
        greenlet.getcurrent().parent.switch( 0 )

  def done( s ):
    return s.finished


class SerialHarness( Component ):
  def construct( s, operations, storage=None, memory_kwargs=None ):
    s.storage = storage or bytearray( 4096 )
    s.memory = ScriptedRTLMemory(
      s.storage, **( memory_kwargs or {} ) )
    s.driver = SequenceDriver( operations )
    s.driver.mem //= s.memory.mem

  def done( s ):
    return s.driver.done()


class ConcurrentReadHarness( Component ):
  def construct( s, addresses, expected, storage, delay_by_address, capacity=2 ):
    s.storage = storage
    s.memory = ScriptedRTLMemory(
      storage, delay_by_address=delay_by_address )
    s.dut = MemIfcFL2RTLAdapter(
      REQ_TYPE, RESP_TYPE, max_outstanding=capacity )
    s.drivers = [
      SequenceDriver( [ ( "r", addr, WORD_BYTES ) ] )
      for addr in addresses
    ]
    connect( s.dut.right, s.memory.mem )
    for driver in s.drivers:
      connect( driver.mem, s.dut.left )
    s.expected = list( expected )

  def done( s ):
    return all( driver.done() for driver in s.drivers )


def run_until_done( top, max_cycles=4000 ):
  top.apply( DefaultPassGroup( linetrace=False ) )
  top.sim_reset()
  for cycle in range( max_cycles ):
    top.sim_tick()
    if top.done():
      return cycle + 1
  raise AssertionError( f"simulation did not finish in {max_cycles} cycles" )


def find_adapter( top ):
  for child in top.get_child_components():
    if isinstance( child, MemIfcFL2RTLAdapter ):
      return child
  raise AssertionError( "MemIfcFL2RTLAdapter not found" )


#-------------------------------------------------------------------------
# Codec and planning
#-------------------------------------------------------------------------

def test_length_codec_keeps_reserved_zero_and_rejects_unrepresentable():
  assert encode_mem_len( 4, 32 ) == 0
  assert encode_mem_len( 1, 32 ) == 1
  assert encode_mem_len( 2, 32 ) == 2
  assert encode_mem_len( 3, 32 ) == 3
  assert encode_mem_len( 2, 16 ) == 0
  assert encode_mem_len( 1, 16 ) == 1
  assert decode_mem_len( 0, 32 ) == 4
  assert decode_mem_len( 2, 32 ) == 2
  with pytest.raises( MemByteRangeError ):
    decode_mem_len( 5, 32 )

  for bad_length in ( 0, 5, 8 ):
    with pytest.raises( MemByteRangeError ):
      encode_mem_len( bad_length, 32 )
    with pytest.raises( MemByteRangeError ):
      plan_mem_byte_chunks( 0, bad_length, 32 )

  cl_adapter = MemIfcFL2CLAdapter( REQ_TYPE, RESP_TYPE )
  cl_adapter.elaborate()
  msg = cl_adapter.create_req( MemMsgType.WRITE, 0, 3, 4, 0xaabb )
  assert int( msg.len ) == 0
  assert int( msg.addr ) == 3
  assert int( msg.data ) == 0xaabb

  for bad_length in ( 0, 5 ):
    with pytest.raises( MemByteRangeError ):
      cl_adapter.create_req(
        MemMsgType.WRITE, 0, 3, bad_length, 0xaabb )


def test_crossing_halfword_plans_two_masks_for_one_logical_span():
  chunks = plan_mem_byte_chunks( 3, 2, 32, 0xaabb )
  assert [ ( c[ "addr" ], c[ "length" ], c[ "mask" ], c[ "payload" ] )
           for c in chunks ] == [
             ( 3, 1, 0x8, 0xbb ),
             ( 4, 1, 0x1, 0xaa ),
           ]


def test_rtl_adapter_elaborates_with_codec_anchor():
  dut = MemIfcFL2RTLAdapter( REQ_TYPE, RESP_TYPE )
  dut.elaborate()
  assert dut.max_outstanding == 4
  assert dut.fl2cl.create_req(
    MemMsgType.READ, 7, 0x100, 4, 0 ).opaque == 7


#-------------------------------------------------------------------------
# End-to-end ordinary aligned and narrow accesses
#-------------------------------------------------------------------------

def test_aligned_and_narrow_read_write_keep_functional_usage():
  storage = bytearray( 4096 )
  operations = [
    ( "w", 0x100, 4, 0x12345678 ),
    ( "r", 0x100, 4 ),
    ( "w", 0x200, 1, 0x5a ),
    ( "r", 0x200, 1 ),
    ( "w", 0x210, 2, 0x1234 ),
    ( "r", 0x210, 2 ),
  ]
  top = SerialHarness( operations, storage=storage )
  cycles = run_until_done( top )

  assert cycles < 500
  assert top.driver.results == [ 0x12345678, 0x5a, 0x1234 ]
  assert storage[ 0x100:0x104 ] == bytes( [ 0x78, 0x56, 0x34, 0x12 ] )
  assert storage[ 0x200 ] == 0x5a
  assert storage[ 0x210:0x212 ] == bytes( [ 0x34, 0x12 ] )

  memory = top.memory
  assert [ ( r[ "addr" ], r[ "nbytes" ], r[ "len" ] )
           for r in memory.req_log ] == [
    ( 0x100, 4, 0 ),
    ( 0x100, 4, 0 ),
    ( 0x200, 1, 1 ),
    ( 0x200, 1, 1 ),
    ( 0x210, 2, 2 ),
    ( 0x210, 2, 2 ),
  ]
  adapter = find_adapter( top )
  assert adapter.completed_count == 6
  assert adapter.orphan_responses == 0
  assert len( adapter.completed ) == 4  # bounded completion view


def test_crossing_halfword_writes_exactly_two_confirmed_bytes():
  storage = bytearray( bytes( [
    0x10, 0x11, 0x12, 0x00, 0x00, 0x15, 0x16, 0x17,
  ] ) + bytearray( 1024 ) )
  operations = [
    ( "w", 3, 2, 0xaabb ),
    ( "r", 3, 2 ),
  ]
  top = SerialHarness( operations, storage=storage )
  run_until_done( top )

  assert top.driver.results == [ 0xaabb ]
  assert storage[ 0:8 ] == bytes( [
    0x10, 0x11, 0x12, 0xbb, 0xaa, 0x15, 0x16, 0x17,
  ] )

  write_events = top.memory.write_events
  assert [ ( e[ "addr" ], e[ "nbytes" ], e[ "mask" ], e[ "data" ] )
           for e in write_events ] == [
    ( 3, 1, 0x8, 0xbb ),
    ( 4, 1, 0x1, 0xaa ),
  ]

  adapter = find_adapter( top )
  assert adapter.completed_count == 2
  write_record, read_record = list( adapter.completed )
  assert write_record[ "address" ] == 3
  assert write_record[ "nbytes" ] == 2
  assert [ ( r[ "address" ], r[ "length" ], r[ "mask" ] )
           for r in write_record[ "ranges" ] ] == [
    ( 3, 1, 0x8 ),
    ( 4, 1, 0x1 ),
  ]
  assert [ ( r[ "address" ], r[ "length" ], r[ "mask" ] )
           for r in read_record[ "ranges" ] ] == [
    ( 3, 1, 0x8 ),
    ( 4, 1, 0x1 ),
  ]
  assert top.memory.resp_log == [ 0, 1, 2, 3 ]


def test_pause_then_resume_keeps_each_request_and_value():
  operations = [
    ( "w", 0x300 + 4 * i, 4, 0x1000 + i )
    for i in range( 4 )
  ]
  operations += [
    ( "r", 0x300 + 4 * i, 4 )
    for i in range( 4 )
  ]
  # The backend is not ready during the first six scheduler samples.
  ready_schedule = [ 0 ] * 6 + [ 1 ] * 512
  top = SerialHarness(
    operations,
    memory_kwargs={ "ready_schedule": ready_schedule },
  )
  cycles = run_until_done( top, max_cycles=3000 )

  assert cycles < 1000
  assert top.driver.results == [ 0x1000 + i for i in range( 4 ) ]
  assert len( top.memory.req_log ) == 8
  assert all( event[ "cycle" ] >= 6 for event in top.memory.write_events
              if event[ "addr" ] >= 0x300 )
  adapter = find_adapter( top )
  assert adapter.completed_count == 8
  assert adapter.orphan_responses == 0


#-------------------------------------------------------------------------
# Identity, reordering, and bounded outstanding state
#-------------------------------------------------------------------------

def test_reordered_responses_route_by_actual_opaque_id():
  storage = bytearray( 4096 )
  pack_bytes( storage, 0x100, 0x11223344, 4 )
  pack_bytes( storage, 0x200, 0x55667788, 4 )

  top = ConcurrentReadHarness(
    [ 0x100, 0x200 ],
    [ 0x11223344, 0x55667788 ],
    storage,
    delay_by_address={ 0x100: 8, 0x200: 1 },
    capacity=2,
  )
  run_until_done( top, max_cycles=2000 )

  assert [ driver.results[ 0 ] for driver in top.drivers ] == [
    0x11223344, 0x55667788 ]
  pid_by_addr = {
    request[ "addr" ]: request[ "opaque" ] for request in top.memory.req_log
  }
  # The 0x200 response has the shorter delay and is consumed first even
  # though its actual opaque number may be allocated in either driver order.
  assert top.memory.resp_log == [
    pid_by_addr[ 0x200 ], pid_by_addr[ 0x100 ] ]
  assert top.dut.completed_count == 2
  assert [ record[ "address" ] for record in top.dut.completed ] == [
    0x200, 0x100 ]
  assert top.dut.orphan_responses == 0


def test_capacity_bounds_concurrent_tickets_and_history_is_bounded():
  storage = bytearray( 4096 )
  addresses = [ 0x400, 0x410, 0x420 ]
  values = [ 0x11111111, 0x22222222, 0x33333333 ]
  for addr, value in zip( addresses, values ):
    pack_bytes( storage, addr, value, 4 )

  top = ConcurrentReadHarness(
    addresses, values, storage,
    delay_by_address={ addr: 2 for addr in addresses },
    capacity=2,
  )
  run_until_done( top, max_cycles=3000 )

  assert [ driver.results[ 0 ] for driver in top.drivers ] == values
  assert top.dut.max_outstanding == 2
  assert len( top.dut.completed ) <= 2
  assert len( top.dut._tickets ) == 0
  assert len( top.dut._physical ) == 0
  assert top.dut.orphan_responses == 0


def test_orphan_response_does_not_complete_a_ticket():
  dut = MemIfcFL2RTLAdapter( REQ_TYPE, RESP_TYPE, max_outstanding=2 )
  dut.elaborate()
  chunks = plan_mem_byte_chunks( 0x100, 4, 32, 0x12345678 )
  ticket = dut._open_ticket(
    "WRITE", MemMsgType.WRITE, 0x100, 4, 0x12345678, chunks )

  orphan = RESP_TYPE(
    MemMsgType.WRITE, 99, 0, 0, Bits32( 0 ) )
  dut._response_received( orphan )
  assert dut.orphan_responses == 1
  assert not ticket[ "done" ]
  assert dut.completed_count == 0

  response = RESP_TYPE(
    MemMsgType.WRITE, ticket[ "physical" ][ 0 ], 0, 0, Bits32( 0 ) )
  dut._response_received( response )
  assert ticket[ "done" ]
  assert dut.completed_count == 1
