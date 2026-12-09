module bench;
  logic CLK = 0, RST_N = 0;
  logic REQ_VALID = 0, REQ_READY;
  logic [1:0] ROW = 0;
  logic [1:0] COL = 0;
  logic [2:0] ROW_LEN [0:1];
  logic [7:0] TABLE [0:1][0:2];
  logic [2:0] LAYOUT_ID = 0;
  logic [7:0] TAG = 0;
  wire RSP_VALID;
  logic RSP_READY = 1;
  wire [7:0] ITEM;
  wire VALID;
  wire [2:0] STATUS;
  wire [1:0] RSP_ROW;
  wire [1:0] RSP_COL;
  wire [2:0] RSP_LEN;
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
    input [1:0] req_row,
    input [1:0] req_col,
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
    input [7:0] exp_item,
    input exp_valid,
    input [2:0] exp_status,
    input [1:0] exp_row,
    input [1:0] exp_col,
    input [2:0] exp_len,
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
    input [7:0] exp_item,
    input exp_valid,
    input [2:0] exp_status,
    input [1:0] exp_row,
    input [1:0] exp_col,
    input [2:0] exp_len,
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
    TABLE[0][0] = 8'ha0;
    TABLE[0][1] = 8'ha1;
    TABLE[0][2] = 8'ha2;
    TABLE[1][0] = 8'hb0;
    TABLE[1][1] = 8'hb1;
    TABLE[1][2] = 8'hb2;
    ROW_LEN[0] = 3;
    ROW_LEN[1] = 3;
    repeat (3) @(posedge CLK);
    RST_N = 1;
    repeat (2) @(posedge CLK);
    RSP_READY = 1;
    drive_request(0, 1, 1, 1);
    check_response(8'ha1, 1'b1, 0, 0, 1, 3, 1, 1);
    @(posedge CLK); #1;
    drive_request(0, 3, 1, 2);
    check_response(8'h00, 1'b0, 2, 0, 3, 3, 1, 2);
    @(posedge CLK); #1;
    drive_request(1, 2, 1, 3);
    check_response(8'hb2, 1'b1, 0, 1, 2, 3, 1, 3);
    @(posedge CLK); #1;
    drive_request(1, 3, 1, 4);
    check_response(8'h00, 1'b0, 2, 1, 3, 3, 1, 4);
    @(posedge CLK); #1;
    drive_request(1, 1, 1, 5);
    check_response(8'hb1, 1'b1, 0, 1, 1, 3, 1, 5);
    @(posedge CLK); #1;
    ROW_LEN[0] = 2;
    drive_request(0, 2, 1, 20);
    check_response(8'h00, 1'b0, 2, 0, 2, 2, 1, 20);
    @(posedge CLK); #1;
    ROW_LEN[0] = 3;
    drive_request(0, 2, 1, 21);
    check_response(8'ha2, 1'b1, 0, 0, 2, 3, 1, 21);
    @(posedge CLK); #1;
    ROW_LEN[1] = 0;
    drive_request(1, 0, 1, 22);
    check_response(8'h00, 1'b0, 3, 1, 0, 0, 1, 22);
    @(posedge CLK); #1;
    ROW_LEN[1] = 1;
    drive_request(1, 0, 1, 23);
    check_response(8'hb0, 1'b1, 0, 1, 0, 1, 1, 23);
    @(posedge CLK); #1;
    RSP_READY = 0;
    ROW_LEN[0] = 2;
    ROW_LEN[1] = 0;
    drive_request(0, 2, 2, 10);
    drive_request(0, 1, 3, 11);
    drive_request(1, 0, 2, 12);
    drive_request(0, 0, 3, 13);
    @(posedge CLK); #1;
    ROW = 0; COL = 0; LAYOUT_ID = 0; TAG = 0;
    TABLE[0][0] = 8'h5a;
    TABLE[0][1] = 8'h5a;
    TABLE[0][2] = 8'h5a;
    TABLE[1][0] = 8'h5a;
    TABLE[1][1] = 8'h5a;
    TABLE[1][2] = 8'h5a;
    ROW_LEN[0] = 4;
    ROW_LEN[1] = 4;
    consume_checked(8'h00, 1'b0, 2, 0, 2, 2, 2, 10);
    consume_checked(8'ha1, 1'b1, 0, 0, 1, 2, 3, 11);
    consume_checked(8'h00, 1'b0, 3, 1, 0, 0, 2, 12);
    consume_checked(8'ha0, 1'b1, 0, 0, 0, 2, 3, 13);
    TABLE[0][0] = 8'ha0;
    TABLE[0][1] = 8'ha1;
    TABLE[0][2] = 8'ha2;
    TABLE[1][0] = 8'hb0;
    TABLE[1][1] = 8'hb1;
    TABLE[1][2] = 8'hb2;
    ROW_LEN[0] = 3;
    ROW_LEN[1] = 3;
    RSP_READY = 1;
    repeat (2) @(posedge CLK);
    // Full-speed burst: all responses must be observed in order.
    burst_mode = 1;
    @(negedge CLK);
    ROW = 0; COL = 0; LAYOUT_ID = 0; TAG = 100; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 1; COL = 1; LAYOUT_ID = 1; TAG = 101; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 0; COL = 2; LAYOUT_ID = 2; TAG = 102; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 1; COL = 0; LAYOUT_ID = 0; TAG = 103; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 0; COL = 1; LAYOUT_ID = 1; TAG = 104; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 1; COL = 2; LAYOUT_ID = 2; TAG = 105; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 0; COL = 0; LAYOUT_ID = 0; TAG = 106; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 1; COL = 1; LAYOUT_ID = 1; TAG = 107; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 0; COL = 2; LAYOUT_ID = 2; TAG = 108; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 1; COL = 0; LAYOUT_ID = 0; TAG = 109; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 0; COL = 1; LAYOUT_ID = 1; TAG = 110; REQ_VALID = 1;
    @(negedge CLK);
    ROW = 1; COL = 2; LAYOUT_ID = 2; TAG = 111; REQ_VALID = 1;
    @(negedge CLK); REQ_VALID = 0;
    wait (burst_count == 12);
    burst_mode = 0;
    @(posedge CLK); #1;
    repeat (2) @(posedge CLK);
    if (failures == 0 && checked == 13 && burst_count == 12) $display("VERIFICATION_PASSED port controlled checked=%0d burst=%0d", checked, burst_count);
    else begin $display("PORT_FAILURES failures=%0d checked=%0d burst=%0d", failures, checked, burst_count); $fatal(1); end
    $finish;
  end
endmodule
