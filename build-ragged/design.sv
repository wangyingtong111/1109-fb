/* verilator lint_off WIDTH */

`timescale 1 ns / 100 ps


package fp;
  let MAX(A, B) = ((A > B) ? A : B);
  let MIN(A, B) = ((A > B) ? B : A);
  let ABS(A) = (($signed(A) >= 0) ? A : -$signed(A));
  let FABS(A) = ((A >= 0.0) ? A : -A);

  let EXP_OFFSET(NX) = (2**(NX - 1) - 1);
endpackage

// This in theory should be a typedef within the FPU interface, but then
// many HDL tools do not support hierarchical type dereferencing.
`define IEEE754(NX, NM) \
struct packed { \
  logic  sign; \
  logic [NX - 1: 0] exp; \
  logic [NM - 1: 0] mant; \
  }


// PyXHDL support functions.

package pyxhdl;

  function automatic bit float_equal(real value, real ref_value, real eps);
    real toll = fp::MAX(fp::FABS(value), fp::FABS(ref_value)) * eps;

    begin
      float_equal = (fp::FABS(value - ref_value) < toll) ? 1'b1 : 1'b0;
    end
  endfunction
endpackage



// Entity "RawArrayLookup" is "RawArrayLookup" with:
// 	args={'A': 'uint(2, 3, 8)', 'ROW': 'bits(1)', 'COL': 'uint(2)', 'ITEM': 'uint(8)', 'ACCEPTED': 'bits(1)'}
// 	kwargs={}
module RawArrayLookup(A, ROW, COL, ITEM, ACCEPTED);
  input logic [7: 0] A[2][3];
  input logic ROW;
  input logic [1: 0] COL;
  output logic [7: 0] ITEM;
  output logic ACCEPTED;
  always_comb
  run : begin
    ITEM = A[longint'(ROW)][longint'(COL)];
    ACCEPTED = 1'(1);
  end
endmodule
