module bench;
  logic CLK = 0, RST_N = 0;
  logic REQ_VALID = 0, REQ_READY;
  logic [2:0] ROW = 0;
  logic [3:0] COL = 0;
  logic [3:0] ROW_LEN [0:3];
  logic [15:0] TABLE [0:3][0:7];
  logic [2:0] LAYOUT_ID = 0;
  logic [7:0] TAG = 0;
  wire RSP_VALID;
  logic RSP_READY = 1;
  wire [15:0] ITEM;
  wire VALID;
  wire [2:0] STATUS;
  wire [2:0] RSP_ROW;
  wire [3:0] RSP_COL;
  wire [3:0] RSP_LEN;
  wire [2:0] RSP_LAYOUT;
  wire [7:0] RSP_TAG;
  always #5 CLK = ~CLK;
  RaggedCalibrationReadPort dut (
    .CLK(CLK), .RST_N(RST_N), .REQ_VALID(REQ_VALID), .REQ_READY(REQ_READY),
    .ROW(ROW), .COL(COL), .ROW_LEN(ROW_LEN), .TABLE(TABLE),
    .LAYOUT_ID(LAYOUT_ID), .TAG(TAG), .RSP_VALID(RSP_VALID), .RSP_READY(RSP_READY),
    .ITEM(ITEM), .VALID(VALID), .STATUS(STATUS), .RSP_ROW(RSP_ROW),
    .RSP_COL(RSP_COL), .RSP_LEN(RSP_LEN), .RSP_LAYOUT(RSP_LAYOUT), .RSP_TAG(RSP_TAG));

  integer failures = 0;
  integer checked = 0;
  logic burst_mode = 0;
  integer burst_count = 0;
  always @(posedge CLK) begin
    if (burst_mode === 1'b1 && RSP_VALID === 1'b1 && RSP_READY === 1'b1) begin
      $display("BURST_RSP tag=%0d item=%h valid=%b status=%0d row=%0d col=%0d len=%0d layout=%0d",
               RSP_TAG, ITEM, VALID, STATUS, RSP_ROW, RSP_COL, RSP_LEN, RSP_LAYOUT);
      burst_count = burst_count + 1;
    end
  end
  task automatic drive_request(
    input [2:0] req_row,
    input [3:0] req_col,
    input [2:0] req_layout,
    input [7:0] req_tag);
  begin
    @(negedge CLK);
    ROW = req_row; COL = req_col; LAYOUT_ID = req_layout; TAG = req_tag;
    REQ_VALID = 1;
    @(posedge CLK);
    while (REQ_READY !== 1'b1) @(posedge CLK);
    @(negedge CLK); REQ_VALID = 0;
  end
  endtask

  task automatic check_response(
    input [15:0] exp_item,
    input exp_valid,
    input [2:0] exp_status,
    input [2:0] exp_row,
    input [3:0] exp_col,
    input [3:0] exp_len,
    input [2:0] exp_layout,
    input [7:0] exp_tag);
  begin
    wait (RSP_VALID === 1'b1);
    #1;
    checked = checked + 1;
    if (ITEM !== exp_item || VALID !== exp_valid || STATUS !== exp_status ||
        RSP_ROW !== exp_row || RSP_COL !== exp_col || RSP_LEN !== exp_len ||
        RSP_LAYOUT !== exp_layout || RSP_TAG !== exp_tag) begin
      failures = failures + 1;
      $display("PORT_FAIL checked=%0d got item=%h valid=%b status=%0d row=%0d col=%0d len=%0d layout=%0d tag=%0d",
               checked, ITEM, VALID, STATUS, RSP_ROW, RSP_COL, RSP_LEN, RSP_LAYOUT, RSP_TAG);
      $display("PORT_EXP item=%h valid=%b status=%0d row=%0d col=%0d len=%0d layout=%0d tag=%0d",
               exp_item, exp_valid, exp_status, exp_row, exp_col, exp_len, exp_layout, exp_tag);
    end
  end
  endtask

  task automatic consume_checked(
    input [15:0] exp_item,
    input exp_valid,
    input [2:0] exp_status,
    input [2:0] exp_row,
    input [3:0] exp_col,
    input [3:0] exp_len,
    input [2:0] exp_layout,
    input [7:0] exp_tag);
  begin
    check_response(exp_item, exp_valid, exp_status, exp_row, exp_col, exp_len, exp_layout, exp_tag);
    @(negedge CLK); RSP_READY = 1;
    @(posedge CLK); #1;
    @(negedge CLK); RSP_READY = 0;
  end
  endtask

  initial begin
    TABLE[0][0] = 16'ha000;
    TABLE[0][1] = 16'ha001;
    TABLE[0][2] = 16'ha002;
    TABLE[0][3] = 16'ha003;
    TABLE[0][4] = 16'ha004;
    TABLE[0][5] = 16'ha005;
    TABLE[0][6] = 16'ha006;
    TABLE[0][7] = 16'ha007;
    TABLE[1][0] = 16'ha100;
    TABLE[1][1] = 16'ha101;
    TABLE[1][2] = 16'ha102;
    TABLE[1][3] = 16'ha103;
    TABLE[1][4] = 16'ha104;
    TABLE[1][5] = 16'ha105;
    TABLE[1][6] = 16'ha106;
    TABLE[1][7] = 16'ha107;
    TABLE[2][0] = 16'ha200;
    TABLE[2][1] = 16'ha201;
    TABLE[2][2] = 16'ha202;
    TABLE[2][3] = 16'ha203;
    TABLE[2][4] = 16'ha204;
    TABLE[2][5] = 16'ha205;
    TABLE[2][6] = 16'ha206;
    TABLE[2][7] = 16'ha207;
    TABLE[3][0] = 16'ha300;
    TABLE[3][1] = 16'ha301;
    TABLE[3][2] = 16'ha302;
    TABLE[3][3] = 16'ha303;
    TABLE[3][4] = 16'ha304;
    TABLE[3][5] = 16'ha305;
    TABLE[3][6] = 16'ha306;
    TABLE[3][7] = 16'ha307;
    ROW_LEN[0] = 8;
    ROW_LEN[1] = 8;
    ROW_LEN[2] = 8;
    ROW_LEN[3] = 8;
    repeat (3) @(posedge CLK);
    RST_N = 1;
    repeat (2) @(posedge CLK);
    RSP_READY = 1;
    ROW_LEN[2] = 4;
    ROW_LEN[3] = 8;
    drive_request(2, 3, 1, 1);
    check_response(16'ha203, 1'b1, 0, 2, 3, 4, 1, 1);
    @(posedge CLK); #1;
    drive_request(2, 4, 1, 2);
    check_response(16'h0000, 1'b0, 2, 2, 4, 4, 1, 2);
    @(posedge CLK); #1;
    drive_request(3, 0, 2, 5);
    check_response(16'ha300, 1'b1, 0, 3, 0, 8, 2, 5);
    @(posedge CLK); #1;
    ROW_LEN[2] = 8;
    drive_request(2, 7, 2, 20);
    check_response(16'ha207, 1'b1, 0, 2, 7, 8, 2, 20);
    @(posedge CLK); #1;
    ROW_LEN[2] = 4;
    drive_request(2, 4, 2, 21);
    check_response(16'h0000, 1'b0, 2, 2, 4, 4, 2, 21);
    @(posedge CLK); #1;
    ROW_LEN[3] = 0;
    drive_request(3, 0, 2, 22);
    check_response(16'h0000, 1'b0, 3, 3, 0, 0, 2, 22);
    @(posedge CLK); #1;
    ROW_LEN[3] = 1;
    drive_request(3, 0, 2, 23);
    check_response(16'ha300, 1'b1, 0, 3, 0, 1, 2, 23);
    @(posedge CLK); #1;
    RSP_READY = 0;
    ROW_LEN[2] = 4;
    ROW_LEN[3] = 0;
    drive_request(2, 4, 3, 10);
    drive_request(2, 3, 3, 11);
    drive_request(3, 0, 4, 12);
    drive_request(2, 2, 4, 13);
    @(posedge CLK); #1;
    ROW = 0; COL = 0; LAYOUT_ID = 0; TAG = 0;
    TABLE[0][0] = 16'h5a5a;
    TABLE[0][1] = 16'h5a5a;
    TABLE[0][2] = 16'h5a5a;
    TABLE[0][3] = 16'h5a5a;
    TABLE[0][4] = 16'h5a5a;
    TABLE[0][5] = 16'h5a5a;
    TABLE[0][6] = 16'h5a5a;
    TABLE[0][7] = 16'h5a5a;
    TABLE[1][0] = 16'h5a5a;
    TABLE[1][1] = 16'h5a5a;
    TABLE[1][2] = 16'h5a5a;
    TABLE[1][3] = 16'h5a5a;
    TABLE[1][4] = 16'h5a5a;
    TABLE[1][5] = 16'h5a5a;
    TABLE[1][6] = 16'h5a5a;
    TABLE[1][7] = 16'h5a5a;
    TABLE[2][0] = 16'h5a5a;
    TABLE[2][1] = 16'h5a5a;
    TABLE[2][2] = 16'h5a5a;
    TABLE[2][3] = 16'h5a5a;
    TABLE[2][4] = 16'h5a5a;
    TABLE[2][5] = 16'h5a5a;
    TABLE[2][6] = 16'h5a5a;
    TABLE[2][7] = 16'h5a5a;
    TABLE[3][0] = 16'h5a5a;
    TABLE[3][1] = 16'h5a5a;
    TABLE[3][2] = 16'h5a5a;
    TABLE[3][3] = 16'h5a5a;
    TABLE[3][4] = 16'h5a5a;
    TABLE[3][5] = 16'h5a5a;
    TABLE[3][6] = 16'h5a5a;
    TABLE[3][7] = 16'h5a5a;
    ROW_LEN[0] = 9;
    ROW_LEN[1] = 9;
    ROW_LEN[2] = 9;
    ROW_LEN[3] = 9;
    consume_checked(16'h0000, 1'b0, 2, 2, 4, 4, 3, 10);
    consume_checked(16'ha203, 1'b1, 0, 2, 3, 4, 3, 11);
    consume_checked(16'h0000, 1'b0, 3, 3, 0, 0, 4, 12);
    consume_checked(16'ha202, 1'b1, 0, 2, 2, 4, 4, 13);
    TABLE[0][0] = 16'ha000;
    TABLE[0][1] = 16'ha001;
    TABLE[0][2] = 16'ha002;
    TABLE[0][3] = 16'ha003;
    TABLE[0][4] = 16'ha004;
    TABLE[0][5] = 16'ha005;
    TABLE[0][6] = 16'ha006;
    TABLE[0][7] = 16'ha007;
    TABLE[1][0] = 16'ha100;
    TABLE[1][1] = 16'ha101;
    TABLE[1][2] = 16'ha102;
    TABLE[1][3] = 16'ha103;
    TABLE[1][4] = 16'ha104;
    TABLE[1][5] = 16'ha105;
    TABLE[1][6] = 16'ha106;
    TABLE[1][7] = 16'ha107;
    TABLE[2][0] = 16'ha200;
    TABLE[2][1] = 16'ha201;
    TABLE[2][2] = 16'ha202;
    TABLE[2][3] = 16'ha203;
    TABLE[2][4] = 16'ha204;
    TABLE[2][5] = 16'ha205;
    TABLE[2][6] = 16'ha206;
    TABLE[2][7] = 16'ha207;
    TABLE[3][0] = 16'ha300;
    TABLE[3][1] = 16'ha301;
    TABLE[3][2] = 16'ha302;
    TABLE[3][3] = 16'ha303;
    TABLE[3][4] = 16'ha304;
    TABLE[3][5] = 16'ha305;
    TABLE[3][6] = 16'ha306;
    TABLE[3][7] = 16'ha307;
    ROW_LEN[0] = 8;
    ROW_LEN[1] = 8;
    ROW_LEN[2] = 8;
    ROW_LEN[3] = 8;
    RSP_READY = 1;
    repeat (2) @(posedge CLK);
    // Full-speed burst: all responses must be observed in order.
    burst_mode = 1;
    @(negedge CLK);
    ROW = 0; COL = 0; LAYOUT_ID = 0; TAG = 100; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 1; COL = 1; LAYOUT_ID = 1; TAG = 101; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 2; COL = 2; LAYOUT_ID = 2; TAG = 102; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 3; COL = 3; LAYOUT_ID = 0; TAG = 103; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 0; COL = 4; LAYOUT_ID = 1; TAG = 104; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 1; COL = 5; LAYOUT_ID = 2; TAG = 105; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 2; COL = 6; LAYOUT_ID = 0; TAG = 106; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 3; COL = 7; LAYOUT_ID = 1; TAG = 107; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 0; COL = 0; LAYOUT_ID = 2; TAG = 108; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 1; COL = 1; LAYOUT_ID = 0; TAG = 109; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 2; COL = 2; LAYOUT_ID = 1; TAG = 110; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 3; COL = 3; LAYOUT_ID = 2; TAG = 111; REQ_VALID = 1;
    @(negedge CLK); REQ_VALID = 0;
    wait (burst_count == 12);
    burst_mode = 0;
    @(posedge CLK); #1;
    repeat (2) @(posedge CLK);
    if (failures == 0 && checked == 11 && burst_count == 12) $display("VERIFICATION_PASSED port controlled checked=%0d burst=%0d", checked, burst_count);
    else begin $display("PORT_FAILURES failures=%0d checked=%0d burst=%0d", failures, checked, burst_count); $fatal(1); end
    $finish;
  end
endmodule
