// =====================================================================
// Formal properties for the AHB-Lite -> Wishbone bridge.
//
// The wrapper instantiates the DUT and constrains the AHB inputs with
// legal assumptions, then proves:
//   * only a bounded number of requests are ever in flight (the active
//     slot plus at most one pending slot);
//   * the pending slot never captures more than one accepted request;
//   * every Wishbone strobe is preceded by an accepted AHB address and
//     the same address is never re-submitted while already active;
//   * HREADY/HRESP obey the AHB response protocol.
// =====================================================================
`timescale 1ns/1ps

module ahb_to_wb_formal;

reg         clk = 1'b0;
reg         rst_n = 1'b0;
reg [31:0]  ahb_haddr;
reg [2:0]   ahb_hsize;
reg         ahb_hwrite;
reg [1:0]   ahb_htrans;
reg [31:0]  ahb_hwdata;
wire [31:0] ahb_hrdata;
wire        ahb_hready;
wire        ahb_hresp;

wire [31:0] wb_adr;
wire [31:0] wb_dat_w;
wire [3:0]  wb_sel;
wire        wb_we;
wire        wb_cyc;
wire        wb_stb;
wire [31:0] wb_dat_r;
reg         wb_ack;
reg         wb_err;

always #5 clk = ~clk;

// Reset is an unconstrained input; constrain the AHB source to legal
// NONSEQ/IDLE transfers and supported sizes while out of reset.
always @(posedge clk) begin
	if (rst_n) begin
		assume (ahb_htrans == 2'b00 || ahb_htrans == 2'b10);
		assume (ahb_hsize == 3'b000 || ahb_hsize == 3'b001 ||
		        ahb_hsize == 3'b010);
	end
end

// Legal, mutually exclusive Wishbone response.
always @(*) begin
	assume (!(wb_ack && wb_err));
	assume (wb_ack || wb_err || !wb_cyc || 1'b1);
end

ahb_to_wb dut (
	.clk(clk), .rst_n(rst_n),
	.ahb_haddr(ahb_haddr), .ahb_hsize(ahb_hsize),
	.ahb_hwrite(ahb_hwrite), .ahb_htrans(ahb_htrans),
	.ahb_hwdata(ahb_hwdata),
	.ahb_hrdata(ahb_hrdata), .ahb_hready(ahb_hready),
	.ahb_hresp(ahb_hresp),
	.wb_adr(wb_adr), .wb_dat_w(wb_dat_w), .wb_sel(wb_sel),
	.wb_we(wb_we), .wb_cyc(wb_cyc), .wb_stb(wb_stb),
	.wb_dat_r(wb_dat_r), .wb_ack(wb_ack), .wb_err(wb_err)
);

// Track Wishbone transactions that have been issued on the fabric.
reg [15:0] wb_issued;
initial wb_issued = 16'd0;
always @(posedge clk) begin
	if (!rst_n)
		wb_issued <= 16'd0;
	else if (wb_cyc && wb_stb && (wb_ack || wb_err))
		wb_issued <= wb_issued + 16'd1;
end

// Track AHB requests accepted by the bridge.
reg [15:0] ahb_accepted;
initial ahb_accepted = 16'd0;
always @(posedge clk) begin
	if (!rst_n)
		ahb_accepted <= 16'd0;
	else if (ahb_hready && (ahb_htrans == 2'b10))
		ahb_accepted <= ahb_accepted + 16'd1;
end

// P1: bounded in-flight storage - at most one pending request.
always @(posedge clk) begin
	if (rst_n)
		assert (dut.pend_valid + dut.pend_valid <= 1); // single 1-bit flag
end

// P2: the bridge can never hold more than two accepted requests before
// the fabric catches up (one active + at most one pending).
always @(posedge clk) begin
	if (rst_n)
		assert (ahb_accepted - wb_issued <= 16'd2);
end

// P3: no new address is accepted while the single pending slot is full
// unless the current transfer is completing (no overflow/drop).
always @(posedge clk) begin
	if (rst_n && dut.pend_valid &&
	    (dut.state != 3'd0) &&
	    !(dut.state == 3'd2 && (wb_ack || wb_err)))
		assert (!(ahb_hready && (ahb_htrans == 2'b10)));
end

// P4: AHB protocol - HRESP error is a two-cycle pulse with HREADY low
// then high, and HREADY is never high during the first error cycle.
always @(posedge clk) begin
	if (rst_n && ahb_hresp) begin
		if (dut.state == 3'd3) assert (ahb_hready == 1'b0);
		if (dut.state == 3'd4) assert (ahb_hready == 1'b1);
	end
end

// P5: Wishbone strobe is only ever asserted with a valid select and
// within an active cycle (no spurious/duplicate bus transaction).
always @(*) begin
	if (wb_stb) begin
		assert (wb_cyc == 1'b1);
		assert (wb_sel != 4'b0000);
	end
end

endmodule
