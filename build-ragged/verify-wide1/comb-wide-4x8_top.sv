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
