"""
==========================================================================
 translate_quorum.py
==========================================================================
Translate QuorumVoterRTL into SystemVerilog for inspection.

The generated file is written into quorum/build. This environment does
not ship verilator/yosys binaries, so translation stops at producing the
SystemVerilog source; the Python backend provides cycle-accurate
simulation in the pytest suite.
"""

import os
import shutil
import sys

from pymtl3.passes.backends.verilog import VerilogTranslationPass

# Make the repo root importable when the script is run directly.
_here = os.path.dirname( os.path.abspath( __file__ ) )
_root = os.path.dirname( _here )
if _root not in sys.path:
  sys.path.insert( 0, _root )

from quorum.QuorumVoterRTL import QuorumVoterRTL


def main():
  out_dir = os.path.join( _here, "build" )
  if os.path.isdir( out_dir ):
    for name in os.listdir( out_dir ):
      os.remove( os.path.join( out_dir, name ) )
  os.makedirs( out_dir, exist_ok=True )

  dut = QuorumVoterRTL()
  dut.set_metadata( VerilogTranslationPass.enable, True )

  old_cwd = os.getcwd()
  os.chdir( out_dir )
  try:
    dut.elaborate()
    dut.apply( VerilogTranslationPass() )
  finally:
    os.chdir( old_cwd )

  generated = [
    name for name in os.listdir( out_dir ) if name.endswith( ".v" )
  ]
  assert generated, "translation produced no Verilog file"
  source = os.path.join( out_dir, generated[0] )
  path = os.path.join( out_dir, "QuorumVoterRTL.v" )
  shutil.copyfile( source, path )
  print( f"Translation finished: {path}" )


if __name__ == "__main__":
  main()
