`timescale 1 ns / 1 ps

// Directed waveform/statistics test for video_underrun_guard.
//
// The fault DUT sees:
//   1. A mid-active-line bus pause on frame 0, row 1, columns 3..5.
//   2. A line-boundary bus pause across frame 0 rows 2/3 and columns 0..2.
//   3. Late responses tagged for earlier rows/columns.
//   4. A response belonging to frame 0 arriving at frame 1, column 0.
// A second DUT receives an uninterrupted per-column pattern and is the
// no-stall latency/alignment reference.

module tb_video_underrun_guard;

    localparam integer H_ACTIVE       = 8;
    localparam integer H_SYNC_WIDTH   = 2;
    localparam integer H_BLANK        = 4;
    localparam integer H_TOTAL        = H_ACTIVE + H_BLANK;
    localparam integer V_ACTIVE       = 6;
    localparam integer V_BLANK       = 3;
    localparam integer V_TOTAL        = V_ACTIVE + V_BLANK;
    localparam integer FRAMES         = 2;
    localparam integer CYCLES_FRAME   = V_TOTAL * H_TOTAL;
    localparam integer TOTAL_CYCLES   = FRAMES * CYCLES_FRAME;
    localparam integer CLEAN_GOOD_LINES = FRAMES * V_ACTIVE;

    localparam integer COL_W          = 4;
    localparam integer ROW_W          = 4;
    localparam integer FRAME_W        = 2;

    localparam [23:0] UNDER_RUN_COLOR = 24'hFF8C00;
    localparam [23:0] OLD_FRAME_COLOR = 24'h123456;

    reg clk;
    reg rst_n;

    reg t_de;
    reg t_hsync;
    reg t_vsync;
    reg [FRAME_W-1:0] t_frame;
    reg [ROW_W-1:0]   t_row;
    reg [COL_W-1:0]   t_col;

    reg f_valid;
    reg [FRAME_W-1:0] f_frame;
    reg [ROW_W-1:0]   f_row;
    reg [COL_W-1:0]   f_col;
    reg [23:0]        f_color;
    reg               bus_pause;

    reg c_valid;
    reg [FRAME_W-1:0] c_frame;
    reg [ROW_W-1:0]   c_row;
    reg [COL_W-1:0]   c_col;
    reg [23:0]        c_color;

    wire        f_out_de;
    wire        f_out_hsync;
    wire        f_out_vsync;
    wire [FRAME_W-1:0] f_out_frame;
    wire [ROW_W-1:0]   f_out_row;
    wire [COL_W-1:0]   f_out_col;
    wire [23:0]        f_out_color;
    wire        f_out_underrun;
    wire [1:0]  f_out_status;
    wire        f_underrun_event;
    wire [31:0] f_underrun_count;
    wire [31:0] f_stale_count;
    wire [31:0] f_good_count;
    wire [FRAME_W-1:0] f_last_good_frame;
    wire [ROW_W-1:0]   f_last_good_row;

    wire        c_out_de;
    wire        c_out_hsync;
    wire        c_out_vsync;
    wire [FRAME_W-1:0] c_out_frame;
    wire [ROW_W-1:0]   c_out_row;
    wire [COL_W-1:0]   c_out_col;
    wire [23:0]        c_out_color;
    wire        c_out_underrun;
    wire [1:0]  c_out_status;
    wire        c_underrun_event;
    wire [31:0] c_underrun_count;
    wire [31:0] c_stale_count;
    wire [31:0] c_good_count;
    wire [FRAME_W-1:0] c_last_good_frame;
    wire [ROW_W-1:0]   c_last_good_row;

    integer errors;
    integer cycle;
    integer observed_fault_pixels;
    integer observed_fault_under;
    integer observed_stale;
    integer observed_clean_pixels;
    integer prev_good_count;

    integer trace_fd;
    integer under_fd;
    integer stale_fd;
    integer line_fd;
    integer bus_fd;
    integer clean_fd;

    initial clk = 1'b0;
    always #5 clk = ~clk;

    initial begin
        $dumpfile("build/video_underrun_guard.vcd");
        $dumpvars(0, tb_video_underrun_guard);
    end

    function [23:0] column_color;
        input integer col;
        begin
            case (col)
                0: column_color = 24'hFF1010; // red
                1: column_color = 24'h10FF10; // green
                2: column_color = 24'h1010FF; // blue
                3: column_color = 24'hFFFF00; // yellow
                4: column_color = 24'h00FFFF; // cyan
                5: column_color = 24'hFF00FF; // magenta
                6: column_color = 24'hFFFFFF; // white
                7: column_color = 24'h808080; // gray
                default: column_color = 24'h000000;
            endcase
        end
    endfunction

    function integer expected_under_slot;
        input integer frame_id;
        input integer row_id;
        input integer col_id;
        begin
            expected_under_slot =
                ((frame_id == 0) && (row_id == 1) && (col_id >= 3) && (col_id <= 5)) ||
                ((frame_id == 0) && (row_id == 3) && (col_id >= 0) && (col_id <= 2)) ||
                ((frame_id == 1) && (row_id == 0) && (col_id == 0));
        end
    endfunction

    video_underrun_guard #(
        .H_ACTIVE(H_ACTIVE),
        .COL_W(COL_W),
        .ROW_W(ROW_W),
        .FRAME_W(FRAME_W),
        .UNDER_RUN_COLOR(UNDER_RUN_COLOR)
    ) dut_fault (
        .clk(clk),
        .rst_n(rst_n),
        .timing_de(t_de),
        .timing_hsync(t_hsync),
        .timing_vsync(t_vsync),
        .timing_frame(t_frame),
        .timing_row(t_row),
        .timing_col(t_col),
        .pixel_valid(f_valid),
        .pixel_frame(f_frame),
        .pixel_row(f_row),
        .pixel_col(f_col),
        .pixel_color(f_color),
        .out_de(f_out_de),
        .out_hsync(f_out_hsync),
        .out_vsync(f_out_vsync),
        .out_frame(f_out_frame),
        .out_row(f_out_row),
        .out_col(f_out_col),
        .out_color(f_out_color),
        .out_underrun(f_out_underrun),
        .out_status(f_out_status),
        .underrun_event(f_underrun_event),
        .underrun_count(f_underrun_count),
        .stale_response_count(f_stale_count),
        .good_line_count(f_good_count),
        .last_good_frame(f_last_good_frame),
        .last_good_row(f_last_good_row)
    );

    video_underrun_guard #(
        .H_ACTIVE(H_ACTIVE),
        .COL_W(COL_W),
        .ROW_W(ROW_W),
        .FRAME_W(FRAME_W),
        .UNDER_RUN_COLOR(UNDER_RUN_COLOR)
    ) dut_clean (
        .clk(clk),
        .rst_n(rst_n),
        .timing_de(t_de),
        .timing_hsync(t_hsync),
        .timing_vsync(t_vsync),
        .timing_frame(t_frame),
        .timing_row(t_row),
        .timing_col(t_col),
        .pixel_valid(c_valid),
        .pixel_frame(c_frame),
        .pixel_row(c_row),
        .pixel_col(c_col),
        .pixel_color(c_color),
        .out_de(c_out_de),
        .out_hsync(c_out_hsync),
        .out_vsync(c_out_vsync),
        .out_frame(c_out_frame),
        .out_row(c_out_row),
        .out_col(c_out_col),
        .out_color(c_out_color),
        .out_underrun(c_out_underrun),
        .out_status(c_out_status),
        .underrun_event(c_underrun_event),
        .underrun_count(c_underrun_count),
        .stale_response_count(c_stale_count),
        .good_line_count(c_good_count),
        .last_good_frame(c_last_good_frame),
        .last_good_row(c_last_good_row)
    );

    task drive_cycle;
        input integer cycle_index;
        integer frame_id;
        integer scanline;
        integer row_id;
        integer col_id;
        begin
            frame_id  = cycle_index / CYCLES_FRAME;
            scanline  = cycle_index % CYCLES_FRAME;
            row_id    = scanline / H_TOTAL;
            col_id    = scanline % H_TOTAL;

            t_frame   = frame_id[FRAME_W-1:0];
            t_row     = row_id[ROW_W-1:0];
            t_col     = col_id[COL_W-1:0];
            t_de      = (row_id < V_ACTIVE) && (col_id < H_ACTIVE);
            t_hsync   = (col_id >= H_ACTIVE + 1) &&
                        (col_id <  H_ACTIVE + 1 + H_SYNC_WIDTH);
            t_vsync   = (row_id == V_ACTIVE) && (col_id < 2);

            bus_pause = 1'b0;

            // Clean reference read endpoint: every visible column has its
            // own distinct colour and matching context.
            c_valid = t_de;
            c_frame = t_frame;
            c_row   = t_row;
            c_col   = t_col;
            c_color = column_color(col_id);

            // Fault read endpoint starts as an aligned pixel stream.
            f_valid = t_de;
            f_frame = t_frame;
            f_row   = t_row;
            f_col   = t_col;
            f_color = column_color(col_id);

            // Pause 1: middle of frame 0 row 1.
            if ((frame_id == 0) && (row_id == 1) &&
                (col_id >= 3) && (col_id <= 5)) begin
                f_valid   = 1'b0;
                bus_pause = 1'b1;
            end

            // Late response for missed row 1 column 3 arrives in blanking.
            if ((frame_id == 0) && (row_id == 1) && (col_id == 11)) begin
                f_valid = 1'b1;
                f_frame = 2'd0;
                f_row   = 4'd1;
                f_col   = 4'd3;
                f_color = column_color(3);
            end

            // Pause 2 starts at the row 2/row 3 junction.  A second old
            // response is delivered in the last blank beat of row 2.
            if ((frame_id == 0) && (row_id == 2) && (col_id == 11)) begin
                f_valid = 1'b1;
                f_frame = 2'd0;
                f_row   = 4'd1;
                f_col   = 4'd4;
                f_color = column_color(4);
                bus_pause = 1'b1;
            end

            // Boundary pause continues into the first columns of row 3.
            // At column 1 an even older row-1 response is offered at the
            // current row-3 position; it must not replace row 3 colour.
            if ((frame_id == 0) && (row_id == 3) && (col_id <= 2)) begin
                bus_pause = 1'b1;
                if (col_id == 1) begin
                    f_valid = 1'b1;
                    f_frame = 2'd0;
                    f_row   = 4'd1;
                    f_col   = 4'd3;
                    f_color = column_color(3);
                end else begin
                    f_valid = 1'b0;
                end
            end

            // Acceptance response: an actual frame-0 pixel reaches frame 1
            // column 0 before the next fully supplied scanline.
            if ((frame_id == 1) && (row_id == 0) && (col_id == 0)) begin
                f_valid = 1'b1;
                f_frame = 2'd0;
                f_row   = V_ACTIVE - 1;
                f_col   = 4'd7;
                f_color = OLD_FRAME_COLOR;
            end

            if (bus_pause) begin
                $fwrite(bus_fd, "%0d,%0d,%0d,%0d\n",
                        cycle_index, frame_id, row_id, col_id);
            end
        end
    endtask

    initial begin : monitor
        forever begin
            @(posedge clk);
            #2;

            if (rst_n) begin
                if ((dut_fault.out_de !== t_de) ||
                    (dut_fault.out_hsync !== t_hsync) ||
                    (dut_fault.out_vsync !== t_vsync) ||
                    (dut_fault.out_frame !== t_frame) ||
                    (dut_fault.out_row !== t_row) ||
                    (dut_fault.out_col !== t_col)) begin
                    $display("FAIL: fault timing/coordinate alignment changed at %0t", $time);
                    errors = errors + 1;
                end

                if ((dut_clean.out_de !== t_de) ||
                    (dut_clean.out_hsync !== t_hsync) ||
                    (dut_clean.out_vsync !== t_vsync) ||
                    (dut_clean.out_frame !== t_frame) ||
                    (dut_clean.out_row !== t_row) ||
                    (dut_clean.out_col !== t_col)) begin
                    $display("FAIL: clean timing/coordinate alignment changed at %0t", $time);
                    errors = errors + 1;
                end

                if (dut_fault.out_de) begin
                    observed_fault_pixels = observed_fault_pixels + 1;

                    $fwrite(trace_fd,
                        "%0t,%0d,%0d,%0d,%0d,%h,%0d,%0d,%0d,%0d,%0d,%h\n",
                        $time,
                        dut_fault.out_frame, dut_fault.out_row, dut_fault.out_col,
                        dut_fault.out_status, dut_fault.out_color, dut_fault.out_underrun,
                        f_valid, f_frame, f_row, f_col, f_color);

                    if (dut_fault.out_underrun) begin
                        observed_fault_under = observed_fault_under + 1;
                        $fwrite(under_fd, "%0t,%0d,%0d,%0d,%06h\n",
                            $time, dut_fault.out_frame, dut_fault.out_row,
                            dut_fault.out_col, dut_fault.out_color);
                    end

                    if (expected_under_slot(
                            dut_fault.out_frame,
                            dut_fault.out_row,
                            dut_fault.out_col)) begin
                        if ((dut_fault.out_underrun !== 1'b1) ||
                            (dut_fault.out_status !== 2'd1) ||
                            (dut_fault.out_color !== UNDER_RUN_COLOR)) begin
                            $display("FAIL: expected underrun at frame=%0d row=%0d col=%0d, got status=%02d color=%06h under=%b",
                                dut_fault.out_frame, dut_fault.out_row, dut_fault.out_col,
                                dut_fault.out_status, dut_fault.out_color,
                                dut_fault.out_underrun);
                            errors = errors + 1;
                        end
                    end else if ((dut_fault.out_underrun !== 1'b0) ||
                                 (dut_fault.out_status !== 2'd0) ||
                                 (dut_fault.out_color !== column_color(dut_fault.out_col))) begin
                        $display("FAIL: expected pattern at frame=%0d row=%0d col=%0d, got status=%02d color=%06h under=%b",
                            dut_fault.out_frame, dut_fault.out_row, dut_fault.out_col,
                            dut_fault.out_status, dut_fault.out_color,
                            dut_fault.out_underrun);
                        errors = errors + 1;
                    end
                end

                if (dut_clean.out_de) begin
                    observed_clean_pixels = observed_clean_pixels + 1;
                    $fwrite(clean_fd,
                        "%0t,%0d,%0d,%0d,%06h,%0d\n",
                        $time, dut_clean.out_frame, dut_clean.out_row,
                        dut_clean.out_col, dut_clean.out_color, dut_clean.out_status);

                    if ((dut_clean.out_underrun !== 1'b0) ||
                        (dut_clean.out_status !== 2'd0) ||
                        (dut_clean.out_color !== column_color(dut_clean.out_col))) begin
                        $display("FAIL: clean reference pixel mismatch at frame=%0d row=%0d col=%0d color=%06h",
                            dut_clean.out_frame, dut_clean.out_row,
                            dut_clean.out_col, dut_clean.out_color);
                        errors = errors + 1;
                    end
                end

                if (f_valid &&
                    !(t_de &&
                      (f_frame == t_frame) &&
                      (f_row   == t_row) &&
                      (f_col   == t_col))) begin
                    observed_stale = observed_stale + 1;
                    $fwrite(stale_fd,
                        "%0t,%0d,%0d,%0d,%0d,%0d,%0d,%06h\n",
                        $time, t_frame, t_row, t_col,
                        f_frame, f_row, f_col, f_color);
                end

                if (f_good_count != prev_good_count) begin
                    $fwrite(line_fd, "%0t,%0d,%0d,%0d\n",
                        $time, f_last_good_frame, f_last_good_row, f_good_count);
                    prev_good_count = f_good_count;
                end
            end
        end
    end

    initial begin : test_sequence
        errors = 0;
        observed_fault_pixels = 0;
        observed_fault_under = 0;
        observed_stale = 0;
        observed_clean_pixels = 0;
        prev_good_count = 0;

        trace_fd = $fopen("build/pixel_trace_fault.csv", "w");
        under_fd = $fopen("build/underrun_events.csv", "w");
        stale_fd = $fopen("build/stale_events.csv", "w");
        line_fd  = $fopen("build/line_events.csv", "w");
        bus_fd   = $fopen("build/bus_pause_events.csv", "w");
        clean_fd = $fopen("build/pixel_trace_clean.csv", "w");

        $fwrite(trace_fd, "time,frame,row,col,status,color,underrun,input_valid,input_frame,input_row,input_col,input_color\n");
        $fwrite(under_fd, "time,frame,row,col,color\n");
        $fwrite(stale_fd, "time,current_frame,current_row,current_col,input_frame,input_row,input_col,color\n");
        $fwrite(line_fd, "time,good_frame,good_row,good_line_count\n");
        $fwrite(bus_fd, "cycle,frame,row,col\n");
        $fwrite(clean_fd, "time,frame,row,col,color,status\n");

        clk = 1'b0;
        rst_n = 1'b0;
        t_de = 1'b0;
        t_hsync = 1'b0;
        t_vsync = 1'b0;
        t_frame = 2'd0;
        t_row = 4'd0;
        t_col = 4'd0;
        f_valid = 1'b0;
        f_frame = 2'd0;
        f_row = 4'd0;
        f_col = 4'd0;
        f_color = 24'h000000;
        bus_pause = 1'b0;
        c_valid = 1'b0;
        c_frame = 2'd0;
        c_row = 4'd0;
        c_col = 4'd0;
        c_color = 24'h000000;

        repeat (4) @(posedge clk);
        @(negedge clk);
        rst_n = 1'b1;

        for (cycle = 0; cycle < TOTAL_CYCLES; cycle = cycle + 1) begin
            drive_cycle(cycle);
            @(negedge clk);
        end

        #20;

        if (f_underrun_count !== 32'd7) begin
            $display("FAIL: DUT underrun_count=%0d expected 7", f_underrun_count);
            errors = errors + 1;
        end
        if (f_stale_count !== 32'd4) begin
            $display("FAIL: DUT stale_response_count=%0d expected 4", f_stale_count);
            errors = errors + 1;
        end
        if (f_good_count !== 32'd9) begin
            $display("FAIL: DUT good_line_count=%0d expected 9", f_good_count);
            errors = errors + 1;
        end
        if ((f_last_good_frame !== 2'd1) || (f_last_good_row !== 4'd5)) begin
            $display("FAIL: last good line=(%0d,%0d) expected (1,5)",
                f_last_good_frame, f_last_good_row);
            errors = errors + 1;
        end
        if (c_underrun_count !== 32'd0 || c_stale_count !== 32'd0 ||
            c_good_count !== CLEAN_GOOD_LINES) begin
            $display("FAIL: clean stats under=%0d stale=%0d good=%0d expected 0/0/%0d",
                c_underrun_count, c_stale_count, c_good_count, FRAMES * V_ACTIVE);
            errors = errors + 1;
        end
        if (observed_fault_pixels !== FRAMES * V_ACTIVE * H_ACTIVE) begin
            $display("FAIL: observed fault pixels=%0d expected %0d",
                observed_fault_pixels, FRAMES * V_ACTIVE * H_ACTIVE);
            errors = errors + 1;
        end
        if (observed_fault_under !== 7) begin
            $display("FAIL: observed underrun pixels=%0d expected 7", observed_fault_under);
            errors = errors + 1;
        end
        if (observed_stale !== 4) begin
            $display("FAIL: observed stale responses=%0d expected 4", observed_stale);
            errors = errors + 1;
        end
        if (observed_clean_pixels !== FRAMES * V_ACTIVE * H_ACTIVE) begin
            $display("FAIL: observed clean pixels=%0d expected %0d",
                observed_clean_pixels, FRAMES * V_ACTIVE * H_ACTIVE);
            errors = errors + 1;
        end

        $fclose(trace_fd);
        $fclose(under_fd);
        $fclose(stale_fd);
        $fclose(line_fd);
        $fclose(bus_fd);
        $fclose(clean_fd);

        $display("STAT fault_pixels=%0d underrun_pixels=%0d stale_responses=%0d good_lines=%0d clean_pixels=%0d",
            observed_fault_pixels, observed_fault_under, observed_stale,
            f_good_count, observed_clean_pixels);

        if (errors == 0) begin
            $display("PASS: video_underrun_guard waveform and statistics checks");
            $finish;
        end else begin
            $display("FAIL: %0d video_underrun_guard check(s)", errors);
            $fatal(1);
        end
    end

    initial begin : timeout_watchdog
        #5000;
        $display("FAIL: simulation timeout");
        $fatal(1);
    end

endmodule
