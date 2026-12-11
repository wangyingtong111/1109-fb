"""
======================================================================
crossbars_test.py
======================================================================
"""
from pymtl3 import *
from pymtl3.stdlib.test_utils import TestVectorSimulator

from ..crossbars import Crossbar


#-----------------------------------------------------------------------
# run_test_crossbar
#-----------------------------------------------------------------------
# Test vector layout: [ in_[0..n_inlets), sel[0..n_outlets),
#                       out[0..n_outlets) ]
def run_test_crossbar( model, test_vectors ):

  # Define functions mapping the test vector to ports in model

  def tv_in( model, test_vector ):
    n_in  = len( model.in_ )
    n_out = len( model.out )

    for i in range(n_in):
      model.in_[i] @= test_vector[i]
    for i in range(n_out):
      model.sel[i] @= test_vector[n_in+i]

  def tv_out( model, test_vector ):
    n_in  = len( model.in_ )
    n_out = len( model.out )

    for i in range(n_out):
      assert model.out[i] == test_vector[n_in+n_out+i]

  # Run the test

  sim = TestVectorSimulator( model, test_vectors, tv_in, tv_out )
  sim.run_test()

#-----------------------------------------------------------------------
# test_crossbar3
#-----------------------------------------------------------------------

def test_crossbar3():
  run_test_crossbar( Crossbar( 3, Bits16 ), [
    [ 0xdead, 0xbeef, 0xcafe, 0, 1, 2, 0xdead, 0xbeef, 0xcafe ],
    [ 0xdead, 0xbeef, 0xcafe, 0, 2, 1, 0xdead, 0xcafe, 0xbeef ],
    [ 0xdead, 0xbeef, 0xcafe, 1, 2, 0, 0xbeef, 0xcafe, 0xdead ],
    [ 0xdead, 0xbeef, 0xcafe, 1, 0, 2, 0xbeef, 0xdead, 0xcafe ],
    [ 0xdead, 0xbeef, 0xcafe, 2, 1, 0, 0xcafe, 0xbeef, 0xdead ],
    [ 0xdead, 0xbeef, 0xcafe, 2, 0, 1, 0xcafe, 0xdead, 0xbeef ],
  ])

#-----------------------------------------------------------------------
# test_crossbar3_out_of_range_sel
#-----------------------------------------------------------------------
# A 3-input crossbar has 2-bit select signals which can encode the
# unassigned input number 3. Selecting it must not crash the Python
# simulation; the output drives the zero value instead. Switching from
# a legal select to the unassigned number and back must combinationally
# produce three well-defined results on three consecutive cycles.

def test_crossbar3_out_of_range_sel():
  run_test_crossbar( Crossbar( 3, Bits16 ), [
    [ 0xdead, 0xbeef, 0xcafe, 0, 1, 2, 0xdead, 0xbeef, 0xcafe ],
    [ 0xdead, 0xbeef, 0xcafe, 3, 1, 3,      0, 0xbeef,      0 ],
    [ 0xdead, 0xbeef, 0xcafe, 2, 3, 0, 0xcafe,      0, 0xdead ],
    [ 0xdead, 0xbeef, 0xcafe, 0, 1, 2, 0xdead, 0xbeef, 0xcafe ],
  ])

#-----------------------------------------------------------------------
# test_crossbar_nonsquare
#-----------------------------------------------------------------------
# Different numbers of inputs and outlets. Two enabled outlets can
# select the same input in the same cycle, and a zero input is still
# a valid selection.

def test_crossbar_3_to_2():
  run_test_crossbar( Crossbar( 3, 2, Bits16 ), [
    [ 0xdead, 0xbeef, 0xcafe, 0, 1, 0xdead, 0xbeef ],
    [ 0xdead, 0xbeef, 0xcafe, 2, 2, 0xcafe, 0xcafe ],
    [ 0xdead, 0xbeef, 0xcafe, 3, 0,      0, 0xdead ],
    [      0, 0xbeef, 0xcafe, 0, 0,      0,      0 ],
  ])

def test_crossbar_1_to_3():
  run_test_crossbar( Crossbar( 1, 3, Bits16 ), [
    [ 0xdead, 0, 0, 0, 0xdead, 0xdead, 0xdead ],
    [ 0xdead, 1, 0, 1,      0, 0xdead,      0 ],
    [      0, 0, 0, 0,      0,      0,      0 ],
  ])

def test_crossbar_9_to_3():
  run_test_crossbar( Crossbar( 9, 3, Bits16 ), [
    [ 1, 2, 3, 4, 5, 6, 7, 8, 9, 0, 4, 8, 1, 5, 9 ],
    [ 1, 2, 3, 4, 5, 6, 7, 8, 9, 9, 2, 15, 0, 3, 0 ],
    [ 1, 2, 3, 4, 5, 6, 7, 8, 9, 8, 8, 8, 9, 9, 9 ],
  ])

#-----------------------------------------------------------------------
# test_crossbar_disabled_outlets
#-----------------------------------------------------------------------
# Disabled outlets keep their original port indices, constantly drive
# zero, and are not affected by any select or input toggling.

def test_crossbar_disabled_outlets():
  run_test_crossbar( Crossbar( 3, 4, Bits16, disabled_outlets=[1, 3] ), [
    [ 0xdead, 0xbeef, 0xcafe, 0, 2, 1, 3, 0xdead, 0, 0xbeef, 0 ],
    [ 0xdead, 0xbeef, 0xcafe, 2, 0, 2, 1, 0xcafe, 0, 0xcafe, 0 ],
    [ 0xdead, 0xbeef, 0xcafe, 3, 3, 3, 3,      0, 0,      0, 0 ],
    [ 0xdead, 0xbeef, 0xcafe, 1, 1, 0, 2, 0xbeef, 0, 0xdead, 0 ],
  ])

def test_crossbar_enabled_outlets():
  run_test_crossbar( Crossbar( 3, 4, Bits16, enabled_outlets=[0, 2] ), [
    [ 0xdead, 0xbeef, 0xcafe, 0, 2, 1, 3, 0xdead, 0, 0xbeef, 0 ],
    [ 0xdead, 0xbeef, 0xcafe, 2, 0, 2, 1, 0xcafe, 0, 0xcafe, 0 ],
    [ 0xdead, 0xbeef, 0xcafe, 1, 1, 0, 2, 0xbeef, 0, 0xdead, 0 ],
  ])

#-----------------------------------------------------------------------
# test_crossbar_bitstruct
#-----------------------------------------------------------------------
# Packed-struct data type on a non-square configuration. All struct
# fields are preserved through the crossbar.

@bitstruct
class Point:
  x : Bits8
  y : Bits8

def test_crossbar_bitstruct():
  run_test_crossbar( Crossbar( 3, 2, Point ), [
    [ Point(1,2), Point(3,4), Point(5,6), 0, 1, Point(1,2), Point(3,4) ],
    [ Point(1,2), Point(3,4), Point(5,6), 2, 2, Point(5,6), Point(5,6) ],
    [ Point(1,2), Point(3,4), Point(5,6), 3, 0, Point(0,0), Point(1,2) ],
    [ Point(0,0), Point(3,4), Point(5,6), 0, 0, Point(0,0), Point(0,0) ],
  ])

def test_crossbar_bitstruct_disabled():
  run_test_crossbar( Crossbar( 3, 3, Point, disabled_outlets=[1] ), [
    [ Point(1,2), Point(3,4), Point(5,6), 0, 2, 1,
      Point(1,2), Point(0,0), Point(3,4) ],
    [ Point(1,2), Point(3,4), Point(5,6), 3, 0, 2,
      Point(0,0), Point(0,0), Point(5,6) ],
  ])
