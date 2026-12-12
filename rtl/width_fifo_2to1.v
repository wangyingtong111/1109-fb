// width_fifo_2to1.v
//
// Asynchronous width-converting elastic buffer.
//
//   Write side: DIN_WIDTH-bit halfwords, one per wclk when wr_en is asserted.
//   Read side : (2*DIN_WIDTH)-bit words, one per rclk when rd_en is asserted.
//
// Every output word is assembled from exactly two consecutive, real write
// halfwords.  The first accepted halfword is held in an "open half" register
// and is never committed to the group RAM: a word appears in the RAM only
// when the matching second halfword arrives.  As a consequence:
//
//   - a missing halfword or a write-side phase reset cannot leave a stale
//     half paired with fresh data,
//   - equal data values (for example word N's upper half equal to word N+1's
//     lower half) are distinguished by the accepted write position,
//   - a complete, already published word survives a later halfword/phase
//     reset and a paused read side unchanged.
//
// Two write-side reset controls are provided:
//   wrst_n     : full asynchronous reset of the write domain (startup).
//   wphase_rst : synchronous, one-or-more-cycle phase rebuild strobe.  It
//                drops only the unpaired open halfword; committed groups,
//                the RAM and the group pointer are preserved, so already
//                published words remain valid and no stale half is reused.
//
// The buffer depth grows only with the number of groups actually in flight:
// one RAM entry per committed 2:1 group, plus a single open-half register.
//
// Clocks are fully independent.  Pointers cross clock domains through two
// flip-flop gray-code synchronizers; no clock ratio or starting phase is
// assumed.

`timescale 1ns/1ps

module width_fifo_2to1 #(
    parameter DIN_WIDTH = 20,
    parameter GRP_DEPTH = 4          // must be a power of two, >= 2
) (
    input  wire                  wclk,
    input  wire                  wrst_n,
    input  wire [DIN_WIDTH-1:0] din,
    input  wire                  wr_en,
    input  wire                  wphase_rst,
    output wire                  full,
    output wire                  half_open,

    input  wire                  rclk,
    input  wire                  rrst_n,
    output reg  [2*DIN_WIDTH-1:0] dout,
    input  wire                  rd_en,
    output wire                  empty
);

    localparam ADDR_W = $clog2(GRP_DEPTH);
    localparam WORD_W = 2*DIN_WIDTH;

    // ------------------------------------------------------------------
    // Storage: one RAM row per committed group + one open-half register.
    // ------------------------------------------------------------------
    reg [WORD_W-1:0] mem [0:GRP_DEPTH-1];

    reg [DIN_WIDTH-1:0] open_data;
    reg                 open_valid;

    // ------------------------------------------------------------------
    // Write-domain pointers.
    //   wptr  : next group slot to commit (wraps over GRP_DEPTH).
    //   wopen : odd number of accepted halfwords => a group is being built.
    // ------------------------------------------------------------------
    reg [ADDR_W:0] wptr;

    wire [ADDR_W:0] wptr_next     = wptr + 1'b1;
    wire [ADDR_W:0] wptr_gray     = (wptr      >> 1) ^ wptr;
    wire [ADDR_W:0] wptr_next_gray= (wptr_next >> 1) ^ wptr_next;

    // ------------------------------------------------------------------
    // Read-domain pointers and gray synchronizers.
    // ------------------------------------------------------------------
    reg  [ADDR_W:0] rptr;
    reg  [ADDR_W:0] rptr_gray_q1;
    reg  [ADDR_W:0] rptr_gray_q2;

    wire [ADDR_W:0] rptr_gray = (rptr >> 1) ^ rptr;

    always @(posedge rclk or negedge rrst_n) begin
        if (!rrst_n) begin
            rptr_gray_q1 <= {(ADDR_W+1){1'b0}};
            rptr_gray_q2 <= {(ADDR_W+1){1'b0}};
        end else begin
            rptr_gray_q1 <= rptr_gray;
            rptr_gray_q2 <= rptr_gray_q1;
        end
    end

    function [ADDR_W:0] gray2bin(input [ADDR_W:0] g);
        integer i;
        reg [ADDR_W:0] b;
        begin
            b[ADDR_W] = g[ADDR_W];
            for (i = ADDR_W-1; i >= 0; i = i-1)
                b[i] = b[i+1] ^ g[i];
            gray2bin = b;
        end
    endfunction

    wire [ADDR_W:0] rptr_in_wclk = gray2bin(rptr_gray_q2);

    // No free group slot.  The matching second half of an already open
    // group is still admitted (wr_accept below), because that slot was
    // reserved by its first halfword before full could assert.
    //
    // Classic gray-code full test on the NEXT write pointer: its top two
    // bits are inverted relative to the synchronized read pointer while all
    // lower bits match.  This is wrap-safe for power-of-two depths.
    assign full = !open_valid &&
        (wptr_next_gray ==
         {~rptr_gray_q2[ADDR_W:ADDR_W-1],
          rptr_gray_q2[ADDR_W-2:0]});

    wire wr_accept = wr_en && (!full || open_valid);

    // ------------------------------------------------------------------
    // Write-domain sequential logic.
    // ------------------------------------------------------------------
    always @(posedge wclk or negedge wrst_n) begin
        if (!wrst_n) begin
            wptr       <= {(ADDR_W+1){1'b0}};
            open_valid <= 1'b0;
            open_data  <= {DIN_WIDTH{1'b0}};
        end else if (wphase_rst) begin
            // Phase rebuild: discard only the unpaired halfword.
            // Committed groups, the RAM and the group pointer are untouched,
            // so published words and pointer coherence are preserved.
            open_valid <= 1'b0;
            open_data  <= {DIN_WIDTH{1'b0}};
        end else if (wr_accept && !open_valid) begin
            // First halfword: reserve a group slot, keep it private.
            open_valid <= 1'b1;
            open_data  <= din;
        end else if (wr_accept && open_valid) begin
            // Second halfword: publish the complete group in order.
            mem[wptr[ADDR_W-1:0]] <= {open_data, din};
            wptr       <= wptr_next;
            open_valid <= 1'b0;
        end
    end

    assign half_open = open_valid;

    // ------------------------------------------------------------------
    // Write pointer synchronized into the read clock domain.
    // ------------------------------------------------------------------
    reg [ADDR_W:0] wptr_gray_q1;
    reg [ADDR_W:0] wptr_gray_q2;

    always @(posedge rclk or negedge rrst_n) begin
        if (!rrst_n) begin
            wptr_gray_q1 <= {(ADDR_W+1){1'b0}};
            wptr_gray_q2 <= {(ADDR_W+1){1'b0}};
        end else begin
            wptr_gray_q1 <= wptr_gray;
            wptr_gray_q2 <= wptr_gray_q1;
        end
    end

    wire [ADDR_W:0] wptr_in_rclk = gray2bin(wptr_gray_q2);

    // Only committed groups are visible.  An open halfword cannot make the
    // buffer look non-empty.
    assign empty = (rptr == wptr_in_rclk);

    // ------------------------------------------------------------------
    // Read-domain sequential logic.
    // ------------------------------------------------------------------
    always @(posedge rclk or negedge rrst_n) begin
        if (!rrst_n) begin
            rptr <= {(ADDR_W+1){1'b0}};
            dout <= {WORD_W{1'b0}};
        end else if (rd_en && !empty) begin
            dout <= mem[rptr[ADDR_W-1:0]];
            rptr <= rptr + 1'b1;
        end
    end

endmodule
