"""
======================================================================
resource_board_test.py
======================================================================
Directed tests for the atomic bitmap resource board.
"""

from pymtl3 import *
from pymtl3.stdlib.test_utils import TestVectorSimulator

from ..resource_board import ResourceBoard


def _get( model, name ):
  if "[" in name:
    attr, index = name[:-1].split("[")
    return getattr( model, attr )[ int(index) ]
  return getattr( model, name )


def run_test( dut, vectors, cmdline_opts ):

  def tv_in( model, tv ):
    for name, value in tv[0].items():
      if "[" in name:
        attr, index = name[:-1].split("[")
        getattr( model, attr )[ int(index) ].__imatmul__( value )
      else:
        getattr( model, name ).__imatmul__( value )

  def tv_out( model, tv ):
    for name, value in tv[1].items():
      actual = _get( model, name )
      assert actual == value, f"{name}: expected {value}, got {actual}"

  sim = TestVectorSimulator( dut, vectors, tv_in, tv_out )
  sim.run_test( cmdline_opts )


def _tv( inputs, outputs ):
  return [ inputs, outputs ]


def _idle_inputs():
  return {
    "req_valid" : 0,
    "req_mask"  : 0,
    "req_id"    : 0,
    "done_valid": 0,
    "done_slot" : 0,
    "done_epoch": 0,
    "done_id"   : 0,
    "query_mask": 0,
  }


def _inputs( **kwargs ):
  result = _idle_inputs()
  result.update( kwargs )
  return result


#------------------------------------------------------------------------
# test_same_cycle_release_and_grant
#------------------------------------------------------------------------
# A completion frees all of its bits in one cycle.  If a different
# operation is granted the same bit in that cycle, the next-cycle busy
# map must show the new owner instead of an idle resource.
def test_same_cycle_release_and_grant( cmdline_opts ):

  dut = ResourceBoard( 4, 1 )

  run_test( dut, [
    _tv( _inputs( req_valid=1, req_mask=0b0011, req_id=1 ), {
      "req_accept"      : 1,
      "req_granted"     : 1,
      "req_waiting"     : 0,
      "req_failed"      : 0,
      "grant_valid[0]"  : 1,
      "grant_mask[0]"   : 0b0011,
      "grant_epoch[0]"  : 1,
      "busy"            : 0b0000,
      "done_ok"         : 0,
    }),

    _tv( _inputs( done_valid=1, done_slot=0, done_epoch=1,
                 req_valid=1, req_mask=0b0001, req_id=2 ), {
      "req_accept"      : 1,
      "req_granted"     : 1,
      "grant_valid[0]"  : 1,
      "grant_mask[0]"   : 0b0001,
      "grant_epoch[0]"  : 2,
      "done_ok"         : 1,
      "done_drop"       : 0,
      "busy"            : 0b0011,
    }),

    _tv( _inputs( query_mask=0b0001 ), {
      "busy"            : 0b0001,
      "free"            : 0b1110,
      "query_available" : 0,
      "slot_valid[0]"   : 1,
      "slot_granted[0]" : 1,
      "slot_mask[0]"    : 0b0001,
      "slot_epoch[0]"   : 2,
    }),

    _tv( _inputs( done_valid=1, done_slot=0, done_epoch=2 ), {
      "done_ok"         : 1,
      "done_drop"       : 0,
      "busy"            : 0b0001,
    }),

    _tv( _inputs( query_mask=0b0001 ), {
      "busy"            : 0b0000,
      "free"            : 0b1111,
      "query_available" : 1,
      "slot_empty[0]"   : 1,
    }),
  ], cmdline_opts )


#------------------------------------------------------------------------
# test_atomic_group_and_parallel_independent_bits
#------------------------------------------------------------------------
# B waits for {1,0}; C concurrently obtains the disjoint bit 2.  When A
# completes, B obtains its whole group in the same cycle; no requester
# is able to observe or steal a partially allocated subset.
def test_atomic_group_and_parallel_independent_bits( cmdline_opts ):

  dut = ResourceBoard( 4, 3 )

  run_test( dut, [
    _tv( _inputs( req_valid=1, req_mask=0b0011, req_id=1 ), {
      "req_accept"      : 1,
      "req_granted"     : 1,
      "req_waiting"     : 0,
      "grant_valid[0]"  : 1,
      "grant_mask[0]"   : 0b0011,
      "busy"            : 0b0000,
    }),

    _tv( _inputs( req_valid=1, req_mask=0b0010, req_id=2 ), {
      "req_accept"      : 1,
      "req_granted"     : 0,
      "req_waiting"     : 1,
      "req_failed"      : 0,
      "req_slot"        : 1,
      "grant_valid[1]"  : 0,
      "busy"            : 0b0011,
      "slot_valid[0]"   : 1,
      "slot_granted[0]" : 1,
    }),

    _tv( _inputs( req_valid=1, req_mask=0b0100, req_id=3 ), {
      "req_accept"      : 1,
      "req_granted"     : 1,
      "req_waiting"     : 0,
      "grant_valid[2]"  : 1,
      "grant_mask[2]"   : 0b0100,
      "busy"            : 0b0011,
      "slot_valid[1]"   : 1,
      "slot_granted[1]" : 0,
      "slot_mask[1]"    : 0b0010,
    }),

    _tv( _inputs( done_valid=1, done_slot=0, done_epoch=1 ), {
      "done_ok"         : 1,
      "done_drop"       : 0,
      "grant_valid[1]"  : 1,
      "grant_mask[1]"   : 0b0010,
      "grant_epoch[1]"  : 1,
      "busy"            : 0b0111,
    }),

    _tv( _inputs( query_mask=0b0001 ), {
      "busy"            : 0b0110,
      "free"            : 0b1001,
      "query_available" : 1,
      "slot_empty[0]"   : 1,
      "slot_granted[1]" : 1,
      "slot_mask[1]"    : 0b0010,
      "slot_granted[2]" : 1,
      "slot_mask[2]"    : 0b0100,
    }),
  ], cmdline_opts )


#------------------------------------------------------------------------
# test_repeated_group_and_stale_completion
#------------------------------------------------------------------------
# Reusing the same bits and slot does not let a late completion of the
# old operation free the new one.  The granted mask, not the whole
# resource space, is what a completion releases.
def test_repeated_group_and_stale_completion( cmdline_opts ):

  dut = ResourceBoard( 4, 2 )

  run_test( dut, [
    # A obtains bits 0 and 1, C obtains disjoint bit 2.
    _tv( _inputs( req_valid=1, req_mask=0b0011, req_id=1 ), {
      "req_granted"     : 1,
      "grant_valid[0]"  : 1,
      "grant_mask[0]"   : 0b0011,
      "grant_epoch[0]"  : 1,
      "busy"            : 0b0000,
    }),
    _tv( _inputs( req_valid=1, req_mask=0b0100, req_id=3 ), {
      "req_granted"     : 1,
      "grant_valid[1]"  : 1,
      "grant_mask[1]"   : 0b0100,
      "busy"            : 0b0011,
    }),

    # A completes.  Bit 2, owned by C, must remain busy.
    _tv( _inputs( done_valid=1, done_slot=0, done_epoch=1 ), {
      "done_ok"         : 1,
      "busy"            : 0b0111,
    }),
    _tv( _inputs( query_mask=0b0100 ), {
      "busy"            : 0b0100,
      "query_available" : 0,
      "slot_empty[0]"   : 1,
      "slot_granted[1]" : 1,
      "slot_mask[1]"    : 0b0100,
    }),

    # B reuses exactly A's old bits in the same slot.
    _tv( _inputs( req_valid=1, req_mask=0b0011, req_id=2 ), {
      "req_granted"     : 1,
      "req_slot"        : 0,
      "grant_valid[0]"  : 1,
      "grant_mask[0]"   : 0b0011,
      "grant_epoch[0]"  : 2,
      "busy"            : 0b0100,
    }),

    # A's late completion has the old token and must not release B.
    _tv( _inputs( done_valid=1, done_slot=0, done_epoch=1,
                 query_mask=0b0011 ), {
      "done_ok"         : 0,
      "done_drop"       : 1,
      "busy"            : 0b0111,
      "query_available" : 0,
      "slot_granted[0]" : 1,
      "slot_mask[0]"    : 0b0011,
      "slot_epoch[0]"   : 2,
    }),
    _tv( _inputs( query_mask=0b0011 ), {
      "busy"            : 0b0111,
      "slot_granted[0]" : 1,
      "slot_mask[0]"    : 0b0011,
      "slot_epoch[0]"   : 2,
    }),

    # B completes normally.
    _tv( _inputs( done_valid=1, done_slot=0, done_epoch=2 ), {
      "done_ok"         : 1,
      "done_drop"       : 0,
      "busy"            : 0b0111,
    }),
    _tv( _inputs( query_mask=0b0011 ), {
      "busy"            : 0b0100,
      "query_available" : 1,
      "slot_empty[0]"   : 1,
    }),

    # A duplicate completion after B was released is also ignored.
    _tv( _inputs( done_valid=1, done_slot=0, done_epoch=2 ), {
      "done_ok"         : 0,
      "done_drop"       : 1,
      "busy"            : 0b0100,
    }),
  ], cmdline_opts )


#------------------------------------------------------------------------
# test_submit_status_and_full_table
#------------------------------------------------------------------------
def test_submit_status_and_full_table( cmdline_opts ):

  dut = ResourceBoard( 4, 1 )

  run_test( dut, [
    # Invalid empty request fails without creating an in-flight entry.
    _tv( _inputs( req_valid=1, req_mask=0b0000, req_id=1 ), {
      "req_accept"      : 0,
      "req_granted"     : 0,
      "req_waiting"     : 0,
      "req_failed"      : 1,
      "req_invalid"     : 1,
      "req_status"      : 3,
      "slot_empty[0]"   : 1,
      "busy"            : 0b0000,
    }),

    # A valid request is admitted and immediately granted.
    _tv( _inputs( req_valid=1, req_mask=0b0001, req_id=2 ), {
      "req_accept"      : 1,
      "req_granted"     : 1,
      "req_waiting"     : 0,
      "req_failed"      : 0,
      "req_invalid"     : 0,
      "req_status"      : 1,
      "grant_valid[0]"  : 1,
    }),

    # The single in-flight entry is full, so a second request fails.
    _tv( _inputs( req_valid=1, req_mask=0b0010, req_id=3 ), {
      "req_accept"      : 0,
      "req_granted"     : 0,
      "req_waiting"     : 0,
      "req_failed"      : 1,
      "req_invalid"     : 0,
      "req_status"      : 3,
      "req_ready"       : 0,
      "busy"            : 0b0001,
    }),
  ], cmdline_opts )
