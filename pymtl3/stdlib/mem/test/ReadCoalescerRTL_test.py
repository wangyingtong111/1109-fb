"""Tests for the RTL read coalescer."""

from pymtl3 import *
from pymtl3.passes.backends.verilog import (
    VerilogPlaceholderPass,
    VerilogTranslationPass,
)

from ..MemMsg import MemMsgType
from ..ReadCoalescer import ReadCoalescerRTL


class Sim:

  def __init__( s, **kwargs ):
    kwargs.setdefault( 'page_bytes', 32 )
    kwargs.setdefault( 'max_words', 4 )
    kwargs.setdefault( 'max_entries', 5 )
    s.dut = ReadCoalescerRTL( **kwargs )
    s.dut.elaborate()
    s.dut.apply( DefaultPassGroup( linetrace=False ) )
    s.dut.sim_reset()

    s.req_type = s.dut.ReqType
    s.resp_type = s.dut.RespType

    s.dut.recv.val @= 0
    s.dut.resp.val @= 0
    s.dut.send.rdy @= 1
    s.dut.out.rdy @= 1

    s.phy_reqs = []
    s.resps = []
    s.outs = []

  def req( s, opaque, addr, nbytes=4 ):
    return s.req_type( MemMsgType.READ, opaque, addr, nbytes, 0 )

  def resp( s, opaque, nbytes, data ):
    return s.resp_type( MemMsgType.READ, opaque, 0, nbytes, data )

  def step( s, msg=None, send_rdy=1, out_rdy=1, resp_msg=None, flush=0 ):
    s.dut.send.rdy @= send_rdy
    s.dut.out.rdy @= out_rdy
    s.dut.flush @= flush

    if msg is None:
      s.dut.recv.val @= 0
    else:
      s.dut.recv.val @= 1
      s.dut.recv.msg @= msg

    if resp_msg is None:
      s.dut.resp.val @= 0
    else:
      s.dut.resp.val @= 1
      s.dut.resp.msg @= resp_msg

    s.dut.sim_eval_combinational()

    obs = {
      'recv_rdy' : int( s.dut.recv.rdy ),
      'send_hs'  : int( s.dut.send.val & s.dut.send.rdy ),
      'resp_hs'  : int( s.dut.resp.val & s.dut.resp.rdy ),
      'out_hs'   : int( s.dut.out.val & s.dut.out.rdy ),
      'send_val' : int( s.dut.send.val ),
      'out_val'  : int( s.dut.out.val ),
      'send_addr': int( s.dut.send.msg.addr ),
      'send_len' : int( s.dut.send.msg.len ),
      'out_data' : int( s.dut.out.msg.data ),
      'out_opq'  : int( s.dut.out.msg.opaque ),
    }

    if obs['send_hs']:
      s.phy_reqs.append( ( obs['send_addr'], obs['send_len'],
                           int( s.dut.send.msg.opaque ) ) )
    if obs['resp_hs']:
      s.resps.append( ( int( s.dut.resp.msg.opaque ),
                        int( s.dut.resp.msg.len ) ) )
    if obs['out_hs']:
      s.outs.append( ( obs['out_opq'], obs['out_data'] ) )

    s.dut.sim_tick()
    return obs

  def drain_outputs( s, n, out_rdy=1 ):
    for _ in range( n + 4 ):
      if len( s.outs ) >= n:
        return
      s.step( out_rdy=out_rdy )
    raise AssertionError( f"only received {len(s.outs)} of {n} responses" )


def test_full_burst_and_response_order():
  sim = Sim()
  vals = [ 0x11111111, 0x22222222, 0x33333333, 0x44444444 ]

  for i, _ in enumerate( vals ):
    obs = sim.step( sim.req( i+1, 4*i ) )
    assert obs['recv_rdy']

  obs = sim.step()
  assert obs['send_hs']
  assert sim.phy_reqs == [ ( 0, 16, 1 ) ]

  data = sum( v << ( 32*i ) for i, v in enumerate( vals ) )
  obs = sim.step( resp_msg=sim.resp( 1, 16, data ) )
  assert obs['resp_hs']

  sim.drain_outputs( 4 )
  assert sim.outs == [ ( i+1, v ) for i, v in enumerate( vals ) ]


def test_bus_sized_burst_encodes_full_transfer_as_zero():
  sim = Sim( max_words=8, max_entries=9, page_bytes=64 )
  vals = [ 0x01010101 * i for i in range( 1, 9 ) ]

  for i, _ in enumerate( vals ):
    assert sim.step( sim.req( i+1, 4*i ) )['recv_rdy']

  obs = sim.step()
  assert obs['send_hs']
  assert sim.phy_reqs == [ ( 0, 0, 1 ) ]

  data = sum( v << ( 32*i ) for i, v in enumerate( vals ) )
  sim.step( resp_msg=sim.resp( 1, 0, data ) )
  sim.drain_outputs( 8 )
  assert sim.outs == [ ( i+1, v ) for i, v in enumerate( vals ) ]


def test_early_interrupted_range_and_duplicate_address():
  sim = Sim()

  for i, addr in enumerate( [ 0x00, 0x04, 0x08 ] ):
    assert sim.step( sim.req( i+1, addr ) )['recv_rdy']

  # A non-adjacent request terminates the first open batch.  It must
  # itself be retained, and the old request must not be extended later.
  obs = sim.step( sim.req( 4, 0x20 ) )
  assert obs['recv_rdy'] and obs['send_hs']
  assert sim.phy_reqs[0] == ( 0x00, 12, 1 )

  data0 = 0x11111111 | ( 0x22222222 << 32 ) | ( 0x33333333 << 64 )
  sim.step( resp_msg=sim.resp( 1, 12, data0 ) )
  sim.drain_outputs( 3 )
  assert sim.outs == [ ( 1, 0x11111111 ), ( 2, 0x22222222 ),
                       ( 3, 0x33333333 ) ]

  obs = sim.step()
  assert obs['send_hs']
  assert sim.phy_reqs[1] == ( 0x20, 4, 4 )

  sim.step( resp_msg=sim.resp( 4, 4, 0x44444444 ) )
  sim.drain_outputs( 4 )
  assert sim.outs[-1] == ( 4, 0x44444444 )

  # Repeated reads of the same address are separate legal requests.  No
  # per-address history is kept.
  sim = Sim()
  for i in range(2):
    assert sim.step( sim.req( i+1, 0x10 ) )['recv_rdy']
  assert sim.phy_reqs[0] == ( 0x10, 4, 1 )

  sim.step( resp_msg=sim.resp( 1, 4, 0xaaaaaaaa ) )
  sim.drain_outputs( 1 )
  obs = sim.step()
  assert obs['send_hs']
  assert sim.phy_reqs[1] == ( 0x10, 4, 2 )
  sim.step( resp_msg=sim.resp( 2, 4, 0xbbbbbbbb ) )
  sim.drain_outputs( 2 )
  assert sim.outs == [ ( 1, 0xaaaaaaaa ), ( 2, 0xbbbbbbbb ) ]


def test_page_boundary_and_stalled_physical_request():
  sim = Sim( page_bytes=32, max_words=4, max_entries=5 )

  assert sim.step( sim.req( 1, 0x1c ) )['recv_rdy']
  obs = sim.step( sim.req( 2, 0x20 ), send_rdy=0 )
  assert obs['recv_rdy'] and obs['send_val']

  # The first physical request is now visible but is not accepted.  A
  # later adjacent candidate belongs to the new page and may not change
  # the already-published length.
  obs = sim.step( sim.req( 3, 0x24 ), send_rdy=0 )
  assert obs['recv_rdy']
  assert obs['send_val']
  assert obs['send_addr'] == 0x1c and obs['send_len'] == 4
  assert int( sim.dut.b_words[0] ) == 1
  assert int( sim.dut.b_words[1] ) == 2

  # Release the old request.  The new page's first word was retained.
  obs = sim.step( send_rdy=1 )
  assert obs['send_hs']
  assert sim.phy_reqs[0] == ( 0x1c, 4, 1 )

  sim.step( resp_msg=sim.resp( 1, 4, 0x1c1c1c1c ) )
  sim.drain_outputs( 1 )

  obs = sim.step()
  assert obs['send_hs']
  assert sim.phy_reqs[1] == ( 0x20, 8, 2 )

  data = 0x20202020 | ( 0x24242424 << 32 )
  sim.step( resp_msg=sim.resp( 2, 8, data ) )
  sim.drain_outputs( 3 )
  assert sim.outs == [ ( 1, 0x1c1c1c1c ), ( 2, 0x20202020 ),
                       ( 3, 0x24242424 ) ]


def test_slow_response_and_output_permission():
  sim = Sim()

  for i, addr in enumerate( [ 0x00, 0x04 ] ):
    assert sim.step( sim.req( i+1, addr ) )['recv_rdy']

  assert sim.step()['send_hs']
  assert sim.phy_reqs == [ ( 0, 8, 1 ) ]

  # No response for several cycles: accepted reads stay staged.
  for _ in range(3):
    obs = sim.step()
    assert not obs['send_hs']
  assert int( sim.dut.ent_count ) == 2

  data = 0x11111111 | ( 0x22222222 << 32 )
  assert sim.step( resp_msg=sim.resp( 1, 8, data ) )['resp_hs']

  # The response reader is temporarily not ready.  The first response
  # stays put and no response is dropped or reordered.
  for _ in range(2):
    obs = sim.step( out_rdy=0 )
    assert obs['out_val']
    assert obs['out_opq'] == 1
    assert obs['out_data'] == 0x11111111

  sim.drain_outputs( 2 )
  assert sim.outs == [ ( 1, 0x11111111 ), ( 2, 0x22222222 ) ]


def test_missed_candidate_does_not_extend_a_sealed_batch():
  sim = Sim( max_words=2, max_entries=3, num_batches=2 )

  for i, addr in enumerate( [ 0x00, 0x04, 0x08 ] ):
    assert sim.step( sim.req( i+1, addr ), send_rdy=0 )['recv_rdy']

  # The staging entries and batch descriptors are full.  Neither of these
  # candidates is accepted, and the second one proves the 0x08 batch has
  # ended even though it was never extended to the 0x0c address.
  assert not sim.step( sim.req( 4, 0x0c ), send_rdy=0 )['recv_rdy']
  assert not sim.step( sim.req( 5, 0x20 ), send_rdy=0 )['recv_rdy']
  assert int( sim.dut.b_words[1] ) == 1

  assert sim.step( send_rdy=1 )['send_hs']
  assert sim.phy_reqs[0] == ( 0x00, 8, 1 )

  data0 = 0x11111111 | ( 0x22222222 << 32 )
  sim.step( resp_msg=sim.resp( 1, 8, data0 ) )
  sim.drain_outputs( 2 )

  # The 0x0c read is legal now, but it belongs to a new batch because the
  # 0x08 batch was already sealed at the last page-local candidate.
  obs = sim.step( sim.req( 6, 0x0c ) )
  assert obs['recv_rdy'] and obs['send_hs']
  assert sim.phy_reqs[1] == ( 0x08, 4, 3 )

  sim.step( resp_msg=sim.resp( 3, 4, 0x33333333 ) )
  sim.drain_outputs( 3 )
  assert int( sim.dut.b_words[1] ) == 1

  obs = sim.step()
  assert obs['send_hs']
  assert sim.phy_reqs[2] == ( 0x0c, 4, 6 )
  sim.step( resp_msg=sim.resp( 6, 4, 0x66666666 ) )
  sim.drain_outputs( 4 )

  assert sim.outs == [ ( 1, 0x11111111 ), ( 2, 0x22222222 ),
                       ( 3, 0x33333333 ), ( 6, 0x66666666 ) ]


def test_flush_seals_before_accepting_the_next_candidate():
  sim = Sim()
  assert sim.step( sim.req( 1, 0x00 ), send_rdy=0 )['recv_rdy']

  obs = sim.step( sim.req( 2, 0x04 ), send_rdy=0, flush=1 )
  assert obs['recv_rdy'] and obs['send_val']
  assert obs['send_addr'] == 0x00 and obs['send_len'] == 4
  assert int( sim.dut.b_words[0] ) == 1
  assert int( sim.dut.b_words[1] ) == 1

  assert sim.step( send_rdy=1 )['send_hs']
  assert sim.phy_reqs[0] == ( 0x00, 4, 1 )

  sim.step( resp_msg=sim.resp( 1, 4, 0x11111111 ) )
  sim.drain_outputs( 1 )
  assert sim.step()['send_hs']
  assert sim.phy_reqs[1] == ( 0x04, 4, 2 )
  sim.step( resp_msg=sim.resp( 2, 4, 0x22222222 ) )
  sim.drain_outputs( 2 )
  assert sim.outs == [ ( 1, 0x11111111 ), ( 2, 0x22222222 ) ]


def test_non_merged_requests_keep_original_order():
  sim = Sim()
  addrs = [ 0x00, 0x10, 0x04, 0x18 ]

  for i, addr in enumerate( addrs ):
    assert sim.step( sim.req( i+1, addr ), send_rdy=0 )['recv_rdy']
  sim.step( send_rdy=0 )
  assert sim.step( send_rdy=1 )['send_hs']

  assert sim.phy_reqs[0] == ( 0x00, 4, 1 )
  sim.step( resp_msg=sim.resp( 1, 4, 0x01010101 ) )
  sim.drain_outputs( 1 )

  for i, addr in enumerate( addrs[1:], start=2 ):
    obs = sim.step()
    assert obs['send_hs']
    assert sim.phy_reqs[i-1] == ( addr, 4, i )
    sim.step( resp_msg=sim.resp( i, 4, 0x01010101 * i ) )
    sim.drain_outputs( i )

  assert [ opaque for opaque, _ in sim.outs ] == [ 1, 2, 3, 4 ]


def test_staging_ring_wrap_keeps_response_order():
  sim = Sim( page_bytes=64, max_words=4, max_entries=5 )

  for i, addr in enumerate( [ 0x00, 0x04, 0x08, 0x0c ] ):
    assert sim.step( sim.req( i+1, addr ), send_rdy=0 )['recv_rdy']
  sim.step( send_rdy=0 )

  assert sim.step( send_rdy=1 )['send_hs']
  assert sim.phy_reqs[0] == ( 0x00, 16, 1 )

  data0 = sum( v << ( 32*i ) for i, v in
               enumerate( [ 0x11111111, 0x22222222, 0x33333333, 0x44444444 ] ) )
  sim.step( resp_msg=sim.resp( 1, 16, data0 ) )
  sim.drain_outputs( 4 )

  # The staging tail is now at entry 4, so the next two entries wrap to
  # entry 0 while the batch itself remains contiguous.
  for i, addr in enumerate( [ 0x40, 0x44 ], start=5 ):
    assert sim.step( sim.req( i, addr ), send_rdy=0 )['recv_rdy']
  sim.step( send_rdy=0 )

  assert sim.step( send_rdy=1 )['send_hs']
  assert sim.phy_reqs[1] == ( 0x40, 8, 5 )

  data1 = 0x55555555 | ( 0x66666666 << 32 )
  sim.step( resp_msg=sim.resp( 5, 8, data1 ) )
  sim.drain_outputs( 6 )

  assert sim.outs == [
    ( 1, 0x11111111 ), ( 2, 0x22222222 ),
    ( 3, 0x33333333 ), ( 4, 0x44444444 ),
    ( 5, 0x55555555 ), ( 6, 0x66666666 ),
  ]


def test_translation_keeps_fixed_storage_and_has_no_latches( tmp_path, monkeypatch ):
  monkeypatch.chdir( tmp_path )
  dut = ReadCoalescerRTL( page_bytes=32, max_words=4, max_entries=5 )
  dut.elaborate()
  dut.set_metadata( VerilogTranslationPass.enable, True )
  dut.apply( VerilogPlaceholderPass() )
  dut.apply( VerilogTranslationPass() )

  files = list( tmp_path.glob( 'ReadCoalescerRTL*.v' ) )
  assert len( files ) == 1
  src = files[0].read_text()
  assert 'always_latch' not in src
  assert 'entries [0:4]' in src
  assert 'b_words [0:4]' in src
