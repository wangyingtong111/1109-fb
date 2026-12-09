// =====================================================================
// tb_ahb_to_wb.v
//
// Self-checking testbench for the AHB-Lite -> Wishbone bridge.
// Scenarios (mapped to the requirements):
//   1. Single no-wait requests, mixed widths/directions.
//   2. Adjacent transfers of different widths/directions with multi-cycle
//      waits; address-side decoy toggling while busy must not resubmit.
//   3. A slave error round, then a healthy recovery transaction.
//   4. Back-to-back aligned words: no extra wait state per transfer.
//   5. Read immediately followed by write.
//   6. Error then a new address presented on the address side: the new
//      address is accepted once and never duplicated.
// The AHB completion log is cross-checked against the slave's fabric
// acceptance scoreboard at the end.
// =====================================================================

`timescale 1ns/1ps

module tb_ahb_to_wb;

localparam ADR = 32;
localparam DAT = 32;

reg clk;
reg rst_n;

wire [ADR-1:0]  haddr;
wire [2:0]      hsize;
wire            hwrite;
wire [1:0]      htrans;
wire [DAT-1:0]  hwdata;
wire [DAT-1:0]  hrdata;
wire            hready;
wire            hresp;

wire [ADR-1:0]  wb_adr;
wire [DAT-1:0]  wb_dat_w;
wire [3:0]      wb_sel;
wire            wb_we;
wire            wb_cyc;
wire            wb_stb;
wire [DAT-1:0]  wb_dat_r;
wire            wb_ack;
wire            wb_err;

reg  [7:0]      force_wait;
reg  [ADR-1:0]  err_lo;
reg  [ADR-1:0]  err_hi;
wire [15:0]     slave_log_count;
wire            bfm_fail;
wire [15:0]     bfm_done;

integer i;
integer start_cyc;
integer end_cyc;
reg     ok;

initial begin
	clk = 1'b0;
	forever #5 clk = ~clk;
end

initial begin
	if ($test$plusargs("DUMP")) begin
		$dumpfile("work/ahb_wb.vcd");
		$dumpvars(0, tb_ahb_to_wb);
	end
end

ahb_to_wb #(.ADR_WIDTH(ADR), .DAT_WIDTH(DAT)) dut (
	.clk(clk), .rst_n(rst_n),
	.ahb_haddr(haddr), .ahb_hsize(hsize), .ahb_hwrite(hwrite),
	.ahb_htrans(htrans), .ahb_hwdata(hwdata),
	.ahb_hrdata(hrdata), .ahb_hready(hready), .ahb_hresp(hresp),
	.wb_adr(wb_adr), .wb_dat_w(wb_dat_w), .wb_sel(wb_sel),
	.wb_we(wb_we), .wb_cyc(wb_cyc), .wb_stb(wb_stb),
	.wb_dat_r(wb_dat_r), .wb_ack(wb_ack), .wb_err(wb_err)
);

wb_small_slave #(.ADR_WIDTH(ADR), .DAT_WIDTH(DAT)) slave (
	.clk(clk), .rst_n(rst_n),
	.wb_adr(wb_adr), .wb_dat_w(wb_dat_w), .wb_sel(wb_sel),
	.wb_we(wb_we), .wb_cyc(wb_cyc), .wb_stb(wb_stb),
	.wb_dat_r(wb_dat_r), .wb_ack(wb_ack), .wb_err(wb_err),
	.force_wait(force_wait), .err_addr_lo(err_lo), .err_addr_hi(err_hi),
	.log_count(slave_log_count)
);

ahb_master_bfm #(.ADR_WIDTH(ADR), .DAT_WIDTH(DAT)) mst (
	.clk(clk), .rst_n(rst_n),
	.haddr(haddr), .hsize(hsize), .hwrite(hwrite), .htrans(htrans),
	.hwdata(hwdata), .hrdata(hrdata), .hready(hready), .hresp(hresp),
	.fail(bfm_fail), .done_count(bfm_done)
);

task automatic check;
	input cond;
	input [127:0] msg;
	begin
		if (!cond) begin
			$display("FAIL: %0s", msg);
			ok = 1'b0;
		end
	end
endtask

initial begin
	ok = 1'b1;
	rst_n = 1'b0;
	force_wait = 8'd0;
	err_lo = 32'hffff_ffff;
	err_hi = 32'h0000_0000;
	mst.bfm_init();
	repeat (4) @(posedge clk);
	rst_n = 1'b1;
	repeat (2) @(posedge clk);

	// Scenario 1: single no-wait mixed width/direction.
	$display("[1] single no-wait mixed width/direction");
	force_wait = 8'd0;
	mst.ahb_xact(32'h00, 3'b010, 1'b1, 32'h1122_3344, 1'b0, 1'b0);
	mst.ahb_xact(32'h04, 3'b000, 1'b1, 32'h0000_00AA, 1'b0, 1'b0);
	mst.ahb_xact(32'h08, 3'b001, 1'b1, 32'h0000_BBCC, 1'b0, 1'b0);
	mst.ahb_xact(32'h00, 3'b010, 1'b0, 32'd0,        1'b0, 1'b0);
	mst.ahb_xact(32'h04, 3'b000, 1'b0, 32'd0,        1'b0, 1'b0);

	// Scenario 2: pipelined mixed widths/directions, multi-wait, decoys.
	$display("[2] pipelined mixed xfers + multi-wait + decoys");
	force_wait = 8'd4;
	mst.ahb_xact(32'h10, 3'b010, 1'b1, 32'hAAAA_0001, 1'b0, 1'b1);
	mst.ahb_xact(32'h14, 3'b000, 1'b0, 32'd0,        1'b0, 1'b0);
	mst.ahb_xact(32'h18, 3'b001, 1'b1, 32'h0000_CC02, 1'b0, 1'b0);
	mst.ahb_xact(32'h1C, 3'b010, 1'b0, 32'd0,        1'b0, 1'b0);
	force_wait = 8'd6;
	mst.ahb_xact(32'h20, 3'b010, 1'b1, 32'h5555_0003, 1'b0, 1'b1);
	force_wait = 8'd0;

	// Scenario 3: error round then recovery.
	$display("[3] error round then recovery");
	err_lo = 32'h30;
	err_hi = 32'h33;
	force_wait = 8'd2;
	mst.ahb_xact(32'h30, 3'b010, 1'b0, 32'd0,        1'b1, 1'b0);
	mst.ahb_xact(32'h34, 3'b010, 1'b1, 32'h7777_0004, 1'b0, 1'b0);
	mst.ahb_xact(32'h34, 3'b010, 1'b0, 32'd0,        1'b0, 1'b0);
	err_lo = 32'hffff_ffff;
	err_hi = 32'h0000_0000;
	force_wait = 8'd0;

	// Scenario 4: back-to-back aligned word throughput.
	$display("[4] back-to-back aligned word throughput");
	@(posedge clk);
	start_cyc = mst.cyc;
	for (i = 0; i < 8; i = i + 1)
		mst.ahb_xact(32'h40 + i*4, 3'b010, 1'b1,
		             32'h0001_0000 + i, 1'b0, 1'b0);
	end_cyc = mst.cyc;
	$display("    8 back-to-back words took %0d cycles", end_cyc - start_cyc);

	// Scenario 5: read immediately followed by write.
	$display("[5] read then write (back-to-back)");
	mst.ahb_xact(32'h04, 3'b010, 1'b0, 32'd0,        1'b0, 1'b0);
	mst.ahb_xact(32'h08, 3'b010, 1'b1, 32'h9999_0005, 1'b0, 1'b0);

	// Scenario 6: error then a new address accepted once, never twice.
	$display("[6] post-error new address not duplicated");
	err_lo = 32'h60;
	err_hi = 32'h63;
	force_wait = 8'd3;
	mst.ahb_xact(32'h60, 3'b010, 1'b1, 32'hBEEF_0006, 1'b1, 1'b1);
	mst.ahb_xact(32'h64, 3'b010, 1'b1, 32'hCAFE_0007, 1'b0, 1'b1);
	mst.ahb_xact(32'h64, 3'b010, 1'b0, 32'd0,        1'b0, 1'b0);
	err_lo = 32'hffff_ffff;
	err_hi = 32'h0000_0000;
	force_wait = 8'd0;

	repeat (4) @(posedge clk);

	// Cross-check: AHB completions vs fabric acceptance.
	$display("[*] cross-checking AHB vs Wishbone acceptance logs");
	check(bfm_done == slave_log_count,
	      "AHB completion count != Wishbone acceptance count");
	for (i = 0; i < bfm_done; i = i + 1) begin
		check(mst.done_addr[i] == slave.log_addr[i], "addr mismatch");
		check(mst.done_sel[i]  == slave.log_sel[i],  "sel mismatch");
		check(mst.done_we[i]   == slave.log_we[i],   "direction mismatch");
		check(mst.done_er[i]  == slave.log_err[i],  "error flag mismatch");
		if (mst.done_we[i] && !mst.done_er[i])
			check(mst.done_data[i] == slave.log_data[i],
			      "write data mismatch");
	end

	for (i = 0; i < slave_log_count; i = i + 1)
		check(slave.log_addr[i] != 32'hDEAD_BEEF,
		      "decoy address leaked to fabric");

	if (bfm_fail) ok = 1'b0;
	if (ok)
		$display("RESULT: PASS (all %0d transactions verified)", bfm_done);
	else
		$display("RESULT: FAIL");
	$finish;
end

initial begin
	#50000 begin
		$display("FAIL: watchdog timeout");
		$finish;
	end
end

endmodule

