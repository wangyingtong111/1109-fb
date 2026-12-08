`timescale 1ns/1ps

// Directed multi-clock testbench.
//
// Clock ratios:
//   before reset: wclk = 100 MHz, rclk = 62.5 MHz
//   after resume:  wclk = 100 MHz, rclk = 125 MHz, restarted with a 3 ns
//                  phase offset relative to wclk.
//
// The reader is deliberately backpressured while the writer fills the FIFO,
// then the read clock is stopped while six old words are still unread.  The
// acquisition side is reset in that state and a new batch is written before
// the read clock resumes.  Every read is gated by the actual r_rdy/r_en
// handshake; no fixed latency is assumed.

module tb_async_fifo_boundary;
    reg wclk;
    reg rclk;
    reg rclk_run;
    integer rclk_half;
    integer rclk_phase;

    reg w_rst;
    reg [15:0] w_data;
    reg w_en;
    wire w_rdy;

    wire [15:0] r_data;
    wire r_rdy;
    reg r_en;
    wire r_boundary;

    integer errors;
    integer i;
    integer wi;
    integer ri;

    async_fifo_boundary dut (
        .w_clk(wclk),
        .w_rst(w_rst),
        .w_data(w_data),
        .w_en(w_en),
        .w_rdy(w_rdy),
        .r_clk(rclk),
        .r_data(r_data),
        .r_en(r_en),
        .r_rdy(r_rdy),
        .r_boundary(r_boundary)
    );

    initial begin
        wclk = 0;
        forever #5 wclk = ~wclk;
    end

    initial begin
        rclk = 0;
        rclk_run = 1;
        rclk_half = 8;
        rclk_phase = 0;
        forever begin
            if (rclk_run) begin
                #(rclk_half) rclk = 1;
                #(rclk_half) rclk = 0;
            end else begin
                rclk = 0;
                @(posedge rclk_run);
                #(rclk_phase);
            end
        end
    end

    task fail;
        input [255:0] message;
        begin
            $display("FAIL @%0t: %0s", $time, message);
            errors = errors + 1;
            $fatal(1);
        end
    endtask

    task pause_rclk;
        begin
            rclk_run = 0;
            @(negedge rclk);
            @(posedge wclk);
        end
    endtask

    task resume_rclk;
        input integer half;
        input integer phase;
        begin
            rclk_half = half;
            rclk_phase = phase;
            rclk_run = 1;
        end
    endtask

    task write_one;
        input [15:0] data;
        begin
            @(negedge wclk);
            w_data = data;
            w_en = 1;
            while (!w_rdy) begin
                @(negedge wclk);
            end
            @(posedge wclk);
            @(negedge wclk);
            w_en = 0;
        end
    endtask

    task read_one;
        input [15:0] expected;
        begin
            @(negedge rclk);
            while (!r_rdy) begin
                @(negedge rclk);
            end
            if (r_data !== expected) begin
                $display("read mismatch: expected %h got %h at %0t",
                         expected, r_data, $time);
                fail("read data mismatch");
            end
            r_en = 1;
            @(posedge rclk);
            @(negedge rclk);
            r_en = 0;
        end
    endtask

    task wait_for_readable;
        input integer max_edges;
        integer count;
        begin
            count = 0;
            while (!r_rdy && count < max_edges) begin
                @(negedge rclk);
                count = count + 1;
            end
            if (!r_rdy)
                fail("r_rdy did not assert within bounded latency");
            if (r_boundary)
                fail("r_boundary still asserted while readable");
            $display("first new word visible after %0d rclk edges", count);
        end
    endtask

    initial begin
        $dumpfile("async_fifo_boundary.vcd");
        $dumpvars(0, tb_async_fifo_boundary);

        errors = 0;
        w_rst = 1;
        w_data = 0;
        w_en = 0;
        r_en = 0;

        $display("phase 0: power-on reset, wclk=100MHz rclk=62.5MHz");
        repeat (8) @(posedge wclk);
        w_rst = 0;
        repeat (4) @(posedge wclk);

        // Normal capacity: fill exactly eight entries while r_en stays low.
        $display("phase 1: fill to full, reader holds first word");
        for (i = 0; i < 8; i = i + 1) begin
            @(negedge wclk);
            w_data = 16'hA000 + i;
            w_en = 1;
            @(posedge wclk);
            if (!w_rdy)
                fail("write not accepted while filling below capacity");
            @(negedge wclk);
            w_en = 0;
        end
        w_en = 0;
        @(negedge wclk);
        if (w_rdy)
            fail("w_rdy asserted at full capacity");

        repeat (5) @(negedge rclk);
        if (!r_rdy)
            fail("r_rdy not asserted with data in FIFO");
        if (r_data !== 16'hA000)
            fail("head of queue is not first written word");

        // Keep a word unconsumed across several read clocks, then consume two
        // old words and leave six old words with r_en low.
        repeat (8) @(negedge rclk);
        if (!r_rdy || r_data !== 16'hA000)
            fail("held word changed while r_en was low");
        read_one(16'hA000);
        read_one(16'hA001);
        repeat (4) @(negedge rclk);
        if (!r_rdy || r_data !== 16'hA002)
            fail("next old word not held after partial drain");

        // Stop rclk, then reset the acquisition side.  New words are supplied
        // immediately after reset release while rclk is still stopped.
        $display("phase 2: pause rclk, reset with old words pending, write new batch");
        pause_rclk();
        w_rst = 1;
        #1;
        if (!r_boundary)
            fail("r_boundary not asserted asynchronously while rclk stopped");
        if (r_rdy)
            fail("r_rdy asserted while reset boundary is active and rclk stopped");
        repeat (4) @(posedge wclk);
        if (w_rdy)
            fail("w_rdy asserted during acquisition reset");
        w_rst = 0;
        repeat (4) @(posedge wclk);

        // These writes overwrite old entries 0..3.  Old entries 4..7 are still
        // physically present; they must never become valid to the display side.
        for (i = 0; i < 6; i = i + 1) begin
            @(negedge wclk);
            w_data = 16'hB000 + i;
            w_en = 1;
            @(posedge wclk);
            if (!w_rdy)
                fail("new word not accepted after reset release");
            @(negedge wclk);
            w_en = 0;
        end
        w_en = 0;
        if (!r_boundary)
            fail("r_boundary dropped while rclk was still stopped");
        if (r_rdy)
            fail("r_rdy asserted with rclk stopped");

        // Resume with a faster read clock and a different phase relative to wclk.
        // Keep r_en low first: visibility of the first transaction is checked
        // separately from consuming that transaction.
        $display("phase 3: resume rclk faster and 3ns shifted; first new word must win");
        resume_rclk(4, 3);
        repeat (3) @(negedge rclk);
        while (r_boundary) @(negedge rclk);
        wait_for_readable(8);
        if (r_data !== 16'hB000)
            fail("first word after reset is not the first new word");
        r_en = 1;
        @(posedge rclk);
        @(negedge rclk);
        r_en = 0;
        read_one(16'hB001);
        read_one(16'hB002);
        read_one(16'hB003);

        // Leave two new words in the FIFO, apply read backpressure, then let
        // both sides run immediately: writer refills, reader releases r_en.
        $display("phase 4: simultaneous writer refill and reader backpressure release");
        r_en = 0;
        repeat (3) @(negedge rclk);
        if (!r_rdy || r_data !== 16'hB004)
            fail("new word not held under read backpressure");
        read_one(16'hB004);
        read_one(16'hB005);
        repeat (4) @(negedge rclk);
        if (r_rdy)
            fail("old entry beyond the new write pointer became valid");

        fork
            begin
                for (wi = 0; wi < 10; wi = wi + 1) begin
                    write_one(16'hB006 + wi);
                end
            end
            begin
                for (ri = 0; ri < 10; ri = ri + 1) begin
                    read_one(16'hB006 + ri);
                end
            end
        join

        // A final no-reset run proves normal capacity and ordering again.
        $display("phase 5: final no-reset capacity check");
        for (i = 0; i < 8; i = i + 1) begin
            write_one(16'hC000 + i);
        end
        for (i = 0; i < 8; i = i + 1) begin
            read_one(16'hC000 + i);
        end
        @(negedge rclk);
        if (r_rdy)
            fail("FIFO not empty after draining final batch");

        $display("PASS @%0t: reset boundary, full, backpressure, and clock pause verified", $time);
        $finish;
    end

    // The boundary must never coexist with a valid read beat.
    always @(posedge rclk) begin
        if (r_boundary && r_rdy)
            fail("r_rdy asserted while reset boundary is active");
    end

endmodule
