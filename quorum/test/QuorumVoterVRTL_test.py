"""
==========================================================================
 QuorumVoterVRTL_test.py
==========================================================================
Translation-only checks for QuorumVoterRTL.

The environment ships no verilator/yosys binaries, so these tests run the
SystemVerilog translation pass and inspect the generated source instead
of co-simulating it. Cycle-accurate behavior is covered by the Python
backend tests in QuorumVoterRTL_test.py.
"""

import os

from pymtl3.passes.backends.verilog import VerilogTranslationPass

from ..QuorumVoterRTL import QuorumVoterRTL


def _translate( tmp_path ):
  dut = QuorumVoterRTL()
  dut.set_metadata( VerilogTranslationPass.enable, True )

  old_cwd = os.getcwd()
  os.chdir( tmp_path )
  try:
    dut.elaborate()
    dut.apply( VerilogTranslationPass() )
  finally:
    os.chdir( old_cwd )

  files = [ name for name in os.listdir( tmp_path ) if name.endswith( ".v" ) ]
  assert len( files ) == 1
  with open( os.path.join( tmp_path, files[0] ), encoding="utf-8" ) as f:
    return f.read()


def test_translation_has_no_latches( tmp_path ):
  verilog = _translate( tmp_path )
  assert "always_latch" not in verilog
  assert "always_ff" in verilog
  assert "always_comb" in verilog


def test_translation_encodes_three_states( tmp_path ):
  verilog = _translate( tmp_path )
  # Named localparams make the three conclusions visible in the RTL.
  assert "STATE_AGREE" in verilog
  assert "STATE_REJECT" in verilog
  assert "STATE_UNKNOWN" in verilog


def test_translation_uses_valid_gating( tmp_path ):
  verilog = _translate( tmp_path )
  # The stale-ballot filter must compare each valid bit against zero.
  assert "is_missing" in verilog
  assert "valid_in" in verilog
  # The missing bucket is the one that widens the unresolved interval.
  assert "acc_miss" in verilog


def test_translation_reports_weight_range_errors( tmp_path ):
  verilog = _translate( tmp_path )
  assert "CFG_ERR_WEIGHT_RANGE" in verilog
  assert "CFG_ERR_THRESHOLD" in verilog
