"""
==========================================================================
 QuorumVoterHarness.py
==========================================================================
Cycle-level driver for QuorumVoterRTL.

The driver pushes samples and configuration updates with controllable
stall behavior and collects every emitted report. Accepted reports are
matched in order against an in-Python functional model.
"""

import random

from pymtl3 import Component, DefaultPassGroup, b1

from ..QuorumVoterFL import quorum_decide, validate_config
from ..QuorumVoterRTL import CFG_ERR_NONE, QuorumVoterRTL


class QuorumVoterHarness( Component ):

  def construct( s, nchannels=3, weight_nbits=4, seed=0 ):
    s.nchannels    = nchannels
    s.weight_nbits = weight_nbits
    s.max_weight   = ( 1 << weight_nbits ) - 1

    s.dut = QuorumVoterRTL( nchannels, weight_nbits )

    # Active configuration mirrored by the testbench.
    s.weights   = [ 1 ] * nchannels
    s.threshold = ( nchannels // 2 ) + 1

    s.expected  = []
    s.collected = []
    s.errors    = []

    s.rng = random.Random( seed )

    s.sample_q = []
    s.config_q = []
    s._last_cfg = None
    # Configuration updates land in DUT registers on the clock edge, so
    # a legal update only affects samples accepted on later cycles.
    s._pending_config = None

  #------------------------------------------------------------------
  # Test-facing helpers
  #------------------------------------------------------------------

  def push_sample( s, valids, votes ):
    s.sample_q.append(
      ( [ b1(v) for v in valids ], [ b1(v) for v in votes ] )
    )

  def push_config( s, weights, threshold ):
    wtype = type( s.dut.cfg_weight[0] )
    stype = type( s.dut.cfg_threshold )
    cfg_weights = [ wtype(w) for w in weights ]
    cfg_threshold = stype( threshold )
    s.config_q.append( ( cfg_weights, cfg_threshold, list( weights ), threshold ) )

  def run( s, cycles, stall_prob=0.0, src_stall_prob=0.0 ):
    for _ in range( cycles ):
      s._tick( stall_prob, src_stall_prob )

  def flush( s, stall_prob=0.0, limit=300 ):
    remaining = len( s.expected ) - len( s.collected )
    ticks = 0
    while remaining > 0 and ticks < limit:
      s._tick( stall_prob, 1.0 )
      remaining = len( s.expected ) - len( s.collected )
      ticks += 1
    assert remaining == 0, \
        f"flushed only {ticks} cycles, {remaining} reports left"

  def check( s ):
    assert s.collected == s.expected, (
      f"report mismatch\n  expected: {s.expected}\n  collected: {s.collected}"
    )

  #------------------------------------------------------------------
  # Per-cycle driver
  #------------------------------------------------------------------

  def _tick( s, stall_prob, src_stall_prob ):
    dut = s.dut

    # A configuration accepted on the previous clock edge is visible in
    # the DUT registers throughout this cycle.
    if s._pending_config is not None:
      s.weights, s.threshold = s._pending_config
      s._pending_config = None

    # Drive configuration port (cfg_rdy is always asserted).
    if s.config_q:
      cfg_weights, cfg_threshold, weights, threshold = s.config_q[0]
      dut.cfg_val @= 1
      for i in range( s.nchannels ):
        dut.cfg_weight[i] @= cfg_weights[i]
      dut.cfg_threshold @= cfg_threshold
      s._last_cfg = ( weights, threshold )
    else:
      dut.cfg_val @= 0

    # Drive the queued sample and keep it stable until the DUT accepts
    # it; a randomized idle cycle models source-side gaps without ever
    # dropping a queued transaction.
    src_idle = ( not s.sample_q ) or ( s.rng.random() < src_stall_prob )
    if s.sample_q and not src_idle:
      dut.recv_val @= 1
      valids, votes = s.sample_q[0]
      for i in range( s.nchannels ):
        dut.valid_in[i] @= valids[i]
        dut.vote_in[i]  @= votes[i]
    else:
      dut.recv_val @= 0

    # Consumer backpressure.
    dut.send_rdy @= b1( 0 if s.rng.random() < stall_prob else 1 )

    s.sim_tick()

    # A driven config is consumed every cycle cfg_rdy is high, but only
    # reaches the DUT's configuration registers on the clock edge.
    if dut.cfg_val and dut.cfg_rdy:
      weights, threshold = s._last_cfg
      err = validate_config( weights, threshold, s.max_weight )
      if err == int( CFG_ERR_NONE ):
        s._pending_config = ( weights, threshold )
      s.config_q.pop( 0 )

    # Record the sample that was accepted this cycle, evaluated against
    # the configuration active at the moment of acceptance.
    if dut.recv_val and dut.recv_rdy:
      valids_b, votes_b = s.sample_q.pop( 0 )
      valids = [ int(v) for v in valids_b ]
      votes  = [ int(v) for v in votes_b ]
      s.expected.append(
        quorum_decide( valids, votes, s.weights, s.threshold )
      )

    if dut.cfg_err_val:
      s.errors.append( int( dut.cfg_err_code ) )

    if dut.send_val and dut.send_rdy:
      m = dut.send_msg
      s.collected.append(
        ( int( m.state ), int( m.yes_w ),
          int( m.no_w ), int( m.miss_w ) )
      )


def make_harness( nchannels=3, weight_nbits=4, seed=0 ):
  th = QuorumVoterHarness( nchannels, weight_nbits, seed=seed )
  th.elaborate()
  th.apply( DefaultPassGroup( linetrace=False ) )
  th.sim_reset()
  return th
