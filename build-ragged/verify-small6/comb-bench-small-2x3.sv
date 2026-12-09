module bench;
  logic [7:0] TABLE [0:1][0:2];
  logic [1:0] ROW;
  logic [1:0] COL;
  logic [2:0] ROW_LEN [0:1];
  logic [2:0] LAYOUT_ID;
  wire [7:0] ITEM;
  wire VALID;
  wire [2:0] STATUS;
  wire [1:0] DEC_ROW;
  wire [1:0] DEC_COL;
  wire [2:0] DEC_LEN;
  wire [2:0] DEC_LAYOUT;
  RaggedArrayLookup dut (
    .TABLE(TABLE), .ROW(ROW), .COL(COL), .ROW_LEN(ROW_LEN),
    .LAYOUT_ID(LAYOUT_ID), .ITEM(ITEM), .VALID(VALID), .STATUS(STATUS),
    .DEC_ROW(DEC_ROW), .DEC_COL(DEC_COL), .DEC_LEN(DEC_LEN),
    .DEC_LAYOUT(DEC_LAYOUT));

  integer failures = 0;
  task automatic check(
    input [7:0] exp_item,
    input exp_valid,
    input [2:0] exp_status,
    input [2:0] exp_len);
  begin
    #1;
    if (ITEM !== exp_item || VALID !== exp_valid || STATUS !== exp_status || DEC_LEN !== exp_len ||
        DEC_ROW !== ROW || DEC_COL !== COL || DEC_LAYOUT !== LAYOUT_ID) begin
      failures = failures + 1;
      $display("COMB_FAIL row=%0d col=%0d item=%h valid=%b status=%0d len=%0d | exp item=%h valid=%b status=%0d len=%0d",
               ROW, COL, ITEM, VALID, STATUS, DEC_LEN, exp_item, exp_valid, exp_status, exp_len);
    end
  end
  endtask

  initial begin
    TABLE[0][0] = 8'ha0;
    TABLE[0][1] = 8'ha1;
    TABLE[0][2] = 8'ha2;
    TABLE[1][0] = 8'hb0;
    TABLE[1][1] = 8'hb1;
    TABLE[1][2] = 8'hb2;
    LAYOUT_ID = 3'd1;
    ROW_LEN[0] = 3;
    ROW_LEN[1] = 3;
    ROW = 0; COL = 1; check(8'ha1, 1'b1, 0, 3);
    ROW = 0; COL = 3; check(8'h0, 1'b0, 2, 3);
    ROW = 1; COL = 2; check(8'hb2, 1'b1, 0, 3);
    ROW = 1; COL = 3; check(8'h0, 1'b0, 2, 3);
    ROW = 1; COL = 1; check(8'hb1, 1'b1, 0, 3);
    ROW_LEN[0] = 2; ROW = 0; COL = 2; check(8'h00, 1'b0, 2, 2);
    ROW_LEN[0] = 3; ROW = 0; COL = 2; check(8'ha2, 1'b1, 0, 3);
    ROW_LEN[1] = 0; ROW = 1; COL = 0; check(8'h00, 1'b0, 3, 0);
    ROW_LEN[1] = 1; ROW = 1; COL = 0; check(8'hb0, 1'b1, 0, 1);
    ROW = 2; COL = 0; check(8'h00, 1'b0, 1, 0);
    ROW = 3; COL = 3; check(8'h00, 1'b0, 1, 0);
    ROW_LEN[0] = 4; ROW = 0; COL = 0; check(8'h00, 1'b0, 4, 4);
    if (failures == 0) $display("VERIFICATION_PASSED comb %0s");
    else begin $display("COMB_FAILURES=%0d", failures); $fatal(1); end
    $finish;
  end
endmodule
