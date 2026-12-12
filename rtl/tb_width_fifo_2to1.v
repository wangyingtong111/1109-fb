// tb_width_fifo_2to1.v
//
// Self-checking testbench for width_fifo_2to1.
//
//   iverilog -g2012 -o sim.vvp rtl/width_fifo_2to1.v rtl/tb_width_fifo_2to1.v
//   vvp sim.vvp [-vcd] [-vcd-plus]
//
// Clock periods are plusarg configurable so the same checks run under
// several independent clock ratios / starting phases:
//
//   vvp sim.vvp +WP=10 +RP=22     (near, non-exact 2:1 ratio)
//   vvp sim.vvp +WP=7  +RP=13     (fast writer, non-integer ratio)

`timescale 1ns/1ps

module tb_width_fifo_2to1;

    localparam DIN_W = 20;
    localparam WORD_W = 40;
    localparam DEPTH = 4;

    reg                   wclk = 1'b0;
    reg                   wrst_n = 1'b0;
    reg  [DIN_W-1:0]      din = {DIN_W{1'b0}};
    reg                   wr_en = 1'b0;
    reg                   wphase_rst = 1'b0;
    wire                  full;
    wire                  half_open;

    reg                   rclk = 1'b0;
    reg                   rrst_n = 1'b0;
    wire [WORD_W-1:0]     dout;
    reg                   rd_en = 1'b0;
    wire                  empty;

    integer WP = 10;
    integer RP = 22;
    integer errors = 0;
    integer checks = 0;

    initial begin
        if (!$value$plusargs("WP=%d", WP)) WP = 10;
        if (!$value$plusargs("RP=%d", RP)) RP = 22;
    end

    always #(WP/2.0) wclk = ~wclk;
    always #(RP/2.0) rclk = ~rclk;

    width_fifo_2to1 #(
        .DIN_WIDTH(DIN_W),
        .GRP_DEPTH(DEPTH)
    ) dut (
        .wclk(wclk), .wrst_n(wrst_n), .din(din), .wr_en(wr_en),
        .wphase_rst(wphase_rst),
        .full(full), .half_open(half_open),
        .rclk(rclk), .rrst_n(rrst_n), .dout(dout), .rd_en(rd_en),
        .empty(empty)
    );

    reg [255:0] msg_text;

    task check(input integer cond, input [255:0] msg);
    begin
        checks = checks + 1;
        if (cond !== 1) begin
            errors = errors + 1;
            $sformat(msg_text, "%0s", msg);
            $display("FAIL: %0s (t=%0t, WP=%0d RP=%0d)", msg_text, $time, WP, RP);
        end
    end
    endtask

    task push(input [DIN_W-1:0] value);
    begin
        wait (full === 1'b0);
        @(negedge wclk);
        din   = value;
        wr_en = 1'b1;
        @(negedge wclk);
        wr_en = 1'b0;
        din   = {DIN_W{1'b0}};
        #1;
    end
    endtask

    integer pop_time;
    integer pop_latency;

    task pop(output [WORD_W-1:0] value);
    begin
        // Start the read pulse in the middle of a cycle to avoid racing
        // the edge on which empty itself deasserts.
        wait (empty === 1'b0);
        @(negedge rclk);
        rd_en    = 1'b1;
        pop_time = $time;
        @(negedge rclk);
        rd_en = 1'b0;
        @(posedge rclk);
        #1;
        pop_latency = ($time - pop_time) / RP;
        value = dout;
    end
    endtask

    task expect_word(input [DIN_W-1:0] lo, input [DIN_W-1:0] hi);
        reg [WORD_W-1:0] want;
        reg [WORD_W-1:0] got;
        integer latency;
    begin
        want = {lo, hi};
        pop(got);
        latency = pop_latency;
        check(got === want, "word data/order");
        check(latency <= 2, "first valid word within 2 wide clocks");
    end
    endtask

    // --------------------------------------------------------------
    // Random-stream model queue (test 4).
    // --------------------------------------------------------------
    reg [WORD_W-1:0] exp_mem [0:255];
    integer exp_tail = 0;
    reg [DIN_W-1:0] rand_first;
    integer rand_parity = 0;
    integer rand_mode = 0;
    integer drain_head = 0;

    // Background reader for the random stream.
    initial begin
        forever begin
            @(posedge rclk);
            if (rand_mode && (drain_head != exp_tail) && !rd_en) begin
                if (!empty) begin
                    rd_en = 1'b1;
                    @(posedge rclk);
                    rd_en = 1'b0;
                    check(dout === exp_mem[drain_head], "random stream word");
                    drain_head = drain_head + 1;
                end
            end
        end
    end

    integer idx;
    integer gap;
    reg [DIN_W-1:0] rv;
    reg [WORD_W-1:0] held;

    initial begin
        $display("== width_fifo_2to1 TB (WP=%0d RP=%0d) ==", WP, RP);

        // Reset, both domains.
        wr_en = 0; rd_en = 0;
        wrst_n = 1'b0; rrst_n = 1'b0;
        repeat (4) @(posedge wclk);
        repeat (4) @(posedge rclk);
        wrst_n = 1'b1; rrst_n = 1'b1;
        repeat (3) @(posedge wclk);
        check(empty === 1'b1, "empty after reset");
        check(half_open === 1'b0, "no open half after reset");

        // ----------------------------------------------------------
        // Test 1: pairing order, half-group state, duplicate values.
        // Stream: 12, 21, 21, 33 -> {12,21} then {21,33}.
        // ----------------------------------------------------------
        push(20'd12);
        check(half_open === 1'b1, "first half opens a group");
        check(empty === 1'b1, "open half is not a published word");

        push(20'd21);
        check(half_open === 1'b0, "second half closes the group");
        expect_word(20'd12, 20'd21);

        push(20'd21);
        check(half_open === 1'b1, "duplicate 21 starts a new group");
        push(20'd33);
        expect_word(20'd21, 20'd33);

        // Adjacent equal halves and boundary values.
        push(20'd7);
        push(20'd7);
        expect_word(20'd7, 20'd7);
        push(20'd0);
        push({20{1'b1}});
        expect_word(20'd0, {20{1'b1}});

        // ----------------------------------------------------------
        // Test 2: write-side phase rebuild. The open halfword is dropped
        // and never reused, while a committed word stays published and
        // the group pointer space stays coherent (no double reset).
        // ----------------------------------------------------------
        push(20'd60);
        push(20'd61);                 // complete word {60,61}
        push(20'd62);                 // open half, about to be lost
        check(half_open === 1'b1, "half open before write reset");

        @(negedge wclk);
        wphase_rst = 1'b1;
        repeat (2) @(negedge wclk);
        wphase_rst = 1'b0;
        #1;

        check(half_open === 1'b0, "phase reset clears the open half");
        expect_word(20'd60, 20'd61); // previously confirmed word retained

        push(20'd50);
        push(20'd51);
        expect_word(20'd50, 20'd51); // fresh group, no borrowed 62

        // ----------------------------------------------------------
        // Test 3: backpressure, full status, held output, resume.
        // Drive the buffer from empty to naturally full without reading,
        // polling full instead of assuming a CDC sampling instant.
        // ----------------------------------------------------------
        // Clean slate so the write-side view of the read pointer starts
        // coherent; the backpressure behavior is independent of history.
        wrst_n = 1'b0;
        rrst_n = 1'b0;
        repeat (3) @(posedge wclk);
        repeat (3) @(posedge rclk);
        wrst_n = 1'b1;
        rrst_n = 1'b1;
        repeat (3) @(posedge wclk);
        check(empty === 1'b1, "backpressure test starts empty");

        begin : fill_block
            integer groups_pushed;
            integer push_waits;
            groups_pushed = 0;
            // Full asserts when DEPTH-1 complete groups occupy the RAM and
            // exactly one slot remains, with no open halfword pending.
            while (groups_pushed < DEPTH-1) begin
                push_waits = 0;
                while (full === 1'b1 && push_waits < 20) begin
                    @(posedge wclk);
                    push_waits = push_waits + 1;
                end
                push(20'd100 + 4*groups_pushed);
                push(20'd101 + 4*groups_pushed);
                groups_pushed = groups_pushed + 1;
            end
            push_waits = 0;
            while (full !== 1'b1 && push_waits < 20) begin
                @(posedge wclk);
                push_waits = push_waits + 1;
            end
        end
        check(full === 1'b1, "full visible when no group slot is free");
        check(half_open === 1'b0, "full has no dangling open half");
        check(empty === 1'b0, "full buffer still holds published words");

        // Once a slot frees, the next first half is admitted and reserves
        // the last slot; its matching second half then closes the group.
        expect_word(20'd100, 20'd101);
        push(20'd100 + 4*(DEPTH-1));
        check(half_open === 1'b1, "first half reserves the freed slot");
        push(20'd101 + 4*(DEPTH-1));
        check(half_open === 1'b0, "closing half completes the last group");

        // Read side paused: output register keeps its old value.
        held = dout;
        repeat (5) @(posedge rclk);
        check(dout === held, "paused output holds published data");

        for (idx = 1; idx < DEPTH; idx = idx + 1)
            expect_word(20'd100 + 4*idx, 20'd101 + 4*idx);

        wait (empty === 1'b1);
        repeat (4) @(posedge wclk);
        check(full === 1'b0, "full clears after groups are drained");

        // Buffer reusable after drain.
        push(20'd200);
        push(20'd201);
        expect_word(20'd200, 20'd201);

        // ----------------------------------------------------------
        // Test 4: independent clocks, random gaps, odd-length stalls.
        // ----------------------------------------------------------
        rand_mode = 1;
        for (idx = 0; idx < 64; idx = idx + 1) begin
            rv = $random & {20{1'b1}};
            gap = $random & 3;
            repeat (gap) @(posedge wclk);
            push(rv);
            if (rand_parity == 0) begin
                rand_first = rv;
                rand_parity = 1;
                check(empty === 1'b1 || drain_head != exp_tail,
                      "lone half never publishes a word");
            end else begin
                exp_mem[exp_tail] = {rand_first, rv};
                exp_tail = exp_tail + 1;
                rand_parity = 0;
            end
        end
        check(rand_parity === 0, "random stream ends on group boundary");
        wait (drain_head == exp_tail);
        rand_mode = 0;

        // Odd half left open, then completed later.
        push(20'h80001);
        check(half_open === 1'b1, "odd half waits for its partner");
        repeat (4) @(posedge wclk);
        check(empty === 1'b1, "waiting half is distinguishable from words");
        push(20'h80002);
        expect_word(20'h80001, 20'h80002);

        repeat (6) @(posedge rclk);
        if (errors == 0)
            $display("PASS: all %0d checks succeeded (WP=%0d RP=%0d)",
                     checks, WP, RP);
        else
            $display("FAIL: %0d of %0d checks failed (WP=%0d RP=%0d)",
                     errors, checks, WP, RP);
        $finish;
    end

    initial begin
        #2_000_000;
        $display("FAIL: simulation watchdog timeout");
        $fatal(1);
    end

endmodule


