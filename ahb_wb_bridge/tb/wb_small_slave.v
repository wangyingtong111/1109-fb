// =====================================================================
// wb_small_slave.v
//
// Classic-Wishbone (B4) slave with a clean two-phase handshake:
//   * a request is latched (blocking) on the first STB;
//   * optional wait cycles are inserted before the response;
//   * ACK/ERR and read data are asserted and HELD until the master
//     deasserts STB, then the slave returns to idle.  ACK and ERR are
//     never asserted together.
// It also keeps a scoreboard of every accepted transaction for the
// end-of-test cross-check and serves a byte-enabled register file.
// =====================================================================

`timescale 1ns/1ps

module wb_small_slave #(
	parameter ADR_WIDTH = 32,
	parameter DAT_WIDTH = 32,
	parameter MEM_WORDS = 16
) (
	input  wire                    clk,
	input  wire                    rst_n,

	input  wire [ADR_WIDTH-1:0]    wb_adr,
	input  wire [DAT_WIDTH-1:0]    wb_dat_w,
	input  wire [DAT_WIDTH/8-1:0]  wb_sel,
	input  wire                    wb_we,
	input  wire                    wb_cyc,
	input  wire                    wb_stb,
	output reg  [DAT_WIDTH-1:0]    wb_dat_r,
	output reg                     wb_ack,
	output reg                     wb_err,

	input  wire [7:0]              force_wait,
	input  wire [ADR_WIDTH-1:0]    err_addr_lo,
	input  wire [ADR_WIDTH-1:0]    err_addr_hi,
	output reg  [15:0]             log_count
);

localparam LOG_DEPTH = 64;

// Idle -> waiting out wait cycles -> response held until STB drops.
localparam SL_IDLE = 2'd0;
localparam SL_WAIT = 2'd1;
localparam SL_RESP = 2'd2;

reg [1:0] sl_state;
reg [7:0] wait_cnt;

reg [ADR_WIDTH-1:0]   lat_adr;
reg [DAT_WIDTH-1:0]   lat_dat_w;
reg [DAT_WIDTH/8-1:0] lat_sel;
reg                   lat_we;
reg                   lat_is_err;

reg [ADR_WIDTH-1:0]   log_addr [0:LOG_DEPTH-1];
reg [DAT_WIDTH-1:0]   log_data [0:LOG_DEPTH-1];
reg [DAT_WIDTH/8-1:0] log_sel  [0:LOG_DEPTH-1];
reg                   log_we   [0:LOG_DEPTH-1];
reg                   log_err  [0:LOG_DEPTH-1];

reg [31:0] mem [0:MEM_WORDS-1];

integer i;

wire       req           = wb_cyc && wb_stb;
wire       in_err_window = (lat_adr >= err_addr_lo) &&
                           (lat_adr <= err_addr_hi);
wire [3:0] byte_we       = lat_sel & {4{lat_we}};

initial begin
	for (i = 0; i < MEM_WORDS; i = i + 1)
		mem[i] = {8'hA0, i[7:0], 8'h0D, i[3:0]};
end

always @(posedge clk or negedge rst_n) begin
	if (!rst_n) begin
		sl_state  <= SL_IDLE;
		wb_ack    <= 1'b0;
		wb_err    <= 1'b0;
		wb_dat_r  <= 32'd0;
		wait_cnt  <= 8'd0;
		log_count <= 16'd0;
	end else begin
		case (sl_state)
		SL_IDLE: begin
			wb_ack <= 1'b0;
			wb_err <= 1'b0;
			if (req) begin
				// Blocking latch, stable for the whole transaction.
				lat_adr   = wb_adr;
				lat_dat_w = wb_dat_w;
				lat_sel   = wb_sel;
				lat_we    = wb_we;
				wait_cnt  = force_wait;
				sl_state  <= SL_WAIT;
			end
		end

		SL_WAIT: begin
`ifdef SLAVE_DEBUG
			if (wait_cnt == 8'd0)
				$display("    SLV lat_adr=%h dat=%h we=%b sel=%b",
				         lat_adr, lat_dat_w, lat_we, lat_sel);
`endif
			if (wait_cnt == 8'd0) begin
				lat_is_err = in_err_window;
				if (lat_is_err) begin
					wb_err <= 1'b1;
				end else begin
					wb_ack <= 1'b1;
					begin : do_access
						reg [31:0] cur;
						reg [31:0] merged;
						cur = mem[lat_adr[5:2]];
						merged = {
							byte_we[3] ? lat_dat_w[31:24] : cur[31:24],
							byte_we[2] ? lat_dat_w[23:16] : cur[23:16],
							byte_we[1] ? lat_dat_w[15:8]  : cur[15:8],
							byte_we[0] ? lat_dat_w[7:0]   : cur[7:0]
						};
						if (lat_we)
							mem[lat_adr[5:2]] <= merged;
						wb_dat_r <= lat_we ? merged
						                   : mem[lat_adr[5:2]];
					end
				end

				if (log_count < LOG_DEPTH) begin
					log_addr[log_count] <= lat_adr;
					log_data[log_count] <= lat_dat_w;
					log_sel [log_count] <= lat_sel;
					log_we  [log_count] <= lat_we;
					log_err [log_count] <= lat_is_err;
					log_count           <= log_count + 16'd1;
				end
				sl_state <= SL_RESP;
			end else begin
				wait_cnt <= wait_cnt - 8'd1;
			end
		end

		SL_RESP: begin
			// Hold the response until the master drops STB.
			if (!wb_stb) begin
				wb_ack   <= 1'b0;
				wb_err   <= 1'b0;
				sl_state <= SL_IDLE;
			end
		end

		default: sl_state <= SL_IDLE;
		endcase
	end
end

endmodule
