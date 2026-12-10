"""
==========================================================================
 QuorumVoterRTL_test.py
==========================================================================
Directed and randomized tests for the weighted-quorum detector.
"""

import random

import pytest

from ..QuorumVoterFL import quorum_decide, validate_config
from ..QuorumVoterRTL import (
  CFG_ERR_THRESHOLD,
  CFG_ERR_WEIGHT_RANGE,
  STATE_AGREE,
  STATE_REJECT,
  STATE_UNKNOWN,
)
from .QuorumVoterHarness import make_harness


NCH = 3


def _sample( valids, votes ):
  return valids, votes


#-------------------------------------------------------------------------
# Three-state semantics on complete and partial samples
#-------------------------------------------------------------------------

def test_complete_samples_default_config():
  th = make_harness( seed=1 )
  # Default: weights (1,1,1), threshold 2.
  th.push_sample( [1,1,1], [1,1,0] )  # yes=2 -> AGREE
  th.push_sample( [1,1,1], [0,0,1] )  # yes=1, no=2 -> REJECT
  th.push_sample( [1,1,1], [1,0,0] )  # yes=1, no=2 -> REJECT
  th.run( 6 )
  th.check()
  states = [ r[0] for r in th.collected ]
  assert states == [ int(STATE_AGREE), int(STATE_REJECT), int(STATE_REJECT) ]


def test_stale_vote_bit_is_ignored():
  th = make_harness( seed=2 )
  # Channel 0 reports yes; channel 2 is invalid but its stored vote bit
  # happens to be 1. The stale bit must not count as an affirmative.
  th.push_sample( [1,1,0], [1,0,1] )  # yes=1, no=1, miss=1 -> UNKNOWN
  # Same stale bit, but channel 1 also says yes -> observed quorum.
  th.push_sample( [1,1,0], [1,1,1] )  # yes=2 -> AGREE
  th.run( 5 )
  th.check()
  assert th.collected[0] == ( int(STATE_UNKNOWN), 1, 1, 1 )
  assert th.collected[1][0] == int(STATE_AGREE)


def test_missing_is_not_reject():
  th = make_harness( seed=3 )
  # One observed no, two missing: threshold 2 is still reachable, so
  # this must be UNKNOWN rather than a majority rejection.
  th.push_sample( [1,0,0], [0,1,1] )
  th.run( 4 )
  th.check()
  assert th.collected[0] == ( int(STATE_UNKNOWN), 0, 1, 2 )


def test_definite_reject_even_with_missing():
  th = make_harness( seed=4 )
  # weights (1,1,1), threshold 2: one missing channel can add at most 1.
  # Observed yes=0 with one missing -> max reachable yes = 1 < 2.
  th.push_sample( [1,1,0], [0,0,1] )  # yes=0, no=2, miss=1 -> REJECT
  th.run( 4 )
  th.check()
  assert th.collected[0] == ( int(STATE_REJECT), 0, 2, 1 )


def test_all_missing_is_unknown():
  th = make_harness( seed=5 )
  th.push_sample( [0,0,0], [1,1,1] )
  th.run( 4 )
  th.check()
  assert th.collected[0] == ( int(STATE_UNKNOWN), 0, 0, 3 )


def test_weighted_channels():
  th = make_harness( seed=6 )
  # weights (4,2,1), threshold 5.
  th.push_config( [4,2,1], 5 )
  # Only the heavy channel says yes -> 4 < 5, but no missing: REJECT.
  th.push_sample( [1,1,1], [1,0,0] )
  # Heavy channel yes, light channel missing: 4 + 1 could reach 5.
  th.push_sample( [1,1,0], [1,0,1] )
  # Heavy + medium yes: 6 >= 5.
  th.push_sample( [1,1,1], [1,1,0] )
  th.run( 8 )
  th.flush()
  th.check()
  states = [ r[0] for r in th.collected ]
  assert states == [ int(STATE_REJECT), int(STATE_UNKNOWN), int(STATE_AGREE) ]


#-------------------------------------------------------------------------
# Two interleaved configurations can flip the same ballots
#-------------------------------------------------------------------------

def test_dual_config_flip_with_backpressure():
  th = make_harness( seed=7 )
  # Same ballots: channel 0 yes (weight 3), channel 1 missing (weight 2),
  # channel 2 no (weight 1). yes_w=3, miss_w=2.
  sample = ( [1,0,1], [1,1,0] )

  # Config A: threshold 3 -> yes already reaches it: AGREE.
  th.push_config( [3,2,1], 3 )
  th.run( 2 )  # let the update reach the config registers
  th.push_sample( *sample )
  # Config B: threshold 5 -> need the missing channel: UNKNOWN.
  th.push_config( [3,2,1], 5 )
  th.run( 2 )
  th.push_sample( *sample )
  # Back to A, then B, interleaved with reports still being drained.
  th.push_config( [3,2,1], 3 )
  th.run( 2 )
  th.push_sample( *sample )
  th.push_config( [3,2,1], 5 )
  th.run( 2 )
  th.push_sample( *sample )

  th.run( 25, stall_prob=0.6, src_stall_prob=0.2 )
  th.flush( stall_prob=0.5 )
  th.check()
  states = [ r[0] for r in th.collected ]
  assert states == [
    int(STATE_AGREE), int(STATE_UNKNOWN),
    int(STATE_AGREE), int(STATE_UNKNOWN),
  ]
  # Frozen conclusions: the yes/miss weight totals are identical across
  # the four reports even though the active config kept changing.
  for report in th.collected:
    assert report[1:] == ( 3, 1, 2 )


def test_recovery_does_not_revive_stale_ballot():
  th = make_harness( seed=8 )
  # Sensor 0 "recovers" but has not produced a valid reading yet; its
  # old affirmative bit stays filtered by the valid signal.
  th.push_sample( [0,1,1], [1,1,0] )  # yes=1, no=1, miss=1 UNKNOWN
  # Then a fresh valid no arrives on channel 0.
  th.push_sample( [1,1,1], [0,1,0] )  # yes=1, no=2 REJECT
  # And a fresh valid yes: quorum.
  th.push_sample( [1,1,1], [1,1,0] )  # AGREE
  th.run( 8 )
  th.flush()
  th.check()
  states = [ r[0] for r in th.collected ]
  assert states == [
    int(STATE_UNKNOWN), int(STATE_REJECT), int(STATE_AGREE)
  ]


#-------------------------------------------------------------------------
# Configuration rejection
#-------------------------------------------------------------------------

def test_rejected_config_is_reported_and_ignored():
  th = make_harness( seed=9 )
  # Zero weight exceeds the legal range.
  th.push_config( [0,2,1], 2 )
  # Threshold above total weight.
  th.push_config( [1,1,1], 9 )
  # A legal config afterwards still applies.
  th.push_config( [4,2,1], 5 )
  th.push_sample( [1,1,1], [1,0,0] )  # yes=4 < 5 REJECT
  th.run( 10 )
  th.flush()
  assert th.errors == [
    int(CFG_ERR_WEIGHT_RANGE), int(CFG_ERR_THRESHOLD)
  ]
  th.check()
  assert th.collected[0][0] == int(STATE_REJECT)


def test_rejected_config_keeps_previous_weights():
  th = make_harness( seed=10 )
  th.push_config( [4,2,1], 4 )
  th.run( 2 )
  th.push_config( [0,0,0], 1 )   # rejected
  th.run( 2 )
  th.push_sample( [1,1,1], [1,0,0] )  # still weights 4,2,1 -> yes=4 AGREE
  th.run( 8 )
  th.flush()
  assert th.errors == [ int(CFG_ERR_WEIGHT_RANGE) ]
  th.check()
  assert th.collected[0][0] == int(STATE_AGREE)


#-------------------------------------------------------------------------
# Randomized differential testing against the functional model
#-------------------------------------------------------------------------

@pytest.mark.parametrize( "seed", range( 8 ) )
def test_random_differential( seed ):
  th = make_harness( seed=100 + seed )
  rng = random.Random( 200 + seed )

  for _ in range( 60 ):
    # Occasionally change to a freshly validated random configuration.
    if rng.random() < 0.25:
      weights = [ rng.randint( 1, th.max_weight ) for _ in range( NCH ) ]
      total = sum( weights )
      threshold = rng.randint( 1, total )
      th.push_config( weights, threshold )

    valids = [ rng.randint( 0, 1 ) for _ in range( NCH ) ]
    votes  = [ rng.randint( 0, 1 ) for _ in range( NCH ) ]
    th.push_sample( valids, votes )

  th.run( 220, stall_prob=0.4, src_stall_prob=0.3 )
  th.flush( stall_prob=0.4 )
  th.check()
  assert len( th.collected ) == 60


#-------------------------------------------------------------------------
# Throughput: one report per cycle when the consumer never stalls
#-------------------------------------------------------------------------

def test_full_throughput():
  th = make_harness( seed=11 )
  n = 20
  for k in range( n ):
    th.push_sample( [1,1,1], [ k % 2, 1, 0] )
  th.run( n + 2, stall_prob=0.0, src_stall_prob=0.0 )
  th.check()
  assert len( th.collected ) == n


#-------------------------------------------------------------------------
# Functional model sanity
#-------------------------------------------------------------------------

def test_fl_model_three_states():
  assert quorum_decide( [1,1,0], [1,0,1], [1,1,1], 2 )[0] == int(STATE_UNKNOWN)
  assert quorum_decide( [1,1,1], [1,1,0], [1,1,1], 2 )[0] == int(STATE_AGREE)
  assert quorum_decide( [1,1,0], [0,0,1], [1,1,1], 2 )[0] == int(STATE_REJECT)
  assert validate_config( [0,1,1], 1, 15 ) == int(CFG_ERR_WEIGHT_RANGE)
  assert validate_config( [1,1,1], 9, 15 ) == int(CFG_ERR_THRESHOLD)
  assert validate_config( [4,2,1], 5, 15 ) == 0


#-------------------------------------------------------------------------
# Parameterization: accumulator width must cover the configured range
#-------------------------------------------------------------------------

def test_parameterized_width_no_overflow():
  from .QuorumVoterHarness import make_harness as _make
  th = _make( nchannels=5, weight_nbits=3, seed=12 )
  th.push_config( [7,7,7,7,7], 1 )
  th.run( 2 )
  # Every channel missing: the full 35 must survive in miss_w.
  th.push_sample( [0,0,0,0,0], [1,1,1,1,1] )
  th.run( 5 )
  th.flush()
  th.check()
  assert th.collected[0] == ( int(STATE_UNKNOWN), 0, 0, 35 )


def test_parameterized_observed_quorum():
  from .QuorumVoterHarness import make_harness as _make
  th = _make( nchannels=4, weight_nbits=2, seed=13 )
  th.push_config( [3,3,2,2], 6 )
  th.run( 2 )
  th.push_sample( [1,1,1,0], [1,1,0,1] )  # yes=6 -> AGREE, miss=2
  th.run( 5 )
  th.flush()
  th.check()
  assert th.collected[0] == ( int(STATE_AGREE), 6, 2, 2 )
