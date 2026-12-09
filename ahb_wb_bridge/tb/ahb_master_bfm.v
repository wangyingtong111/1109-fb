// =====================================================================
// ahb_master_bfm.v   (Verilog-2005, edge-task master + response FIFO)
//
// Driver: ahb_xact performs one transfer with the separately verified
// edge sequence (drive address, drive data, wait for completion,
// deassert).  A decoy glitches the address side during a wait.
//
// Monitor: an independent clocked process records the response present
// on every HREADY-high edge into a FIFO.  The task blocks until the FIFO
// entry for its request exists, so read data and the two-cycle error
// response are sampled race free and never overshoot.
//
// A golden byte-enabled memory and completion log allow cross-checking
// against the Wishbone slave scoreboard.
// =====================================================================
`timescale 1ns/1ps

module ahb_master_bfm #(
	parameter ADR_WIDTH=32, DAT_WIDTH=32
) (
	input  wire                 clk,
	input  wire                 rst_n,
	output reg  [ADR_WIDTH-1:0] haddr,
	output reg  [2:0]           hsize,
	output reg                  hwrite,
	output reg  [1:0]           htrans,
	output reg  [DAT_WIDTH-1:0] hwdata,
	input  wire [DAT_WIDTH-1:0] hrdata,
	input  wire                 hready,
	input  wire                 hresp,
	output reg                  fail,
	output reg  [15:0]          done_count
);

localparam TRANS_IDLE=2'b00, TRANS_NONSEQ=2'b10, QD=64;

// Request descriptors.
reg [31:0] r_addr [0:QD-1];
reg [31:0] r_wdata[0:QD-1];
reg [3:0]  r_sel  [0:QD-1];
reg        r_write[0:QD-1];
reg        r_err  [0:QD-1];
reg        r_decoy[0:QD-1];
integer    r_tail, r_head;

// Response FIFO (monitor writes, task reads).
reg [31:0] f_rd[0:QD-1];
reg        f_er[0:QD-1];
integer    f_tail;
reg        m_wait;

// Monitor FSM state (declared below with its always block).

reg [31:0] exp_mem[0:15];
reg [31:0] done_addr[0:QD-1];
reg [31:0] done_data[0:QD-1];
reg [3:0]  done_sel [0:QD-1];
reg        done_we  [0:QD-1];
reg        done_er  [0:QD-1];
integer cyc;

function [3:0] calc_sel;
	input [2:0] size; input [31:0] addr;
	begin
		case (size[1:0])
			2'b00: case (addr[1:0])
				2'b00: calc_sel=4'b0001; 2'b01: calc_sel=4'b0010;
				2'b10: calc_sel=4'b0100; default: calc_sel=4'b1000;
			endcase
			2'b01: calc_sel = addr[1] ? 4'b1100 : 4'b0011;
			default: calc_sel = 4'b1111;
		endcase
	end
endfunction

task bfm_init;
	integer i;
	begin
		haddr<=0; hsize<=0; hwrite<=0; htrans<=TRANS_IDLE; hwdata<=0;
		fail<=0; done_count<=0;
		r_tail=0; r_head=0; f_tail=0; m_wait=1'b0;
		for (i=0;i<16;i=i+1)
			exp_mem[i]={8'hA0,i[7:0],8'h0D,i[3:0]};
		for (i=0;i<QD;i=i+1) begin
			f_rd[i]=0; f_er[i]=0;
			done_addr[i]=0; done_data[i]=0; done_sel[i]=0;
			done_we[i]=0; done_er[i]=0;
		end
		cyc=0;
	end
endtask

// Independent monitor FSM.
//   M_IDLE: a high-HREADY NONSEQ edge accepts a request -> M_WAIT.
//   M_WAIT: the next high-HREADY edge is the data-phase completion and is
//           recorded once, then return to M_IDLE.
// Because the bridge always deasserts HREADY for at least one SETUP cycle,
// the accept edge and completion edge are never the same edge.
always @(posedge clk) begin
	if (!rst_n) begin
		m_wait <= 1'b0;
	end else if (hready) begin
		if (!m_wait) begin
			if (htrans == TRANS_NONSEQ)
				m_wait <= 1'b1;
		end else begin
			// Completion edge for the accepted request.
			f_rd[f_tail[5:0]] <= hrdata;
			f_er[f_tail[5:0]] <= hresp;
			f_tail <= f_tail + 1;
			m_wait <= 1'b0;
		end
	end
end

task ahb_xact;
	input [31:0] addr;
	input [2:0]  size;
	input        write;
	input [31:0] wdata;
	input        expect_err;
	input        decoy;
	reg [3:0]   sel;
	reg [31:0]  expected, got_rd;
	reg         got_er, mismatch, decoy_fired;
	integer     slot;
	begin
		sel = calc_sel(size, addr);
		decoy_fired = 1'b0;
		slot = r_tail;
		r_addr [slot[5:0]]=addr;
		r_wdata[slot[5:0]]=wdata;
		r_sel  [slot[5:0]]=sel;
		r_write[slot[5:0]]=write;
		r_err  [slot[5:0]]=expect_err;
		r_decoy[slot[5:0]]=decoy;
		r_tail = r_tail + 1;

		// E1: address phase.
		@(posedge clk);
		haddr<=addr; hsize<=size; hwrite<=write; htrans<=TRANS_NONSEQ;

		// E2: data phase begins; write data now, arm the monitor gate.
		@(posedge clk);
		if (write) hwdata<=wdata;

		// Hold through wait states until completion.
		while (hready !== 1'b1) begin
			if (write) hwdata<=wdata;
			if (decoy && !decoy_fired) begin
				haddr<=32'hDEAD_BEEF; hwrite<=~write; hsize<=3'b111;
				decoy_fired=1'b1;
			end else if (decoy_fired) begin
				haddr<=addr; hsize<=size; hwrite<=write;
			end
			@(posedge clk);
		end

		// Completion observed.  Deassert HTRANS immediately (so later edges
		// look IDLE to the monitor) but keep HWDATA driven until the
		// completion is safely recorded.
		htrans<=TRANS_IDLE; hwrite<=1'b0;

		// Wait for the monitor to record this request's completion.
		while (f_tail <= slot) @(posedge clk);
		got_rd = f_rd[slot[5:0]];
		got_er = f_er[slot[5:0]];

		// Let the bus return to ready.
		@(posedge clk);
		hwdata<=32'd0;
		while (hready !== 1'b1) @(posedge clk);

		if (got_er !== expect_err) begin
			$display("FAIL @%0t: addr=%h resp=%b expect_err=%b",
			         $time, addr, got_er, expect_err);
			fail<=1'b1;
		end
		if (!got_er) begin
			expected = exp_mem[addr[5:2]];
			if (write) begin
				expected = {
					sel[3]?wdata[31:24]:expected[31:24],
					sel[2]?wdata[23:16]:expected[23:16],
					sel[1]?wdata[15:8] :expected[15:8],
					sel[0]?wdata[7:0]  :expected[7:0]};
				exp_mem[addr[5:2]] = expected;
			end else begin
				mismatch=1'b0;
				if (sel[0] && got_rd[7:0]  !==expected[7:0])  mismatch=1;
				if (sel[1] && got_rd[15:8] !==expected[15:8]) mismatch=1;
				if (sel[2] && got_rd[23:16]!==expected[23:16])mismatch=1;
				if (sel[3] && got_rd[31:24]!==expected[31:24])mismatch=1;
				if (mismatch) begin
					$display("FAIL @%0t: read addr=%h data=%h expected=%h",
					         $time, addr, got_rd, expected);
					fail<=1'b1;
				end
			end
		end

		done_addr[done_count]<=addr;
		done_data[done_count]<=wdata;
		done_sel [done_count]<=sel;
		done_we  [done_count]<=write;
		done_er  [done_count]<=got_er;
		done_count<=done_count+16'd1;
		r_head = r_head + 1;
	end
endtask

always @(posedge clk) cyc=cyc+1;

endmodule


