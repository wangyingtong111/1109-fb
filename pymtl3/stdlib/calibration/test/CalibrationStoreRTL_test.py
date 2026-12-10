"""
==========================================================================
CalibrationStoreRTL_test.py
==========================================================================
Cycle-level tests for the atomic calibration-pair store.
"""

import pytest
import os

from pymtl3 import *
from pymtl3.passes.backends.verilog import VerilogTranslationPass

from ..CalibrationStoreRTL import CalibrationStoreRTL


def _make_dut( data_nbits=8, hist_entries=4, inflight=2 ):
  dut = CalibrationStoreRTL( data_nbits, hist_entries, inflight )
  dut.apply( DefaultPassGroup() )
  dut.sim_reset()
  _idle( dut )
  dut.sim_tick()
  return dut


def _idle( dut ):
  dut.cand_valid   @= 0
  dut.cand_ref     @= 0
  dut.cand_comp    @= 0
  dut.commit_en    @= 0
  dut.hist_en      @= 0
  dut.hist_gen     @= 0
  dut.hist_resp_rdy @= 1


def _commit( dut, ref, comp, valid=1 ):
  dut.cand_valid @= valid
  dut.cand_ref   @= ref
  dut.cand_comp  @= comp
  dut.commit_en  @= 1


def _read_held( dut ):
  return (
    int( dut.held_val ), int( dut.held_gen ), int( dut.held_ref ),
    int( dut.held_comp ), int( dut.held_result ), int( dut.held_ovf ),
  )


def _read_event( dut ):
  return (
    int( dut.event_val ), int( dut.event_gen ), int( dut.event_ref ),
    int( dut.event_comp ), int( dut.event_result ), int( dut.event_ovf ),
  )


def _hist_request( dut, gen ):
  dut.hist_en  @= 1
  dut.hist_gen @= gen


def _read_hist( dut ):
  return (
    int( dut.hist_resp_val ), int( dut.hist_resp_hit ),
    int( dut.hist_resp_gen ),
    int( dut.hist_resp_ref ), int( dut.hist_resp_comp ),
    int( dut.hist_resp_result ), int( dut.hist_resp_ovf ),
  )


def test_reset_exposes_no_calibration():
  dut = _make_dut()
  assert int( dut.held_val ) == 0
  assert int( dut.held_gen ) == 0
  assert int( dut.event_val ) == 0
  assert int( dut.hist_resp_val ) == 0

  for _ in range( 3 ):
    dut.sim_tick()
    assert int( dut.held_val ) == 0
    assert int( dut.event_val ) == 0


def test_uncommitted_candidate_changes_never_become_visible():
  dut = _make_dut()

  _commit( dut, 10, 3 )
  dut.sim_eval_combinational()
  assert _read_event( dut ) == ( 1, 1, 10, 3, 13, 0 )
  dut.sim_tick()

  _idle( dut )
  dut.sim_tick()
  assert _read_held( dut ) == ( 1, 1, 10, 3, 13, 0 )

  # Change both candidate fields repeatedly without asserting a commit.
  for ref, comp in [ ( 20, 9 ), ( 40, 7 ), ( 5, 100 ) ]:
    dut.cand_valid @= 1
    dut.cand_ref   @= ref
    dut.cand_comp  @= comp
    dut.commit_en  @= 0
    for _ in range( 2 ):
      dut.sim_tick()
      assert _read_held( dut ) == ( 1, 1, 10, 3, 13, 0 )
      assert int( dut.event_val ) == 0


def test_event_is_a_single_cycle_pulse_and_later_read_is_zero():
  dut = _make_dut()

  _commit( dut, 11, 4 )
  dut.sim_eval_combinational()
  assert _read_event( dut ) == ( 1, 1, 11, 4, 15, 0 )
  dut.sim_tick()

  _idle( dut )
  for _ in range( 4 ):
    dut.sim_tick()
    assert _read_event( dut ) == ( 0, 0, 0, 0, 0, 0 )


def test_invalid_commit_is_rejected_and_keeps_active_pair():
  dut = _make_dut()

  _commit( dut, 10, 3 )
  dut.sim_tick()
  _idle( dut )
  dut.sim_tick()

  _commit( dut, 90, 9, valid=0 )
  dut.sim_eval_combinational()
  assert int( dut.commit_ack ) == 0
  assert int( dut.event_val ) == 0
  dut.sim_tick()

  _idle( dut )
  dut.sim_tick()
  assert _read_held( dut ) == ( 1, 1, 10, 3, 13, 0 )


def test_identical_configurations_get_distinct_effective_generations():
  dut = _make_dut()

  for expected_gen in [ 1, 2, 3 ]:
    _commit( dut, 12, 6 )
    dut.sim_eval_combinational()
    assert int( dut.commit_ack ) == 1
    assert int( dut.commit_gen ) == expected_gen
    assert _read_event( dut ) == ( 1, expected_gen, 12, 6, 18, 0 )
    dut.sim_tick()
    _idle( dut )
    dut.sim_tick()
    assert _read_held( dut ) == ( 1, expected_gen, 12, 6, 18, 0 )


def test_signed_overflow_is_flagged_but_calibration_still_becomes_active():
  dut = _make_dut( data_nbits=8 )

  _commit( dut, b8( 50 ), b8( 20 ) )
  dut.sim_tick()
  _idle( dut )
  dut.sim_tick()
  assert _read_held( dut ) == ( 1, 1, 50, 20, 70, 0 )

  # 100 + 50 = 150 does not fit signed 8-bit range.
  _commit( dut, b8( 100 ), b8( 50 ) )
  dut.sim_eval_combinational()
  assert int( dut.commit_ovf ) == 1
  assert _read_event( dut ) == ( 1, 2, 100, 50, 150, 1 )
  dut.sim_tick()
  _idle( dut )
  dut.sim_tick()
  assert _read_held( dut ) == ( 1, 2, 100, 50, 150, 1 )

  # Negative overflow: -100 + -50 wraps to 106 in 8 bits.
  _commit( dut, b8( -100 ), b8( -50 ) )
  dut.sim_eval_combinational()
  assert int( dut.commit_ovf ) == 1
  assert _read_event( dut ) == ( 1, 3, 156, 206, 106, 1 )
  dut.sim_tick()
  _idle( dut )
  dut.sim_tick()
  assert _read_held( dut ) == ( 1, 3, 156, 206, 106, 1 )


def test_history_lookup_has_one_cycle_latency_and_misses_report_zero():
  dut = _make_dut()

  for ref, comp in [ ( 10, 3 ), ( 20, 5 ), ( 30, 7 ) ]:
    _commit( dut, ref, comp )
    dut.sim_tick()
    _idle( dut )
    dut.sim_tick()

  _hist_request( dut, 2 )
  dut.sim_tick()

  _idle( dut )
  dut.sim_eval_combinational()
  assert _read_hist( dut ) == ( 1, 1, 2, 20, 5, 25, 0 )
  dut.sim_tick()

  # Generation zero was never written, so the response reports invalid zero.
  _hist_request( dut, 0 )
  dut.sim_tick()
  _idle( dut )
  dut.sim_eval_combinational()
  assert _read_hist( dut ) == ( 1, 0, 0, 0, 0, 0, 0 )


def test_continuous_history_requests_sustain_one_response_per_cycle():
  dut = _make_dut( inflight=4 )

  for ref, comp in [ ( 1, 1 ), ( 2, 2 ), ( 3, 3 ), ( 4, 4 ) ]:
    _commit( dut, ref, comp )
    dut.sim_tick()
    _idle( dut )
    dut.sim_tick()

  gens = [ 1, 2, 3, 4 ]
  expected = {
    1: ( 1, 1, 1, 1, 2, 0 ),
    2: ( 1, 2, 2, 2, 4, 0 ),
    3: ( 1, 3, 3, 3, 6, 0 ),
    4: ( 1, 4, 4, 4, 8, 0 ),
  }

  # Back-to-back requests, one per cycle.
  dut.hist_resp_rdy @= 0
  for gen in gens:
    _hist_request( dut, gen )
    dut.sim_tick()

  # Back-to-back responses, one per cycle, in the same order.
  _idle( dut )
  dut.hist_resp_rdy @= 1
  for gen in gens:
    dut.sim_eval_combinational()
    val, hit, rgen, ref, comp, result, ovf = _read_hist( dut )
    assert ( val, hit, rgen, ref, comp, result, ovf ) == (
      1, *expected[gen]
    )
    dut.sim_tick()


def test_inflight_lookup_is_not_preempted_by_a_later_commit():
  dut = _make_dut( hist_entries=2, inflight=2 )

  _commit( dut, 10, 3 )
  dut.sim_tick()
  _idle( dut )
  dut.sim_tick()

  # Start a lookup for generation 1.
  _hist_request( dut, 1 )
  assert int( dut.hist_rdy ) == 1
  dut.sim_tick()

  # Before draining the response, a new commit wraps and overwrites slot 1.
  _idle( dut )
  dut.hist_resp_rdy @= 0
  _commit( dut, 99, 1 )
  dut.sim_tick()
  _idle( dut )
  dut.hist_resp_rdy @= 0
  dut.sim_tick()

  # The buffered response still describes the generation captured at request.
  dut.sim_eval_combinational()
  assert _read_hist( dut ) == ( 1, 1, 1, 10, 3, 13, 0 )


def test_backpressure_keeps_every_response_and_does_not_corrupt_order():
  dut = _make_dut( inflight=2 )

  _commit( dut, 7, 2 )
  dut.sim_tick()
  _idle( dut )
  dut.sim_tick()
  _commit( dut, 8, 2 )
  dut.sim_tick()
  _idle( dut )
  dut.sim_tick()

  dut.hist_resp_rdy @= 0
  _hist_request( dut, 1 )
  dut.sim_tick()
  _hist_request( dut, 2 )
  dut.sim_tick()

  # A third request in the same cycle sees both in-flight slots reserved.
  _hist_request( dut, 1 )
  dut.hist_en      @= 1
  dut.hist_gen     @= 1
  dut.hist_resp_rdy @= 0
  dut.sim_eval_combinational()
  assert int( dut.hist_rdy ) == 0
  dut.sim_tick()

  dut.hist_resp_rdy @= 1
  dut.sim_eval_combinational()
  assert _read_hist( dut ) == ( 1, 1, 1, 7, 2, 9, 0 )
  dut.sim_tick()
  dut.sim_eval_combinational()
  assert _read_hist( dut ) == ( 1, 1, 2, 8, 2, 10, 0 )


def test_generation_wraps_and_reuses_history_slot():
  dut = _make_dut( hist_entries=2, inflight=2 )

  for gen, ( ref, comp ) in enumerate(
    [ ( 1, 1 ), ( 2, 2 ), ( 3, 3 ), ( 4, 4 ), ( 5, 5 ) ], start=1
  ):
    _commit( dut, ref, comp )
    dut.sim_tick()
    _idle( dut )
    dut.sim_tick()
    assert int( dut.held_gen ) == ( ( gen - 1 ) % 2 ) + 1

  # Generation tags repeat with period hist_entries + 1; the newest two
  # generations are still present in the two-entry ring.
  for gen, ref, comp, result in [ ( 2, 4, 4, 8 ), ( 1, 5, 5, 10 ) ]:
    _hist_request( dut, gen )
    dut.sim_tick()
    _idle( dut )
    dut.sim_eval_combinational()
    assert _read_hist( dut ) == ( 1, 1, gen, ref, comp, result, 0 )
    dut.sim_tick()

  # Generation 3 has been evicted; its slot now carries generation 1.
  _hist_request( dut, 3 )
  dut.sim_tick()
  _idle( dut )
  dut.sim_eval_combinational()
  assert _read_hist( dut ) == ( 1, 0, 3, 0, 0, 0, 0 )


def test_single_history_entry_still_supports_lookup_and_held_view():
  dut = _make_dut( hist_entries=1, inflight=1 )

  _commit( dut, 9, 2 )
  dut.sim_tick()
  _idle( dut )
  dut.sim_tick()
  assert int( dut.held_gen ) == 1

  _hist_request( dut, 1 )
  dut.sim_tick()
  _idle( dut )
  dut.sim_eval_combinational()
  assert _read_hist( dut ) == ( 1, 1, 1, 9, 2, 11, 0 )

  # Every accepted commit wraps generation back to 1 for a single-entry ring.
  _commit( dut, 30, 4 )
  dut.sim_tick()
  _idle( dut )
  dut.sim_tick()
  assert _read_held( dut ) == ( 1, 1, 30, 4, 34, 0 )

  _hist_request( dut, 1 )
  dut.sim_tick()
  _idle( dut )
  dut.sim_eval_combinational()
  assert _read_hist( dut ) == ( 1, 1, 1, 30, 4, 34, 0 )


def test_translate_to_verilog():
  module_name = "CalibrationStoreRTL_translation"
  output_file = module_name + "__pickled.v"
  if os.path.exists( output_file ):
    os.remove( output_file )

  dut = CalibrationStoreRTL( data_nbits=8, hist_entries=4, inflight=2 )
  dut.elaborate()
  dut.set_metadata( VerilogTranslationPass.enable, True )
  dut.set_metadata( VerilogTranslationPass.explicit_module_name,
                     module_name )
  dut.apply( VerilogTranslationPass() )

  assert dut.get_metadata( VerilogTranslationPass.translated ) is True
  translated_file = dut.get_metadata(
    VerilogTranslationPass.translated_filename
  )
  with open( translated_file ) as f:
    translated = f.read()
  assert module_name in translated
  assert "latch" not in translated.lower()
  os.remove( translated_file )
