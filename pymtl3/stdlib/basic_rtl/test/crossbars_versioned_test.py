"""
========================================================================
crossbars_versioned_test.py
========================================================================
Tests for versioned multicast crossbar routing.
"""

from pymtl3 import *

from ..crossbars import VersionedCrossbar


def _model( *args, **kwargs ):
  m = VersionedCrossbar( *args, **kwargs )
  m.elaborate()
  m.apply( DefaultPassGroup() )
  m.sim_reset()
  return m


def _inputs( m, values, val=None, rdy=None ):
  if val is None:
    val = [ 1 ] * len( values )
  if rdy is None:
    rdy = [ 1 ] * len( values )
  for i in range( len( values ) ):
    m.in_[i] @= values[i]
    m.in_val[i] @= val[i]
  for i in range( len( rdy ) ):
    m.out_rdy[i] @= rdy[i]


def _config( m, src, group, version=0, commit=0 ):
  for i in range( len( src ) ):
    m.cfg_src[i] @= src[i]
    m.cfg_group[i] @= group[i]
  m.commit @= commit
  m.commit_version @= version


def _sample( m ):
  m.sim_eval_combinational()
  return {
    "out":       [ int( x ) for x in m.out ],
    "out_val":   [ int( x ) for x in m.out_val ],
    "out_ver":   [ int( x ) for x in m.out_version ],
    "out_group": [ int( x ) for x in m.out_group ],
    "accepted":  [ int( x ) for x in m.accepted ],
    "effective": [ int( x ) for x in m.effective ],
    "pending":   [ int( x ) for x in m.pending ],
    "active_ver":[ int( x ) for x in m.active_version ],
    "active_src":[ int( x ) for x in m.active_src ],
    "active_grp":[ int( x ) for x in m.active_group ],
    "ready":     int( m.commit_ready ),
    "accept":    int( m.commit_accept ),
    "accept_ver":int( m.accept_version ),
  }


def _tick( m ):
  m.sim_tick()


def test_static_three_way_throughput():
  m = _model( 3, 3, Bits8, 3, init_src=[ 0, 1, 2 ],
                               init_group=[ 0, 1, 2 ] )

  for i in range( 8 ):
    values = [ 0x10 + i, 0x20 + i, 0x30 + i ]
    _inputs( m, values )
    _config( m, [ 0, 1, 2 ], [ 0, 1, 2 ] )
    snap = _sample( m )
    assert snap["out"] == values
    assert snap["out_val"] == [ 1, 1, 1 ]
    assert snap["out_ver"] == [ 0, 0, 0 ]
    _tick( m )


def test_blocked_commit_holds_old_and_bypasses_other_group():
  m = _model( 2, 2, Bits8, 2, init_src=[ 0, 0 ],
                               init_group=[ 0, 1 ] )

  for i in range( 7 ):
    blocked = 0 if i in ( 0, 1, 4, 5, 6 ) else 1
    commit  = 1 if i == 2 else 0
    src0    = 1 if i >= 2 else 0

    _inputs( m, [ 0x33, 0xB2 ], rdy=[ 0 if blocked else 1, 1 ] )
    _config( m, [ src0, 0 ], [ 0, 1 ], version=0xA5, commit=commit )
    snap = _sample( m )

    if i < 5:
      assert snap["out"][0] == 0x33
    assert snap["out"][1] == 0x33
    assert snap["out_val"] == [ 1, 1 ]

    if i == 2:
      assert snap["accept"] == 1
      assert snap["accept_ver"] == 0xA5
      assert snap["accepted"] == [ 1, 0 ]
    if i == 3:
      assert snap["pending"] == [ 1, 0 ]
      assert snap["out"][0] == 0x33
    if i == 4:
      assert snap["pending"] == [ 1, 0 ]
      assert snap["effective"] == [ 1, 0 ]
      assert snap["active_ver"] == [ 0, 0 ]
    if i >= 5:
      assert snap["pending"] == [ 0, 0 ]
      assert snap["active_ver"][0] == 0xA5
      assert snap["out"][0] == 0xB2
      assert snap["out_ver"][0] == 0xA5
      assert snap["out"][1] == 0x33
      assert snap["out_ver"][1] == 0

    _tick( m )


def test_group_switch_waits_for_longest_backpressure():
  m = _model( 2, 2, Bits8, 1, init_src=[ 0, 0 ],
                               init_group=[ 0, 0 ] )

  for i in range( 9 ):
    blocked = 1 if i >= 2 and i < 5 else 0
    commit  = 1 if i == 2 else 0
    src     = 1 if i >= 2 else 0

    _inputs( m, [ 0x33, 0xB2 ], rdy=[ 0 if blocked else 1, 1 ] )
    _config( m, [ src, src ], [ 0, 0 ], version=0x5A, commit=commit )
    snap = _sample( m )

    if i == 2:
      assert snap["accept"] == 1
      assert snap["accepted"] == [ 1 ]
    if 3 <= i <= 4:
      assert snap["pending"] == [ 1 ]
      assert snap["out"][0] == 0x33
      assert snap["out_val"][1] == 0
    if i == 5:
      assert snap["effective"] == [ 1 ]
      assert snap["out"][0] == 0x33
      assert snap["out_val"][1] == 0
    if i >= 6:
      assert snap["pending"] == [ 0 ]
      assert snap["active_ver"] == [ 0x5A ]
      assert snap["out"] == [ 0xB2, 0xB2 ]
      assert snap["out_ver"] == [ 0x5A, 0x5A ]

    _tick( m )


def test_cross_group_migration_is_atomic_and_third_group_runs():
  m = _model( 3, 3, Bits8, 3, init_src=[ 0, 1, 2 ],
                               init_group=[ 0, 1, 2 ] )

  for i in range( 9 ):
    in2 = 0x30 + i
    blocked0 = 1 if 2 <= i < 5 else 0
    blocked1 = 1 if 2 <= i < 4 else 0
    commit   = 1 if i == 2 else 0
    next_cfg = i >= 2

    _inputs( m, [ 0x11, 0x22, in2 ],
             rdy=[ 0 if blocked0 else 1, 0 if blocked1 else 1, 1 ] )

    if next_cfg:
      _config( m, [ 1, 0, 2 ], [ 0, 0, 2 ],
               version=0xC3, commit=commit )
    else:
      _config( m, [ 0, 1, 2 ], [ 0, 1, 2 ],
               version=0xC3, commit=commit )

    snap = _sample( m )

    assert snap["out"][2] == in2
    assert snap["out_val"][2] == 1
    assert snap["out_ver"][2] == 0
    assert snap["out_group"][2] == 2

    if i == 2:
      assert snap["accept"] == 1
      assert snap["accepted"] == [ 1, 1, 0 ]
      assert snap["out"][0] == 0x11
      assert snap["out"][1] == 0x22
    if 3 <= i <= 4:
      assert snap["pending"] == [ 1, 1, 0 ]
      assert snap["out"][0] == 0x11
      assert snap["out"][1] == 0x22
      assert snap["out_val"][1] == 1
    if i == 5:
      assert snap["effective"] == [ 1, 1, 0 ]
      assert snap["out"][0] == 0x11
      assert snap["out_val"][1] == 0
    if i >= 6:
      assert snap["pending"] == [ 0, 0, 0 ]
      assert snap["active_ver"] == [ 0xC3, 0xC3, 0 ]
      assert snap["active_grp"] == [ 0, 0, 2 ]
      assert snap["out"][0] == 0x22
      assert snap["out"][1] == 0x11
      assert snap["out_ver"][0] == 0xC3
      assert snap["out_ver"][1] == 0xC3
      assert snap["out"][2] == in2
      assert snap["out_ver"][2] == 0

    _tick( m )


def test_unrelated_commit_applies_while_group_is_pending():
  m = _model( 3, 3, Bits8, 3, init_src=[ 0, 1, 2 ],
                               init_group=[ 0, 1, 2 ] )

  for i in range( 9 ):
    blocked0 = 1 if i >= 2 and i < 6 else 0
    commit   = 1 if i in ( 2, 4 ) else 0
    src0     = 1 if i >= 2 else 0
    src2     = 0 if i >= 4 else 2
    version  = 0x11 if i <= 2 else 0x22

    _inputs( m, [ 0x11, 0x22, 0x33 ],
             rdy=[ 0 if blocked0 else 1, 1, 1 ] )
    _config( m, [ src0, 1, src2 ], [ 0, 1, 2 ],
             version=version, commit=commit )
    snap = _sample( m )

    if i == 2:
      assert snap["accepted"] == [ 1, 0, 0 ]
    if i == 3:
      assert snap["pending"] == [ 1, 0, 0 ]
    if i == 4:
      assert snap["accept"] == 1
      assert snap["accepted"] == [ 0, 0, 1 ]
    if i >= 5 and i < 7:
      assert snap["pending"] == [ 1, 0, 0 ]
      assert snap["active_ver"][2] == 0x22
      assert snap["out"][2] == 0x11
    if i == 6:
      assert snap["effective"][0] == 1
    if i >= 7:
      assert snap["pending"] == [ 0, 0, 0 ]
      assert snap["active_ver"] == [ 0x11, 0, 0x22 ]
      assert snap["out"][0] == 0x22
      assert snap["out_ver"][0] == 0x11
      assert snap["out"][2] == 0x11
      assert snap["out_ver"][2] == 0x22

    _tick( m )


def test_only_one_pending_commit_under_long_backpressure():
  m = _model( 2, 2, Bits8, 1, init_src=[ 0, 0 ],
                               init_group=[ 0, 0 ] )

  for i in range( 20 ):
    blocked = 1 if i >= 2 and i < 12 else 0
    commit_now = i in ( 2, 4 )
    src = 1
    if i >= 4:
      src = 0

    _inputs( m, [ 0x33, 0xB2 ], rdy=[ 0 if blocked else 1, 1 ] )
    _config( m, [ src, src ], [ 0, 0 ],
             version=0x31 if i <= 2 else 0x42, commit=commit_now )
    snap = _sample( m )

    if i == 2:
      assert snap["accept"] == 1
    if i == 3:
      assert snap["pending"] == [ 1 ]
    if 4 <= i < 12:
      assert snap["ready"] == 0
      assert snap["accept"] == 0
      assert snap["pending"] == [ 1 ]
    if i == 12:
      assert snap["effective"] == [ 1 ]
      assert snap["active_ver"] == [ 0 ]
    if i >= 13:
      assert snap["pending"] == [ 0 ]
      assert snap["active_ver"] == [ 0x31 ]
      assert snap["out"] == [ 0xB2, 0xB2 ]

    _tick( m )

  _config( m, [ 0, 0 ], [ 0, 0 ], version=0x42, commit=1 )
  _inputs( m, [ 0x33, 0xB2 ] )
  snap = _sample( m )
  assert snap["accept"] == 1
  assert snap["accepted"] == [ 1 ]
  _tick( m )
  snap = _sample( m )
  assert snap["pending"] == [ 0 ]
  assert snap["active_ver"] == [ 0x42 ]


def test_old_last_delivery_and_next_commit_have_distinct_versions():
  m = _model( 2, 1, Bits8, 1, init_src=[ 0 ],
                               init_group=[ 0 ] )

  for i in range( 7 ):
    blocked = 1 if i in ( 2, 3 ) else 0
    commit  = 1 if i in ( 2, 4 ) else 0
    src     = 1 if i >= 2 and i < 4 else 0
    version = 0x71 if i < 4 else 0x82

    _inputs( m, [ 0x33, 0xB2 ], rdy=[ 0 if blocked else 1 ] )
    _config( m, [ src ], [ 0 ], version=version, commit=commit )
    snap = _sample( m )

    if i == 4:
      assert snap["accept"] == 1
      assert snap["accept_ver"] == 0x82
      assert snap["accepted"] == [ 1 ]
      assert snap["effective"] == [ 1 ]
      assert snap["active_ver"] == [ 0 ]
    if i == 5:
      assert snap["active_ver"] == [ 0x71 ]
      assert snap["pending"] == [ 1 ]
    if i == 6:
      assert snap["active_ver"] == [ 0x82 ]
      assert snap["pending"] == [ 0 ]
      assert snap["out"] == [ 0x33 ]
      assert snap["out_ver"] == [ 0x82 ]

    _tick( m )


def test_three_and_seven_way_continuous_sample_ownership():
  for width in ( 3, 7 ):
    init_src   = list( range( width ) )
    init_group = [ i % 3 for i in range( width ) ]
    m = _model( width, width, Bits8, 3,
                init_src=init_src, init_group=init_group )

    for cycle in range( 16 ):
      values = [ ( 0x40 + 3 * cycle + i ) & 0xFF for i in range( width ) ]
      _inputs( m, values )
      _config( m, init_src, init_group )
      snap = _sample( m )
      assert snap["out"] == values
      assert snap["out_val"] == [ 1 ] * width
      assert snap["out_ver"] == [ 0 ] * width
      _tick( m )
