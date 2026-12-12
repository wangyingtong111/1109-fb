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



// Entity "ReadTwoArraysTest" is "ReadTwoArraysTest" with:
// 	args={'A': 'uint(3, 8)', 'B': 'uint(5, 8)', 'IDX': 'uint(3)', 'XOUTA': 'uint(8)', 'XOUTB': 'uint(8)', 'XSTA': 'uint(2)', 'XSTB': 'uint(2)'}
// 	kwargs={}
module ReadTwoArraysTest(A, B, IDX, XOUTA, XOUTB, XSTA, XSTB);
  input logic [7: 0] A[3];
  input logic [7: 0] B[5];
  input logic [2: 0] IDX;
  output logic [7: 0] XOUTA;
  output logic [7: 0] XOUTB;
  output logic [1: 0] XSTA;
  output logic [1: 0] XSTB;
  always @(A or B or IDX)
  run : begin
    automatic logic [7: 0] XU_read0;
    automatic logic [1: 0] XU_read_st0;
    automatic logic [7: 0] XU_read1;
    automatic logic [1: 0] XU_read_st1;
    if (longint'(IDX) < 3) begin
      XU_read0 = A[longint'(IDX)];
      XU_read_st0 = 2'd0;
    end else begin
      XU_read0 = 8'd0;
      XU_read_st0 = 2'd2;
    end
    if (longint'(IDX) < 5) begin
      XU_read1 = B[longint'(IDX)];
      XU_read_st1 = 2'd0;
    end else begin
      XU_read1 = 8'd0;
      XU_read_st1 = 2'd2;
    end
    XOUTA = XU_read0;
    XOUTB = XU_read1;
    XSTA = XU_read_st0;
    XSTB = XU_read_st1;
  end
endmodule
