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



// Entity "RaggedArrayLookup" is "RaggedArrayLookup" with:
// 	args={'TABLE': 'uint(4, 8, 16)', 'ROW': 'uint(3)', 'COL': 'uint(4)', 'ROW_LEN': 'uint(4, 4)', 'LAYOUT_ID': 'uint(3)', 'ITEM': 'uint(16)', 'VALID': 'bits(1)', 'STATUS': 'uint(3)', 'DEC_ROW': 'uint(3)', 'DEC_COL': 'uint(4)', 'DEC_LEN': 'uint(4)', 'DEC_LAYOUT': 'uint(3)'}
// 	kwargs={}
module RaggedArrayLookup(TABLE, ROW, COL, ROW_LEN, LAYOUT_ID, ITEM, VALID, STATUS, DEC_ROW, DEC_COL, DEC_LEN, DEC_LAYOUT);
  input logic [15: 0] TABLE[4][8];
  input logic [2: 0] ROW;
  input logic [3: 0] COL;
  input logic [3: 0] ROW_LEN[4];
  input logic [2: 0] LAYOUT_ID;
  output logic [15: 0] ITEM;
  output logic VALID;
  output logic [2: 0] STATUS;
  output logic [2: 0] DEC_ROW;
  output logic [3: 0] DEC_COL;
  output logic [3: 0] DEC_LEN;
  output logic [2: 0] DEC_LAYOUT;
  always_comb
  lookup : begin
    ITEM = 16'd0;
    VALID = 1'(0);
    STATUS = 3'd1;
    DEC_ROW = ROW;
    DEC_COL = COL;
    DEC_LEN = 4'd0;
    DEC_LAYOUT = LAYOUT_ID;
    if (ROW < 3'd4) begin
      DEC_LEN = ROW_LEN[longint'(ROW)];
      if (ROW_LEN[longint'(ROW)] > 4'd8) begin
        STATUS = 3'd4;
      end else if (ROW_LEN[longint'(ROW)] == 4'd0) begin
        STATUS = 3'd3;
      end else if (COL >= ROW_LEN[longint'(ROW)]) begin
        STATUS = 3'd2;
      end else if (COL >= 4'd8) begin
        STATUS = 3'd2;
      end else begin
        STATUS = 3'd0;
        VALID = 1'(1);
        ITEM = TABLE[longint'(ROW)][longint'(COL)];
      end
    end
  end
endmodule
