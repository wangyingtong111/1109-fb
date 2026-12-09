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
