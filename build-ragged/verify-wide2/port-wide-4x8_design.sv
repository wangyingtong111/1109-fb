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



// Entity "RaggedCalibrationReadPort" is "RaggedCalibrationReadPort" with:
// 	args={'CLK': 'bits(1)', 'RST_N': 'bits(1)', 'REQ_VALID': 'bits(1)', 'REQ_READY': 'bits(1)', 'ROW': 'uint(3)', 'COL': 'uint(4)', 'ROW_LEN': 'uint(4, 4)', 'TABLE': 'uint(4, 8, 16)', 'LAYOUT_ID': 'uint(3)', 'TAG': 'uint(8)', 'RSP_VALID': 'bits(1)', 'RSP_READY': 'bits(1)', 'ITEM': 'uint(16)', 'VALID': 'bits(1)', 'STATUS': 'uint(3)', 'RSP_ROW': 'uint(3)', 'RSP_COL': 'uint(4)', 'RSP_LEN': 'uint(4)', 'RSP_LAYOUT': 'uint(3)', 'RSP_TAG': 'uint(8)'}
// 	kwargs={}
module RaggedCalibrationReadPort(CLK, RST_N, REQ_VALID, REQ_READY, ROW, COL, ROW_LEN, TABLE, LAYOUT_ID, TAG, RSP_VALID, RSP_READY, ITEM, VALID, STATUS, RSP_ROW, RSP_COL, RSP_LEN, RSP_LAYOUT, RSP_TAG);
  input logic CLK;
  input logic RST_N;
  input logic REQ_VALID;
  output logic REQ_READY;
  input logic [2: 0] ROW;
  input logic [3: 0] COL;
  input logic [3: 0] ROW_LEN[4];
  input logic [15: 0] TABLE[4][8];
  input logic [2: 0] LAYOUT_ID;
  input logic [7: 0] TAG;
  output logic RSP_VALID;
  input logic RSP_READY;
  output logic [15: 0] ITEM;
  output logic VALID;
  output logic [2: 0] STATUS;
  output logic [2: 0] RSP_ROW;
  output logic [3: 0] RSP_COL;
  output logic [3: 0] RSP_LEN;
  output logic [2: 0] RSP_LAYOUT;
  output logic [7: 0] RSP_TAG;
  logic [15: 0] queue_data[8];
  logic [2: 0] queue_status[8];
  logic [2: 0] queue_row[8];
  logic [3: 0] queue_col[8];
  logic [3: 0] queue_len[8];
  logic [2: 0] queue_layout[8];
  logic [7: 0] queue_tag[8];
  logic [3: 0] queue_count;
  logic [2: 0] queue_head;
  logic [2: 0] queue_tail;
  assign REQ_READY = 1'(queue_count < 4'd8);
  assign RSP_VALID = 1'(queue_count != 4'd0);
  assign VALID = RSP_VALID & 1'(queue_status[longint'(queue_head)] == 3'd0);
  assign ITEM = (queue_count != 4'd0) ? queue_data[longint'(queue_head)] : 16'd0;
  assign STATUS = (queue_count != 4'd0) ? queue_status[longint'(queue_head)] : 3'd0;
  assign RSP_ROW = (queue_count != 4'd0) ? queue_row[longint'(queue_head)] : 3'd0;
  assign RSP_COL = (queue_count != 4'd0) ? queue_col[longint'(queue_head)] : 4'd0;
  assign RSP_LEN = (queue_count != 4'd0) ? queue_len[longint'(queue_head)] : 4'd0;
  assign RSP_LAYOUT = (queue_count != 4'd0) ? queue_layout[longint'(queue_head)] : 3'd0;
  assign RSP_TAG = (queue_count != 4'd0) ? queue_tag[longint'(queue_head)] : 8'd0;
  always_ff @(posedge CLK)
  update : begin
    if (RST_N != 1'(1)) begin
      queue_count <= 4'd0;
      queue_head <= 3'd0;
      queue_tail <= 3'd0;
    end else begin
      queue_count <= (queue_count + 4'(REQ_VALID & REQ_READY)) - 4'(RSP_VALID & RSP_READY);
      if (&(REQ_VALID & REQ_READY)) begin
        queue_row[longint'(queue_tail)] <= ROW;
        queue_col[longint'(queue_tail)] <= COL;
        queue_layout[longint'(queue_tail)] <= LAYOUT_ID;
        queue_tag[longint'(queue_tail)] <= TAG;
        if (ROW < 3'd4) begin
          queue_len[longint'(queue_tail)] <= ROW_LEN[longint'(ROW)];
          if (ROW_LEN[longint'(ROW)] > 4'd8) begin
            queue_status[longint'(queue_tail)] <= 3'd4;
            queue_data[longint'(queue_tail)] <= 16'd0;
          end else if (ROW_LEN[longint'(ROW)] == 4'd0) begin
            queue_status[longint'(queue_tail)] <= 3'd3;
            queue_data[longint'(queue_tail)] <= 16'd0;
          end else if (COL >= ROW_LEN[longint'(ROW)]) begin
            queue_status[longint'(queue_tail)] <= 3'd2;
            queue_data[longint'(queue_tail)] <= 16'd0;
          end else if (COL >= 4'd8) begin
            queue_status[longint'(queue_tail)] <= 3'd2;
            queue_data[longint'(queue_tail)] <= 16'd0;
          end else begin
            queue_status[longint'(queue_tail)] <= 3'd0;
            queue_data[longint'(queue_tail)] <= TABLE[longint'(ROW)][longint'(COL)];
          end
        end else begin
          queue_len[longint'(queue_tail)] <= 4'd0;
          queue_status[longint'(queue_tail)] <= 3'd1;
          queue_data[longint'(queue_tail)] <= 16'd0;
        end
        queue_tail <= (queue_tail + 1) % 8;
      end
      if (&(RSP_VALID & RSP_READY)) begin
        queue_head <= (queue_head + 1) % 8;
      end
    end
  end
endmodule
