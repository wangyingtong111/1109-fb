`timescale 1 ns / 1 ps

// video_underrun_guard
//
// Position-owned pixel guard for a free-running display pixel clock.
// The timing inputs are never stopped.  A read response is used only when its
// frame/row/column context matches the active timing slot.  Missing or late
// responses therefore cannot shift colors into another scanline or frame.
//
// The module contains no line buffer and no stall-depth-dependent queue.
// Its only state is the output pipeline registers, one row-under-run flag,
// and bounded statistics counters.

module video_underrun_guard #(
    parameter integer H_ACTIVE         = 8,
    parameter integer COL_W            = 4,
    parameter integer ROW_W            = 4,
    parameter integer FRAME_W          = 2,
    // 1'b1: require frame/row/column response context to match the display slot.
    // 1'b0: legacy ordered pixel stream; every valid visible pixel is accepted.
    parameter [0:0] REQUIRE_TAG_MATCH = 1'b1,
    parameter [23:0]  UNDER_RUN_COLOR  = 24'hFF8C00 // Convention: orange.
) (
    input  wire                     clk,
    input  wire                     rst_n,

    // Free-running timing/coordinate stream from the video timing generator.
    input  wire                     timing_de,
    input  wire                     timing_hsync,
    input  wire                     timing_vsync,
    input  wire [FRAME_W-1:0]       timing_frame,
    input  wire [ROW_W-1:0]         timing_row,
    input  wire [COL_W-1:0]         timing_col,

    // Existing framebuffer pixel read side: ordinary valid/RGB pixel input
    // plus the read-response frame/row/column context.
    input  wire                     pixel_valid,
    input  wire [FRAME_W-1:0]       pixel_frame,
    input  wire [ROW_W-1:0]         pixel_row,
    input  wire [COL_W-1:0]         pixel_col,
    input  wire [23:0]             pixel_color,

    // Guarded display stream.  Timing and pixel data are registered together
    // for one pixel-clock beat; there is no whole-line delay.
    output reg                      out_de,
    output reg                      out_hsync,
    output reg                      out_vsync,
    output reg [FRAME_W-1:0]        out_frame,
    output reg [ROW_W-1:0]          out_row,
    output reg [COL_W-1:0]          out_col,
    output reg [23:0]               out_color,
    output reg                      out_underrun,
    output reg [1:0]                out_status,

    // Waveform/statistics observations.
    output wire                     underrun_event,
    output reg [31:0]               underrun_count,
    output reg [31:0]               stale_response_count,
    output reg [31:0]               good_line_count,
    output reg [FRAME_W-1:0]        last_good_frame,
    output reg [ROW_W-1:0]          last_good_row
);

    localparam [1:0] STATUS_DATA     = 2'd0;
    localparam [1:0] STATUS_UNDERRUN = 2'd1;
    localparam [1:0] STATUS_BLANK     = 2'd2;
    localparam [COL_W-1:0] LAST_COL   = H_ACTIVE[COL_W-1:0] - 1'b1;

    reg row_had_underrun;

    // A response is consumable only at the exact slot it describes.
    wire response_matches_slot =
        timing_de &&
        pixel_valid &&
        (!REQUIRE_TAG_MATCH ||
         ((pixel_frame == timing_frame) &&
          (pixel_row   == timing_row) &&
          (pixel_col   == timing_col)));

    wire underrun_now          = timing_de && !response_matches_slot;
    wire stale_response_now    = pixel_valid && !response_matches_slot;
    wire end_of_active_row     = timing_de && (timing_col == LAST_COL);
    wire row_bad_at_end        = row_had_underrun || underrun_now;

    assign underrun_event = out_underrun;

    always @(posedge clk) begin
        if (!rst_n) begin
            out_de               <= 1'b0;
            out_hsync            <= 1'b0;
            out_vsync            <= 1'b0;
            out_frame            <= {FRAME_W{1'b0}};
            out_row              <= {ROW_W{1'b0}};
            out_col              <= {COL_W{1'b0}};
            out_color            <= 24'h000000;
            out_underrun         <= 1'b0;
            out_status           <= STATUS_BLANK;

            row_had_underrun     <= 1'b0;
            underrun_count       <= 32'd0;
            stale_response_count <= 32'd0;
            good_line_count      <= 32'd0;
            last_good_frame      <= {FRAME_W{1'b0}};
            last_good_row        <= {ROW_W{1'b0}};
        end else begin
            // Pass the free-running timing through with the same one-beat
            // output register stage as the guarded pixel.
            out_de     <= timing_de;
            out_hsync  <= timing_hsync;
            out_vsync  <= timing_vsync;
            out_frame  <= timing_frame;
            out_row    <= timing_row;
            out_col    <= timing_col;

            out_underrun <= 1'b0;
            out_status   <= STATUS_BLANK;
            out_color    <= 24'h000000;

            if (timing_de) begin
                if (response_matches_slot) begin
                    out_color  <= pixel_color;
                    out_status <= STATUS_DATA;
                end else begin
                    // Empty or late/mis-tagged slot: deterministic substitute.
                    out_color    <= UNDER_RUN_COLOR;
                    out_status   <= STATUS_UNDERRUN;
                    out_underrun <= 1'b1;
                    underrun_count <= underrun_count + 32'd1;
                end

                if (end_of_active_row && !row_bad_at_end) begin
                    good_line_count <= good_line_count + 32'd1;
                    last_good_frame <= timing_frame;
                    last_good_row   <= timing_row;
                end

                row_had_underrun <= end_of_active_row ? 1'b0 : row_bad_at_end;
            end

            if (stale_response_now) begin
                stale_response_count <= stale_response_count + 32'd1;
            end
        end
    end

endmodule
