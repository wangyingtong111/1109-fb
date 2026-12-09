module bench;
  logic [15:0] TABLE [0:3][0:7];
  logic [2:0] ROW;
  logic [3:0] COL;
  logic [3:0] ROW_LEN [0:3];
  logic [2:0] LAYOUT_ID;
  wire [15:0] ITEM;
  wire VALID;
  wire [2:0] STATUS;
  wire [2:0] DEC_ROW;
  wire [3:0] DEC_COL;
  wire [3:0] DEC_LEN;
  wire [2:0] DEC_LAYOUT;
  RaggedArrayLookup dut (
    .TABLE(TABLE), .ROW(ROW), .COL(COL), .ROW_LEN(ROW_LEN),
    .LAYOUT_ID(LAYOUT_ID), .ITEM(ITEM), .VALID(VALID), .STATUS(STATUS),
    .DEC_ROW(DEC_ROW), .DEC_COL(DEC_COL), .DEC_LEN(DEC_LEN),
    .DEC_LAYOUT(DEC_LAYOUT));

  integer failures = 0;
  task automatic check(
    input [15:0] exp_item,
    input exp_valid,
    input [2:0] exp_status,
    input [3:0] exp_len);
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
    TABLE[0][0] = 16'h1000;
    TABLE[0][1] = 16'h1001;
    TABLE[0][2] = 16'h1002;
    TABLE[0][3] = 16'h1003;
    TABLE[0][4] = 16'h1004;
    TABLE[0][5] = 16'h1005;
    TABLE[0][6] = 16'h1006;
    TABLE[0][7] = 16'h1007;
    TABLE[1][0] = 16'h1100;
    TABLE[1][1] = 16'h1101;
    TABLE[1][2] = 16'h1102;
    TABLE[1][3] = 16'h1103;
    TABLE[1][4] = 16'h1104;
    TABLE[1][5] = 16'h1105;
    TABLE[1][6] = 16'h1106;
    TABLE[1][7] = 16'h1107;
    TABLE[2][0] = 16'h1200;
    TABLE[2][1] = 16'h1201;
    TABLE[2][2] = 16'h1202;
    TABLE[2][3] = 16'h1203;
    TABLE[2][4] = 16'h1204;
    TABLE[2][5] = 16'h1205;
    TABLE[2][6] = 16'h1206;
    TABLE[2][7] = 16'h1207;
    TABLE[3][0] = 16'h1300;
    TABLE[3][1] = 16'h1301;
    TABLE[3][2] = 16'h1302;
    TABLE[3][3] = 16'h1303;
    TABLE[3][4] = 16'h1304;
    TABLE[3][5] = 16'h1305;
    TABLE[3][6] = 16'h1306;
    TABLE[3][7] = 16'h1307;
    LAYOUT_ID = 3'd1;
    ROW_LEN[0] = 8;
    ROW_LEN[1] = 8;
    ROW_LEN[2] = 8;
    ROW_LEN[3] = 8;
    ROW = 0; COL = 1; check(16'h1001, 1'b1, 0, 8);
    ROW = 0; COL = 8; check(16'h0, 1'b0, 2, 8);
    ROW = 3; COL = 7; check(16'h1307, 1'b1, 0, 8);
    ROW = 3; COL = 8; check(16'h0, 1'b0, 2, 8);
    ROW = 3; COL = 1; check(16'h1301, 1'b1, 0, 8);
    ROW_LEN[2] = 4; ROW = 2; COL = 3; check(16'h0213, 1'b1, 0, 4);
    ROW = 2; COL = 4; check(16'h0000, 1'b0, 2, 4);
    ROW_LEN[2] = 8; ROW = 2; COL = 7; check(16'h0217, 1'b1, 0, 8);
    ROW = 2; COL = 8; check(16'h0000, 1'b0, 2, 8);
    ROW_LEN[3] = 0; ROW = 3; COL = 0; check(16'h0000, 1'b0, 3, 0);
    ROW = 4; COL = 0; check(16'h0000, 1'b0, 1, 0);
    if (failures == 0) $display("VERIFICATION_PASSED comb %0s");
    else begin $display("COMB_FAILURES=%0d", failures); $fatal(1); end
    $finish;
  end
endmodule
