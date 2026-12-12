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



// Entity "ReadNestedTest" is "ReadNestedTest" with:
// 	args={'A': 'uint(2, 3, 8)', 'ROW': 'uint(1)', 'COL': 'uint(2)', 'XOUT': 'uint(8)', 'XSTAT': 'uint(2)'}
// 	kwargs={}
module ReadNestedTest(A, ROW, COL, XOUT, XSTAT);
  input logic [7: 0] A[2][3];
  input logic [0: 0] ROW;
  input logic [1: 0] COL;
  output logic [7: 0] XOUT;
  output logic [1: 0] XSTAT;
  always @(A or ROW or COL)
  run : begin
    automatic logic [7: 0] XU_read0;
    automatic logic [1: 0] XU_read_st0;
    if ((longint'(ROW) < 2) && (longint'(COL) < 3)) begin
      XU_read0 = A[longint'(ROW)][longint'(COL)];
      XU_read_st0 = 2'd0;
    end else begin
      XU_read0 = 8'd0;
      XU_read_st0 = 2'd2;
    end
    XOUT = XU_read0;
    XSTAT = XU_read_st0;
  end
endmodule
