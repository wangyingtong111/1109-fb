// =====================================================================
// ahb_to_wb.v
//
// AHB-Lite (AMBA 3, single master) to classic Wishbone (B4, single
// word) bridge for a small SoC.
//
// Timing problem handled here
// ---------------------------
// An AHB master is pipelined: it presents the *next* transfer's address
// phase one cycle ahead, while the current transfer's data phase (and the
// underlying Wishbone handshake) may still be in progress.  While HREADY
// is low the master keeps changing/driving the address side, but those
// signals must only be sampled on a valid, accepted address phase.
//
// The bridge therefore keeps a bounded amount of in-flight state:
//   * active slot  - the transfer currently translated to Wishbone.
//   * pending slot - at most one transfer whose address phase was
//                    accepted while the active one is still running.
//   * response reg - the captured Wishbone result (data / error) held
//                    stable across the two AHB phases in which HREADY
//                    is low then high.
//
// Only the single accepted address is latched; further toggling of the
// AHB signals while the bus is busy can never re-submit a transfer.
// =====================================================================

`timescale 1ns/1ps

module ahb_to_wb #(
	parameter ADR_WIDTH = 32,
	parameter DAT_WIDTH = 32
) (
	input  wire                    clk,
	input  wire                    rst_n,

	// AHB-Lite slave interface
	input  wire [ADR_WIDTH-1:0]    ahb_haddr,
	input  wire [2:0]              ahb_hsize,
	input  wire                    ahb_hwrite,
	input  wire [1:0]              ahb_htrans,
	input  wire [DAT_WIDTH-1:0]    ahb_hwdata,
	output reg  [DAT_WIDTH-1:0]    ahb_hrdata,
	output reg                     ahb_hready,
	output reg                     ahb_hresp,

	// Classic Wishbone master interface
	output reg  [ADR_WIDTH-1:0]    wb_adr,
	output reg  [DAT_WIDTH-1:0]    wb_dat_w,
	output reg  [DAT_WIDTH/8-1:0]  wb_sel,
	output reg                     wb_we,
	output reg                     wb_cyc,
	output reg                     wb_stb,
	input  wire [DAT_WIDTH-1:0]    wb_dat_r,
	input  wire                    wb_ack,
	input  wire                    wb_err
);

localparam ST_IDLE   = 3'd0;
localparam ST_SETUP  = 3'd1;
localparam ST_ACTIVE = 3'd2;
localparam ST_ERROR  = 3'd3; // first  error cycle: HREADY=0, HRESP=1
localparam ST_ERROR2 = 3'd4; // second error cycle: HREADY=1, HRESP=1

// HTRANS encoding (AMBA AHB-Lite)
localparam TRANS_IDLE   = 2'b00;
localparam TRANS_BUSY   = 2'b01;
localparam TRANS_NONSEQ = 2'b10;
localparam TRANS_SEQ    = 2'b11;

reg [2:0] state;

// Active slot: the request currently being translated to Wishbone.
reg [ADR_WIDTH-1:0]   act_addr;
reg [DAT_WIDTH-1:0]   act_wdata;
reg [DAT_WIDTH/8-1:0] act_sel;
reg                   act_write;

// Pending slot: the single next request accepted on the AHB address
// channel while the active slot has not completed.
reg [ADR_WIDTH-1:0]   pend_addr;
reg [DAT_WIDTH-1:0]   pend_wdata;
reg [DAT_WIDTH/8-1:0] pend_sel;
reg                   pend_write;
reg                   pend_valid;
reg                   pend_cap_d;
reg                   pend_cap_d2;
reg                   from_pending; // promoted pending write carries data

// Captured Wishbone read data, held for the AHB completion cycle.
reg [DAT_WIDTH-1:0]   rsp_rdata;

// A transfer is only requested on NONSEQ/SEQ; IDLE/BUSY are not requests.
wire ahb_req = (ahb_htrans == TRANS_NONSEQ) || (ahb_htrans == TRANS_SEQ);

// Decode HSIZE + the two low address bits into a one-hot byte select.
// Only the legal AHB sizes for a 32-bit data bus are decoded:
//   HSIZE 000 = byte, 001 = halfword, 010 = word.
reg [DAT_WIDTH/8-1:0] next_sel;
always @(*) begin
	case (ahb_hsize[1:0])
		2'b00: begin // byte
			case (ahb_haddr[1:0])
				2'b00:   next_sel = 4'b0001;
				2'b01:   next_sel = 4'b0010;
				2'b10:   next_sel = 4'b0100;
				default: next_sel = 4'b1000;
			endcase
		end
		2'b01: begin // halfword
			next_sel = ahb_haddr[1] ? 4'b1100 : 4'b0011;
		end
		default: begin // word (and any reserved size default to full word)
			next_sel = 4'b1111;
		end
	endcase
end

// An address phase is accepted when the master presents a real request and
// the AHB bus is ready for it.
wire accept_now   = ahb_req && ahb_hready;
// A transfer is already in flight whenever the FSM is not in IDLE (or is
// accepting the very first request from IDLE, handled separately below).
wire busy_p       = (state != ST_IDLE);
// A pending slot is captured on an accepted address phase while another
// transfer is in flight and no pending request is held yet.  Anything on
// the address bus outside such an accepted cycle is ignored.
wire capture_pend = accept_now && busy_p && !pend_valid;

wire wb_done = wb_ack || wb_err;

// ---------------------------------------------------------------------
// Sequential state and slot storage
// ---------------------------------------------------------------------
always @(posedge clk or negedge rst_n) begin
	if (!rst_n) begin
		state      <= ST_IDLE;
		act_addr   <= {ADR_WIDTH{1'b0}};
		act_wdata  <= {DAT_WIDTH{1'b0}};
		act_sel    <= {(DAT_WIDTH/8){1'b0}};
		act_write  <= 1'b0;
		pend_addr  <= {ADR_WIDTH{1'b0}};
		pend_wdata <= {DAT_WIDTH{1'b0}};
		pend_sel   <= {(DAT_WIDTH/8){1'b0}};
		pend_write <= 1'b0;
		pend_valid <= 1'b0;
		pend_cap_d <= 1'b0;
		pend_cap_d2 <= 1'b0;
		from_pending <= 1'b0;
		rsp_rdata  <= {DAT_WIDTH{1'b0}};
	end else begin
		case (state)
		// ---------------------------------------------------------
		ST_IDLE: begin
			if (accept_now) begin
				// Latch the one accepted address phase.
				act_addr  <= ahb_haddr;
				act_sel   <= next_sel;
				act_write <= ahb_hwrite;
				state     <= ST_SETUP;
			end
		end

		// ---------------------------------------------------------
		// SETUP: address phase finished; this is the first (wait) cycle
		// of the data phase.  For a write the master drives HWDATA now,
		// so it is captured here.  HREADY stays low.
		ST_SETUP: begin
			// Fresh request: sample HWDATA from this data phase.
			// Promoted pending request: act_wdata already holds the
			// payload captured when the master drove the pending data.
			if (act_write && !from_pending)
				act_wdata <= ahb_hwdata;
			from_pending <= 1'b0;
			state <= ST_ACTIVE;
		end

		// ---------------------------------------------------------
		// ACTIVE: Wishbone transaction running until ack/err.
		ST_ACTIVE: begin
			if (wb_done) begin
				rsp_rdata <= wb_dat_r;
				if (wb_err) begin
					state <= ST_ERROR;
				end else if (pend_valid) begin
					// Promote the single queued transfer; its write
					// data was captured when the master drove it.
					act_addr   <= pend_addr;
					act_wdata  <= pend_wdata;
					act_sel    <= pend_sel;
					act_write  <= pend_write;
					pend_valid <= 1'b0;
					from_pending <= 1'b1;
					state      <= ST_SETUP;
				end else begin
					state <= ST_IDLE;
				end
			end
		end

		// ---------------------------------------------------------
		// ERROR / ERROR2: the mandatory two-cycle AHB error response.
		// No new address phase is accepted across these two cycles.
		ST_ERROR: begin
			state <= ST_ERROR2;
		end
		ST_ERROR2: begin
			state <= ST_IDLE;
		end

		default: state <= ST_IDLE;
		endcase

		// Pending slot capture.  The address/control of the single
		// accepted next transfer are latched immediately.  Its write
		// payload is captured on the following edge: on the capture edge
		// HWDATA still belongs to the active transfer, whereas one edge
		// later the master presents the pending transfer's own data
		// phase (held stable while HREADY is low).  Any other toggling on
		// the address bus while busy is ignored.
		if (capture_pend) begin
			pend_addr  <= ahb_haddr;
			pend_sel   <= next_sel;
			pend_write <= ahb_hwrite;
			pend_valid <= 1'b1;
		end

		// Pending write payload.  The address-capture edge still carries
		// the active transfer's HWDATA; the pending transfer's own data
		// phase follows.  A two-stage timer (pend_cap_d -> pend_cap_d2)
		// latches HWDATA across the following edges, so the pending write
		// data is captured regardless of the exact pipeline depth, and the
		// final value (held stable while HREADY is low) is what survives.
		if (capture_pend && ahb_hwrite) begin
			pend_cap_d  <= 1'b1;
			pend_cap_d2 <= 1'b0;
		end else begin
			pend_cap_d  <= 1'b0;
			pend_cap_d2 <= pend_cap_d;
		end

		// Capture on both post-capture edges; the later, stable value wins.
		if (pend_cap_d || pend_cap_d2)
			pend_wdata <= ahb_hwdata;
	end
end

// ---------------------------------------------------------------------
// Wishbone master outputs (fully assigned -> no latches)
// ---------------------------------------------------------------------
always @(*) begin
	wb_cyc   = 1'b0;
	wb_stb   = 1'b0;
	wb_we    = 1'b0;
	wb_adr   = {ADR_WIDTH{1'b0}};
	wb_dat_w = {DAT_WIDTH{1'b0}};
	wb_sel   = {(DAT_WIDTH/8){1'b0}};
	if (state == ST_ACTIVE) begin
		wb_cyc   = 1'b1;
		wb_stb   = 1'b1;
		wb_we    = act_write;
		wb_adr   = act_addr;
		wb_dat_w = act_wdata;
		wb_sel   = act_sel;
	end
end

// ---------------------------------------------------------------------
// AHB outputs.  HREADY is combinational on the Wishbone handshake so a
// classic slave that answers immediately adds no extra wait state beyond
// the single SETUP cycle required by the AHB/WB protocol crossing.
// ---------------------------------------------------------------------
always @(*) begin
	case (state)
		ST_IDLE: begin
			ahb_hready = 1'b1;
			ahb_hresp  = 1'b0;
			ahb_hrdata = rsp_rdata;
		end
		ST_SETUP: begin
			ahb_hready = 1'b0;
			ahb_hresp  = 1'b0;
			ahb_hrdata = {DAT_WIDTH{1'b0}};
		end
		ST_ACTIVE: begin
			ahb_hready = wb_done;
			ahb_hresp  = wb_err;
			// Read data is valid on the completion (wb_done) edge.
			ahb_hrdata = wb_dat_r;
		end
		ST_ERROR: begin
			ahb_hready = 1'b0;
			ahb_hresp  = 1'b1;
			ahb_hrdata = rsp_rdata;
		end
		ST_ERROR2: begin
			ahb_hready = 1'b1;
			ahb_hresp  = 1'b1;
			ahb_hrdata = rsp_rdata;
		end
		default: begin
			ahb_hready = 1'b0;
			ahb_hresp  = 1'b0;
			ahb_hrdata = {DAT_WIDTH{1'b0}};
		end
	endcase
end

endmodule
