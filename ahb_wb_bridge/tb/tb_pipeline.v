// =====================================================================
// tb_pipeline.v
//
// Back-to-back / in-flight test built on the verified AHB master BFM.
// With multi-cycle slave waits, adjacent transfers overlap: the next
// address phase is presented while the previous one is still completing,
// exercising the bridge's single pending slot.  The BFM holds each
// address until accepted and never re-drives it, so the cross-check proves
// every request reaches the fabric exactly once (no duplicate/drop).
// =====================================================================
`timescale 1ns/1ps

module tb_pipeline;

reg clk, rst_n;
wire [31:0] haddr, hwdata, hrdata, wb_adr, wb_dat_w, wb_dat_r;
wire [2:0]  hsize;
wire        hwrite, hready, hresp;
wire [1:0]  htrans;
wire [3:0]  wb_sel;
wire        wb_we, wb_cyc, wb_stb, wb_ack, wb_err;
reg [7:0]   force_wait;
reg [31:0]  err_lo, err_hi;
wire [15:0] lc;
wire        fail;
wire [15:0] dc;
reg         ok;
integer     i;

initial begin
	clk = 0;
	forever #5 clk = ~clk;
end

ahb_to_wb dut (
	.clk(clk), .rst_n(rst_n),
	.ahb_haddr(haddr), .ahb_hsize(hsize), .ahb_hwrite(hwrite),
	.ahb_htrans(htrans), .ahb_hwdata(hwdata),
	.ahb_hrdata(hrdata), .ahb_hready(hready), .ahb_hresp(hresp),
	.wb_adr(wb_adr), .wb_dat_w(wb_dat_w), .wb_sel(wb_sel),
	.wb_we(wb_we), .wb_cyc(wb_cyc), .wb_stb(wb_stb),
	.wb_dat_r(wb_dat_r), .wb_ack(wb_ack), .wb_err(wb_err));

wb_small_slave slave (
	.clk(clk), .rst_n(rst_n),
	.wb_adr(wb_adr), .wb_dat_w(wb_dat_w), .wb_sel(wb_sel),
	.wb_we(wb_we), .wb_cyc(wb_cyc), .wb_stb(wb_stb),
	.wb_dat_r(wb_dat_r), .wb_ack(wb_ack), .wb_err(wb_err),
	.force_wait(force_wait), .err_addr_lo(err_lo), .err_addr_hi(err_hi),
	.log_count(lc));

ahb_master_bfm mst (
	.clk(clk), .rst_n(rst_n),
	.haddr(haddr), .hsize(hsize), .hwrite(hwrite), .htrans(htrans),
	.hwdata(hwdata), .hrdata(hrdata), .hready(hready), .hresp(hresp),
	.fail(fail), .done_count(dc));

initial begin
	ok = 1'b1;
	rst_n = 0; force_wait = 8'd4;
	err_lo = 32'hffff_ffff; err_hi = 32'h0;
	mst.bfm_init();
	repeat (4) @(posedge clk);
	rst_n = 1;
	repeat (2) @(posedge clk);

	// Four adjacent transfers under multi-cycle waits (overlapping phases).
	mst.ahb_xact(32'h10, 3'b010, 1'b1, 32'hAAAA_0001, 1'b0, 1'b0);
	mst.ahb_xact(32'h14, 3'b010, 1'b1, 32'hBBBB_0002, 1'b0, 1'b0);
	mst.ahb_xact(32'h10, 3'b010, 1'b0, 32'd0,        1'b0, 1'b0);
	mst.ahb_xact(32'h18, 3'b010, 1'b1, 32'hCCCC_0003, 1'b0, 1'b0);

	repeat (4) @(posedge clk);

	if (lc !== 15'd4) ok = 1'b0;
	if (slave.log_addr[0] !== 32'h10 || slave.log_data[0] !== 32'hAAAA_0001) ok=1'b0;
	if (slave.log_addr[1] !== 32'h14 || slave.log_data[1] !== 32'hBBBB_0002) ok=1'b0;
	if (slave.log_addr[2] !== 32'h10 || slave.log_we  [2] !== 1'b0)        ok=1'b0;
	if (slave.log_addr[3] !== 32'h18 || slave.log_data[3] !== 32'hCCCC_0003) ok=1'b0;
	if (slave.mem[4] !== 32'hAAAA_0001) ok=1'b0;
	if (slave.mem[5] !== 32'hBBBB_0002) ok=1'b0;
	if (slave.mem[6] !== 32'hCCCC_0003) ok=1'b0;
	if (fail) ok = 1'b0;

	if (ok) $display("PIPELINE: PASS");
	else    $display("PIPELINE: FAIL");
	$finish;
end

initial begin
	#50000 begin $display("PIPELINE: TIMEOUT"); $finish; end
end

endmodule
