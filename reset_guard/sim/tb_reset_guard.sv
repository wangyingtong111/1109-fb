//==============================================================================
// tb_reset_guard.sv
//
// Directed + randomized self-checking testbench for dual_reset_regblock.
//
// Coverage maps directly to the task requirements:
//   P0 identity / power-on reset values
//   P1 normal read/write timing, reset values, fixed tracker capacity
//   P2 channel-A local reset: retention survives, defaults reload, volatile
//      data reports NOT_READY during staged recovery, channel B unaffected
//   P3 a read waiting across reset is finalized TERMINATED/RESET and stays
//      queryable; owner identity is stable; table size does not grow with
//      repeated resets
//   P4 a read completed just before reset keeps its value with an explicit
//      "old epoch / pre-reset sample" provenance; post-reset data is new
//   P5 adjacent/overlapping resets of the two channels preserve the
//      neighbour's records and retention state
//   P6 randomized reset-vs-request races: every accepted read ends in a
//      reachable DONE or TERMINATED record (nothing vanishes)
//   P7 repeated owner/record views are stable; first post-recovery response
//      latency stays within the baseline + 1 cycle bound
//
// The TB prints RESET_GUARD_TEST_PASS / RESET_GUARD_TEST_FAIL markers that the
// Python runner parses.  Run with plusarg "+dump" to write a VCD.
//==============================================================================
`timescale 1ns/1ps

module tb_reset_guard;

    localparam int DATA_W = 32;
    localparam int ADDR_W = 6;
    localparam int ID_W   = 8;
    localparam int SLOT_N = 8;
    localparam int EPOCH_W = 8;
    localparam int INIT_CYC = 40;   // widen the staged-recovery window for deterministic checks
    localparam int SNAP_LAT = 3;

    // Register map (must match reset_guard.sv).
    localparam [ADDR_W-1:0] A_CHAN_ID = 6'h00;
    localparam [ADDR_W-1:0] A_STAT    = 6'h01;
    localparam [ADDR_W-1:0] A_EPOCH   = 6'h02;
    localparam [ADDR_W-1:0] A_CTRL    = 6'h03;
    localparam [ADDR_W-1:0] A_RET0    = 6'h04;
    localparam [ADDR_W-1:0] A_RET1    = 6'h05;
    localparam [ADDR_W-1:0] A_CFG0    = 6'h06;
    localparam [ADDR_W-1:0] A_CFG1    = 6'h07;
    localparam [ADDR_W-1:0] A_SNAP    = 6'h08;
    localparam [ADDR_W-1:0] A_SNAPST  = 6'h09;
    localparam [ADDR_W-1:0] A_QID     = 6'h0A;
    localparam [ADDR_W-1:0] A_SEL     = 6'h0B;
    localparam [ADDR_W-1:0] A_TID     = 6'h0C;
    localparam [ADDR_W-1:0] A_TSTATE  = 6'h0D;
    localparam [ADDR_W-1:0] A_TINFO   = 6'h0E;
    localparam [ADDR_W-1:0] A_TDATA   = 6'h0F;
    localparam [ADDR_W-1:0] A_TACK    = 6'h10;
    localparam [ADDR_W-1:0] A_OWNER   = 6'h11;
    localparam [ADDR_W-1:0] A_TCOUNT  = 6'h12;

    localparam [2:0] ST_FREE=3'd0, ST_PEND=3'd1, ST_DONE=3'd2, ST_TERM=3'd3;
    localparam [1:0] SRC_OTHER=2'd0, SRC_REG=2'd1, SRC_SNAP=2'd2;
    localparam [2:0] RSN_NONE=3'd0, RSN_RESET=3'd1;
    localparam [2:0] RSP_OK=3'd0, RSP_TERM=3'd1, RSP_NOTRDY=3'd2, RSP_BADADDR=3'd3;

    logic clk = 1'b0;
    always #5 clk = ~clk;

    logic por = 1'b1;
    logic rst_a = 1'b0, rst_b = 1'b0;

    // Channel A port
    logic               a_req_valid = 1'b0, a_req_write = 1'b0;
    logic [ADDR_W-1:0]  a_req_addr  = '0;
    logic [DATA_W-1:0]  a_req_wdata = '0;
    logic [ID_W-1:0]    a_req_id    = '0;
    logic               a_req_ready;
    logic               a_rsp_valid;
    logic [ID_W-1:0]    a_rsp_id;
    logic [DATA_W-1:0]  a_rsp_data;
    logic [2:0]         a_rsp_status;
    logic [DATA_W-1:0]  a_hw_sample = '0;

    // Channel B port
    logic               b_req_valid = 1'b0, b_req_write = 1'b0;
    logic [ADDR_W-1:0]  b_req_addr  = '0;
    logic [DATA_W-1:0]  b_req_wdata = '0;
    logic [ID_W-1:0]    b_req_id    = '0;
    logic               b_req_ready;
    logic               b_rsp_valid;
    logic [ID_W-1:0]    b_rsp_id;
    logic [DATA_W-1:0]  b_rsp_data;
    logic [2:0]         b_rsp_status;
    logic [DATA_W-1:0]  b_hw_sample = '0;

    dual_reset_regblock #(
        .DATA_W(DATA_W), .ADDR_W(ADDR_W), .ID_W(ID_W),
        .SLOT_N(SLOT_N), .EPOCH_W(EPOCH_W),
        .INIT_CYC(INIT_CYC), .SNAP_LAT(SNAP_LAT)
    ) dut (
        .clk(clk), .por(por), .rst_a(rst_a), .rst_b(rst_b),
        .a_req_valid(a_req_valid), .a_req_ready(a_req_ready),
        .a_req_write(a_req_write), .a_req_addr(a_req_addr),
        .a_req_wdata(a_req_wdata), .a_req_id(a_req_id),
        .a_rsp_valid(a_rsp_valid), .a_rsp_id(a_rsp_id),
        .a_rsp_data(a_rsp_data), .a_rsp_status(a_rsp_status),
        .a_hw_sample(a_hw_sample),
        .b_req_valid(b_req_valid), .b_req_ready(b_req_ready),
        .b_req_write(b_req_write), .b_req_addr(b_req_addr),
        .b_req_wdata(b_req_wdata), .b_req_id(b_req_id),
        .b_rsp_valid(b_rsp_valid), .b_rsp_id(b_rsp_id),
        .b_rsp_data(b_rsp_data), .b_rsp_status(b_rsp_status),
        .b_hw_sample(b_hw_sample)
    );

    longint unsigned cyc = 0;
    always @(posedge clk) cyc++;

    int unsigned checks = 0;
    int unsigned errors = 0;
    int unsigned a_rst_pulses = 0;
    int unsigned b_rst_pulses = 0;

    // Per-port handshake/response monitors (blocking counters sampled after #1).
    int unsigned a_acc_cnt = 0, a_rsp_cnt = 0;
    int unsigned b_acc_cnt = 0, b_rsp_cnt = 0;
    logic [ID_W-1:0]   a_last_rid;
    logic [DATA_W-1:0] a_last_data;
    logic [2:0]        a_last_stat;
    logic [ID_W-1:0]   b_last_rid;
    logic [DATA_W-1:0] b_last_data;
    logic [2:0]        b_last_stat;

    always @(posedge clk) begin
        if (a_req_valid && a_req_ready) a_acc_cnt++;
        if (a_rsp_valid) begin
            a_rsp_cnt++; a_last_rid = a_rsp_id;
            a_last_data = a_rsp_data; a_last_stat = a_rsp_status;
        end
        if (b_req_valid && b_req_ready) b_acc_cnt++;
        if (b_rsp_valid) begin
            b_rsp_cnt++; b_last_rid = b_rsp_id;
            b_last_data = b_rsp_data; b_last_stat = b_rsp_status;
        end
    end

    task automatic check(input bit cond, input string msg);
        checks++;
        if (!cond) begin
            errors++;
            $display("FAIL @%0t: %s", $time, msg);
        end
    endtask

    task automatic check_eq32(input [DATA_W-1:0] got, input [DATA_W-1:0] exp, input string msg);
        checks++;
        if (got !== exp) begin
            errors++;
            $display("FAIL @%0t: %s: got=0x%8h expected=0x%8h", $time, msg, got, exp);
        end
    endtask

    // Deterministic portable LCG for randomized race trials (seed via +seed=N).
    int unsigned rng_state = 32'h1234_5678;
    function automatic int rng_next;
        begin
            rng_state = rng_state * 32'd1664525 + 32'd1013904223;
            rng_next  = int'(rng_state[31:0]);
        end
    endfunction
    function automatic int rng_range(input int lo, input int hi);
        int span;
        begin
            span = hi - lo + 1;
            rng_range = lo + (rng_next() % span);
        end
    endfunction

    //----------------------------------------------------------------------
    // Channel A drivers
    //----------------------------------------------------------------------
    task automatic a_xact(
        input  bit            is_write,
        input  [ADDR_W-1:0]   addr,
        input  [DATA_W-1:0]   wdata,
        input  [ID_W-1:0]     id,
        input  int            rsp_to,
        output bit            got,
        output [DATA_W-1:0]   rdata,
        output [2:0]          rstat,
        output [ID_W-1:0]     rid,
        output int            lat
    );
        int ac0, rc0, w;
        got = 1'b0; rdata = '0; rstat = RSP_OK; rid = '0; lat = -1;
        ac0 = a_acc_cnt; rc0 = a_rsp_cnt;
        @(posedge clk); #1;
        a_req_valid = 1'b1;
        a_req_write = is_write;
        a_req_addr  = addr;
        a_req_wdata = wdata;
        a_req_id    = id;
        w = 0;
        while (a_acc_cnt == ac0) begin
            @(posedge clk); #1; w++;
            if (w > 250) begin
                errors++;
                $display("FAIL @%0t: A accept timeout id=%0d addr=0x%02h ready=%b",
                         $time, id, addr, a_req_ready);
                a_req_valid = 1'b0;
                return;
            end
        end
        a_req_valid = 1'b0;
        w = 0;
        while (a_rsp_cnt == rc0) begin
            @(posedge clk); #1; w++;
            if (w > rsp_to) begin lat = w; return; end
        end
        got = 1'b1; lat = w;
        rdata = a_last_data; rstat = a_last_stat; rid = a_last_rid;
    endtask

    task automatic a_read(input [ID_W-1:0] id, input [ADDR_W-1:0] addr,
                         output [DATA_W-1:0] d, output [2:0] st,
                         output [ID_W-1:0] rid, output int lat);
        bit got;
        a_xact(1'b0, addr, '0, id, 200, got, d, st, rid, lat);
        check(got, $sformatf("A read id=%0d addr=0x%02h got response", id, addr));
    endtask

    task automatic a_write(input [ID_W-1:0] id, input [ADDR_W-1:0] addr,
                           input [DATA_W-1:0] wd);
        bit got; logic [DATA_W-1:0] d; logic [2:0] st;
        logic [ID_W-1:0] rid; int lat;
        a_xact(1'b1, addr, wd, id, 200, got, d, st, rid, lat);
        check(got, $sformatf("A write id=%0d addr=0x%02h got response", id, addr));
    endtask

    task automatic a_ack(input [ID_W-1:0] id);
        a_write(8'hEE, A_TACK, {{(DATA_W-ID_W){1'b0}}, id});
    endtask

    task automatic rst_a_pulse(input int cycles);
        a_rst_pulses++;
        @(posedge clk); #1;
        rst_a = 1'b1;
        repeat (cycles) @(posedge clk);
        @(posedge clk); #1;
        rst_a = 1'b0;
    endtask

    task automatic a_wait_data_valid(input int maxiter, output bit ok);
        logic [DATA_W-1:0] d; logic [2:0] st; logic [ID_W-1:0] rid; int lat;
        int i;
        ok = 1'b0;
        for (i = 0; i < maxiter; i++) begin
            a_read(8'hD0, A_STAT, d, st, rid, lat);
            a_ack(8'hD0);
            if (d[3]) begin ok = 1'b1; return; end
        end
    endtask

    // Query a tracker record by transaction id and decode its fields.
    task automatic a_query(input [ID_W-1:0] tid,
                           output bit qfound, output [2:0] st, output [2:0] rs,
                           output [2:0] rsn, output [1:0] src, output bit old,
                           output [DATA_W-1:0] d);
        logic [DATA_W-1:0] rd; logic [2:0] stt; logic [ID_W-1:0] rid; int lat;
        a_write(8'hE0, A_QID, {{(DATA_W-ID_W){1'b0}}, tid});
        a_read(8'hF4, A_STAT, rd, stt, rid, lat); a_ack(8'hF4);
        qfound = rd[7];
        a_read(8'hF0, A_TSTATE, rd, stt, rid, lat); a_ack(8'hF0);
        rs = rd[5:3]; st = rd[2:0];
        a_read(8'hF1, A_TINFO, rd, stt, rid, lat); a_ack(8'hF1);
        rsn = rd[11:9]; src = rd[13:12]; old = rd[14];
        a_read(8'hF2, A_TDATA, rd, stt, rid, lat); a_ack(8'hF2);
        d = rd;
        a_read(8'hF3, A_TID, rd, stt, rid, lat); a_ack(8'hF3);
        check(rd[ID_W-1:0] == tid,
              $sformatf("A query id=0x%02h TID matches (got 0x%02h)", tid, rd[ID_W-1:0]));
    endtask

    //----------------------------------------------------------------------
    // Channel B drivers (mirror of A)
    //----------------------------------------------------------------------
    task automatic b_xact(
        input  bit            is_write,
        input  [ADDR_W-1:0]   addr,
        input  [DATA_W-1:0]   wdata,
        input  [ID_W-1:0]     id,
        input  int            rsp_to,
        output bit            got,
        output [DATA_W-1:0]   rdata,
        output [2:0]          rstat,
        output [ID_W-1:0]     rid,
        output int            lat
    );
        int bc0, br0, w;
        got = 1'b0; rdata = '0; rstat = RSP_OK; rid = '0; lat = -1;
        bc0 = b_acc_cnt; br0 = b_rsp_cnt;
        @(posedge clk); #1;
        b_req_valid = 1'b1;
        b_req_write = is_write;
        b_req_addr  = addr;
        b_req_wdata = wdata;
        b_req_id    = id;
        w = 0;
        while (b_acc_cnt == bc0) begin
            @(posedge clk); #1; w++;
            if (w > 250) begin
                errors++;
                $display("FAIL @%0t: B accept timeout id=%0d addr=0x%02h ready=%b",
                         $time, id, addr, b_req_ready);
                b_req_valid = 1'b0;
                return;
            end
        end
        b_req_valid = 1'b0;
        w = 0;
        while (b_rsp_cnt == br0) begin
            @(posedge clk); #1; w++;
            if (w > rsp_to) begin lat = w; return; end
        end
        got = 1'b1; lat = w;
        rdata = b_last_data; rstat = b_last_stat; rid = b_last_rid;
    endtask

    task automatic b_read(input [ID_W-1:0] id, input [ADDR_W-1:0] addr,
                         output [DATA_W-1:0] d, output [2:0] st,
                         output [ID_W-1:0] rid, output int lat);
        bit got;
        b_xact(1'b0, addr, '0, id, 200, got, d, st, rid, lat);
        check(got, $sformatf("B read id=%0d addr=0x%02h got response", id, addr));
    endtask

    task automatic b_write(input [ID_W-1:0] id, input [ADDR_W-1:0] addr,
                           input [DATA_W-1:0] wd);
        bit got; logic [DATA_W-1:0] d; logic [2:0] st;
        logic [ID_W-1:0] rid; int lat;
        b_xact(1'b1, addr, wd, id, 200, got, d, st, rid, lat);
        check(got, $sformatf("B write id=%0d addr=0x%02h got response", id, addr));
    endtask

    task automatic b_ack(input [ID_W-1:0] id);
        b_write(8'hEE, A_TACK, {{(DATA_W-ID_W){1'b0}}, id}); // B map uses same offsets
    endtask

    task automatic rst_b_pulse(input int cycles);
        b_rst_pulses++;
        @(posedge clk); #1;
        rst_b = 1'b1;
        repeat (cycles) @(posedge clk);
        @(posedge clk); #1;
        rst_b = 1'b0;
    endtask

    task automatic b_wait_data_valid(input int maxiter, output bit ok);
        logic [DATA_W-1:0] d; logic [2:0] st; logic [ID_W-1:0] rid; int lat;
        int i;
        ok = 1'b0;
        for (i = 0; i < maxiter; i++) begin
            b_read(8'hD0, A_STAT, d, st, rid, lat);
            b_ack(8'hD0);
            if (d[3]) begin ok = 1'b1; return; end
        end
    endtask

    task automatic b_query(input [ID_W-1:0] tid,
                           output bit qfound, output [2:0] st, output [2:0] rs,
                           output [2:0] rsn, output [1:0] src, output bit old,
                           output [DATA_W-1:0] d);
        logic [DATA_W-1:0] rd; logic [2:0] stt; logic [ID_W-1:0] rid; int lat;
        b_write(8'hE0, A_QID, {{(DATA_W-ID_W){1'b0}}, tid});
        b_read(8'hF4, A_STAT, rd, stt, rid, lat); b_ack(8'hF4);
        qfound = rd[7];
        b_read(8'hF0, A_TSTATE, rd, stt, rid, lat); b_ack(8'hF0);
        rs = rd[5:3]; st = rd[2:0];
        b_read(8'hF1, A_TINFO, rd, stt, rid, lat); b_ack(8'hF1);
        rsn = rd[11:9]; src = rd[13:12]; old = rd[14];
        b_read(8'hF2, A_TDATA, rd, stt, rid, lat); b_ack(8'hF2);
        d = rd;
        b_read(8'hF3, A_TID, rd, stt, rid, lat); b_ack(8'hF3);
        check(rd[ID_W-1:0] == tid,
              $sformatf("B query id=0x%02h TID matches (got 0x%02h)", tid, rd[ID_W-1:0]));
    endtask

    // Background B traffic used while A is reset.
    bit b_bg_done = 1'b0;
    int b_bg_lat_bad = 0;
    task automatic b_bg_task(input int n);
        logic [DATA_W-1:0] d; logic [2:0] st; logic [ID_W-1:0] rid; int lat;
        int i;
        b_bg_done = 1'b0;
        for (i = 0; i < n; i++) begin
            b_read(8'h90, (i & 1) ? A_EPOCH : A_STAT, d, st, rid, lat);
            b_ack(8'h90);
            if (lat != 2) b_bg_lat_bad++;
        end
        b_bg_done = 1'b1;
    endtask

    // Randomized reset-vs-request race for one channel.
    task automatic race_trial_a(input [ID_W-1:0] id, input int trial);
        bit got; logic [DATA_W-1:0] rd; logic [2:0] rs; logic [ID_W-1:0] rid; int lat;
        bit qf, old; logic [2:0] qst, qrs, qrsn; logic [1:0] qsrc; logic [DATA_W-1:0] qd;
        int kind, dly, len;
        kind = rng_range(0, 3);
        dly  = rng_range(0, 5);
        len  = rng_range(1, 3);
        fork
            a_xact(1'b0,
                   (kind == 0) ? A_STAT : (kind == 1) ? A_CFG0 :
                   (kind == 2) ? A_RET0 : A_SNAP,
                   '0, id, 45, got, rd, rs, rid, lat);
            begin
                repeat (dly) @(posedge clk);
                rst_a_pulse(len);
            end
        join
        begin
            bit ok;
            a_wait_data_valid(60, ok);
            a_query(id, qf, qst, qrs, qrsn, qsrc, old, qd);
            check(qf, $sformatf("raceA trial %0d id=0x%02h record reachable", trial, id));
            check((qst == ST_DONE) || (qst == ST_TERM),
                  $sformatf("raceA trial %0d id=0x%02h terminal state (st=%0d)", trial, id, qst));
            if (qst == ST_TERM)
                check(qrsn == RSN_RESET,
                      $sformatf("raceA trial %0d id=0x%02h termination reason RESET", trial, id));
            a_ack(id);
        end
    endtask

    task automatic race_trial_b(input [ID_W-1:0] id, input int trial);
        bit got; logic [DATA_W-1:0] rd; logic [2:0] rs; logic [ID_W-1:0] rid; int lat;
        bit qf, old; logic [2:0] qst, qrs, qrsn; logic [1:0] qsrc; logic [DATA_W-1:0] qd;
        int kind, dly, len;
        kind = rng_range(0, 3);
        dly  = rng_range(0, 5);
        len  = rng_range(1, 3);
        fork
            b_xact(1'b0,
                   (kind == 0) ? A_STAT : (kind == 1) ? A_CFG0 :
                   (kind == 2) ? A_RET0 : A_SNAP,
                   '0, id, 45, got, rd, rs, rid, lat);
            begin
                repeat (dly) @(posedge clk);
                rst_b_pulse(len);
            end
        join
        begin
            bit ok;
            b_wait_data_valid(60, ok);
            b_query(id, qf, qst, qrs, qrsn, qsrc, old, qd);
            check(qf, $sformatf("raceB trial %0d id=0x%02h record reachable", trial, id));
            check((qst == ST_DONE) || (qst == ST_TERM),
                  $sformatf("raceB trial %0d id=0x%02h terminal state (st=%0d)", trial, id, qst));
            if (qst == ST_TERM)
                check(qrsn == RSN_RESET,
                      $sformatf("raceB trial %0d id=0x%02h termination reason RESET", trial, id));
            b_ack(id);
        end
    endtask

    // Watchdog.
    initial begin
        #(5_000_000);
        $display("RESET_GUARD_TEST_TIMEOUT at %0t", $time);
        $finish(1);
    end

    initial begin
        if ($test$plusargs("dump")) begin
            $dumpfile("tb_reset_guard.vcd");
            $dumpvars(0, tb_reset_guard);
        end
        begin
            int seed;
            if ($value$plusargs("seed=%d", seed)) begin
                $display("TB_SEED=%0d", seed);
                rng_state = (seed == 0) ? 32'h1234_5678 : seed[31:0];
            end
        end

        //------------------------------------------------------------------
        // P0: power-on reset and identity / default values
        //------------------------------------------------------------------
        repeat (6) @(posedge clk); #1;
        por = 1'b0;
        begin : p0
            bit okA, okB;
            logic [DATA_W-1:0] d; logic [2:0] st; logic [ID_W-1:0] rid; int lat;
            a_wait_data_valid(80, okA);
            b_wait_data_valid(80, okB);
            check(okA && okB, "P0 both channels reach data_valid after POR init");

            a_read(8'h01, A_CHAN_ID, d, st, rid, lat); a_ack(8'h01);
            check_eq32(d, 32'h4142_5247, "P0 A channel tag");
            b_read(8'h02, A_CHAN_ID, d, st, rid, lat); b_ack(8'h02);
            check_eq32(d, 32'h4242_5247, "P0 B channel tag");

            a_read(8'h03, A_EPOCH, d, st, rid, lat); a_ack(8'h03);
            check_eq32(d, 32'h0000_0000, "P0 A epoch zero");
            b_read(8'h04, A_EPOCH, d, st, rid, lat); b_ack(8'h04);
            check_eq32(d, 32'h0000_0000, "P0 B epoch zero");

            a_read(8'h05, A_CFG0, d, st, rid, lat); a_ack(8'h05);
            check_eq32(d, 32'h0000_00A5, "P0 A CFG0 reset default");
            a_read(8'h06, A_CFG1, d, st, rid, lat); a_ack(8'h06);
            check_eq32(d, 32'h0000_5A5A, "P0 A CFG1 reset default");
            a_read(8'h07, A_RET0, d, st, rid, lat); a_ack(8'h07);
            check_eq32(d, 32'hA0A0_0001, "P0 A RET0 power-on default");
            a_read(8'h08, A_RET1, d, st, rid, lat); a_ack(8'h08);
            check_eq32(d, 32'hA0A0_0002, "P0 A RET1 power-on default");
            b_read(8'h09, A_RET0, d, st, rid, lat); b_ack(8'h09);
            check_eq32(d, 32'hB0B0_0001, "P0 B RET0 power-on default");
            b_read(8'h0A, A_RET1, d, st, rid, lat); b_ack(8'h0A);
            check_eq32(d, 32'hB0B0_0002, "P0 B RET1 power-on default");
        end

        //------------------------------------------------------------------
        // P1: normal R/W timing and fixed-capacity tracker
        //------------------------------------------------------------------
        begin : p1
            logic [DATA_W-1:0] d; logic [2:0] st; logic [ID_W-1:0] rid; int lat;
            int i;
            a_write(8'h10, A_CFG0, 32'h1111_2222);
            a_read(8'h11, A_CFG0, d, st, rid, lat); a_ack(8'h11);
            check_eq32(d, 32'h1111_2222, "P1 A CFG0 write/read");
            check(lat == 2, $sformatf("P1 normal read latency=2 (got %0d)", lat));
            a_write(8'h12, A_CFG1, 32'h3333_4444);
            a_read(8'h13, A_CFG1, d, st, rid, lat); a_ack(8'h13);
            check_eq32(d, 32'h3333_4444, "P1 A CFG1 write/read");
            a_write(8'h14, A_RET0, 32'hAAAA_AAAA);
            a_write(8'h15, A_RET1, 32'hBBBB_BBBB);
            a_read(8'h16, A_RET0, d, st, rid, lat); a_ack(8'h16);
            check_eq32(d, 32'hAAAA_AAAA, "P1 A RET0 write/read");
            a_read(8'h17, A_RET1, d, st, rid, lat); a_ack(8'h17);
            check_eq32(d, 32'hBBBB_BBBB, "P1 A RET1 write/read");

            // Eight un-acked reads fill the SLOT_N table; each keeps baseline latency.
            for (i = 0; i < SLOT_N; i++) begin
                a_read(8'h20 + i[7:0], A_CHAN_ID, d, st, rid, lat);
                check(lat == 2, $sformatf("P1 fill read %0d latency=2 (got %0d)", i, lat));
                check(st == RSP_OK, $sformatf("P1 fill read %0d status OK", i));
            end
            // Table full: a 9th read must be back-pressured (ready low), not lost.
            begin
                int ac_before;
                ac_before = a_acc_cnt;
                @(posedge clk); #1;
                a_req_valid = 1'b1; a_req_write = 1'b0; a_req_addr = A_CHAN_ID;
                a_req_id = 8'h28; a_req_wdata = '0;
                repeat (6) @(posedge clk); #1;
                check(a_req_ready === 1'b0, "P1 ready low when tracker table full");
                check(a_acc_cnt == ac_before, "P1 full-table request not accepted");
                a_req_valid = 1'b0;
            end
            for (i = 0; i < SLOT_N; i++) a_ack(8'h20 + i[7:0]);
            begin
                bit ok;
                a_read(8'hD1, A_TCOUNT, d, st, rid, lat); a_ack(8'hD1);
                // The TCOUNT read itself occupies one tracker record, so the
                // reported count is 1 while the table was otherwise empty.
                check_eq32(d, 32'h0000_0001, "P1 table drained after ACKs (self-record counted)");
            end
            a_read(8'h28, A_CHAN_ID, d, st, rid, lat); a_ack(8'h28);
            check(st == RSP_OK && d == 32'h4142_5247, "P1 read accepted after reclaim");
            check(lat == 2, $sformatf("P1 post-drain read latency=2 (got %0d)", lat));
            a_ack(8'h28);
        end

        //------------------------------------------------------------------
        // P2: A local reset - retention / defaults / NOT_READY / B isolation
        //------------------------------------------------------------------
        begin : p2
            logic [DATA_W-1:0] d; logic [2:0] st; logic [ID_W-1:0] rid; int lat;
            bit okA;
            a_hw_sample = 32'h0000_0000;
            fork b_bg_task(40); join_none
            rst_a_pulse(3);
            // First access lands inside the widened INIT window: the volatile
            // snapshot must explicitly report NOT_READY rather than a stale value.
            a_read(8'h43, A_SNAP, d, st, rid, lat); a_ack(8'h43);
            check(st == RSP_NOTRDY, $sformatf("P2 volatile snapshot NOT_READY during init (st=%0d)", st));
            check(d === '0, "P2 NOT_READY payload is zero (no stale value)");
            // During the same recovery window the interface and retention are up.
            a_read(8'h40, A_RET0, d, st, rid, lat); a_ack(8'h40);
            check_eq32(d, 32'hAAAA_AAAA, "P2 A RET0 retained across local reset");
            a_read(8'h41, A_RET1, d, st, rid, lat); a_ack(8'h41);
            check_eq32(d, 32'hBBBB_BBBB, "P2 A RET1 retained across local reset");
            a_read(8'h42, A_CFG0, d, st, rid, lat); a_ack(8'h42);
            check_eq32(d, 32'h0000_00A5, "P2 A CFG0 reloaded to default");
            a_wait_data_valid(80, okA);
            check(okA, "P2 A data_valid asserts after staged init");
            a_read(8'h44, A_EPOCH, d, st, rid, lat); a_ack(8'h44);
            check_eq32(d, 32'h0000_0001, "P2 A epoch incremented once");
            a_read(8'h45, A_CFG0, d, st, rid, lat); a_ack(8'h45);
            check_eq32(d, 32'h0000_00A5, "P2 A CFG0 stays default after init");

            wait (b_bg_done == 1'b1);
            check(b_bg_lat_bad == 0, $sformatf("P2 B background reads kept baseline latency (bad=%0d)", b_bg_lat_bad));
            b_read(8'h46, A_EPOCH, d, st, rid, lat); b_ack(8'h46);
            check_eq32(d, 32'h0000_0000, "P2 B epoch untouched by A reset");
            b_read(8'h47, A_STAT, d, st, rid, lat); b_ack(8'h47);
            check(d[3] === 1'b1, "P2 B data_valid remained high during A reset");
            b_read(8'h48, A_RET0, d, st, rid, lat); b_ack(8'h48);
            check_eq32(d, 32'hB0B0_0001, "P2 B retention untouched by A reset");
            b_read(8'h49, A_CHAN_ID, d, st, rid, lat); b_ack(8'h49);
            check(lat == 2, $sformatf("P2 B read during/after A reset latency=2 (got %0d)", lat));
        end

        //------------------------------------------------------------------
        // P3: waiting read killed by reset -> explicit TERMINATED + stable owner
        //------------------------------------------------------------------
        // P3 deterministic issue -> reset mid-wait -> termination record
        begin : p3b
            bit got; logic [DATA_W-1:0] rd; logic [2:0] rs; logic [ID_W-1:0] rid; int lat;
            bit qf, old; logic [2:0] qst, qrs, qrsn; logic [1:0] qsrc; logic [DATA_W-1:0] qd;
            logic [DATA_W-1:0] cnt_before, cnt_after;
            int i;
            // Drive and accept the snapshot request, then reset inside its wait.
            begin
                int ac0;
                ac0 = a_acc_cnt;
                @(posedge clk); #1;
                a_req_valid = 1'b1; a_req_write = 1'b0; a_req_addr = A_SNAP;
                a_req_wdata = '0; a_req_id = 8'h50;
                while (a_acc_cnt == ac0) begin @(posedge clk); #1; end
                a_req_valid = 1'b0;
            end
            repeat (1) @(posedge clk); #1;
            rst_a = 1'b1;
            repeat (2) @(posedge clk);
            @(posedge clk); #1; rst_a = 1'b0;
            a_rst_pulses++;
            // The live response must be aborted.
            begin
                int rc0, w;
                rc0 = a_rsp_cnt; w = 0;
                while (a_rsp_cnt == rc0 && w < 60) begin @(posedge clk); #1; w++; end
                check(a_rsp_cnt == rc0, "P3 straddling read has no live response after reset");
            end
            begin bit ok; a_wait_data_valid(80, ok); check(ok, "P3 A recovers data_valid"); end
            a_query(8'h50, qf, qst, qrs, qrsn, qsrc, old, qd);
            check(qf, "P3 terminated read record reachable by id");
            check(qst == ST_TERM, $sformatf("P3 state TERMINATED (got %0d)", qst));
            check(qrsn == RSN_RESET, "P3 reason RESET");
            check(qrs == RSP_TERM, "P3 record status TERMINATED");
            // Stable latched ownership across repeated views and the reset.
            a_read(8'h51, A_OWNER, rd, rs, rid, lat); a_ack(8'h51);
            check_eq32(rd[ID_W-1:0], 32'h0000_0050, "P3 owner anchor = waiting id (view 1)");
            a_read(8'h52, A_OWNER, rd, rs, rid, lat); a_ack(8'h52);
            check_eq32(rd[ID_W-1:0], 32'h0000_0050, "P3 owner anchor stable on repeated view");
            // Table size must not grow across many consecutive resets.
            a_read(8'h53, A_TCOUNT, cnt_before, rs, rid, lat); a_ack(8'h53);
            for (i = 0; i < 10; i++) rst_a_pulse(2);
            begin bit ok; a_wait_data_valid(120, ok); check(ok, "P3 A recovers after reset burst"); end
            a_read(8'h54, A_TCOUNT, cnt_after, rs, rid, lat); a_ack(8'h54);
            check_eq32(cnt_after, cnt_before,
                       $sformatf("P3 record count stable across 10 resets (before=%0d after=%0d)",
                                 cnt_before, cnt_after));
            a_read(8'h55, A_EPOCH, rd, rs, rid, lat); a_ack(8'h55);
            check_eq32(rd, a_rst_pulses[EPOCH_W-1:0], "P3 epoch tracks reset pulses");
            // The terminated 0x50 record is still there after the burst.
            a_query(8'h50, qf, qst, qrs, qrsn, qsrc, old, qd);
            check(qf && qst == ST_TERM, "P3 termination survives further resets");
            a_ack(8'h50);
        end

        //------------------------------------------------------------------
        // P4: completed old result with provenance vs post-reset default
        //------------------------------------------------------------------
        begin : p4
            logic [DATA_W-1:0] d; logic [2:0] st; logic [ID_W-1:0] rid; int lat;
            bit qf, old; logic [2:0] qst, qrs, qrsn; logic [1:0] qsrc; logic [DATA_W-1:0] qd;
            bit ok;
            a_wait_data_valid(80, ok);
            a_hw_sample = 32'hC0FF_EE01; // OLD pre-reset sampled value
            a_read(8'h60, A_SNAP, d, st, rid, lat);
            check(st == RSP_OK && d == 32'hC0FF_EE01, "P4 old snapshot result delivered");
            check(lat == 4, $sformatf("P4 steady snap latency=4 (got %0d)", lat));
            a_write(8'h62, A_CFG0, 32'hCAFE_0000);
            a_read(8'h63, A_CFG0, d, st, rid, lat);
            check_eq32(d, 32'hCAFE_0000, "P4 CFG0 programmed before reset");
            a_hw_sample = 32'h1234_5678; // NEW post-reset sampled value
            rst_a_pulse(2);
            a_wait_data_valid(80, ok);
            // Old snapshot record: value + old-epoch + snap source.
            a_query(8'h60, qf, qst, qrs, qrsn, qsrc, old, qd);
            check(qf && qst == ST_DONE, "P4 old snap record DONE");
            check_eq32(qd, 32'hC0FF_EE01, "P4 old record preserves pre-reset sampled value");
            check(old === 1'b1, "P4 old record flagged from previous epoch");
            check(qsrc == SRC_SNAP, "P4 old record source = sampled data");
            check(qrsn == RSN_NONE && qrs == RSP_OK, "P4 old record has no termination");
            // Old register record likewise retains the pre-reset SW value.
            a_query(8'h63, qf, qst, qrs, qrsn, qsrc, old, qd);
            check(qf && qst == ST_DONE && old === 1'b1 && qsrc == SRC_REG,
                  "P4 old CFG record flagged old/register");
            check_eq32(qd, 32'hCAFE_0000, "P4 old CFG record preserves pre-reset value");
            // Live register now shows the reset default, not the old value.
            a_read(8'h64, A_CFG0, d, st, rid, lat); a_ack(8'h64);
            check_eq32(d, 32'h0000_00A5, "P4 live CFG0 is reset default after recovery");
            // New snapshot in the current epoch is tagged new.
            a_read(8'h61, A_SNAP, d, st, rid, lat);
            check(st == RSP_OK && d == 32'h1234_5678, "P4 new snapshot returns new value");
            a_query(8'h61, qf, qst, qrs, qrsn, qsrc, old, qd);
            check(qf && qst == ST_DONE && old === 1'b0 && qsrc == SRC_SNAP,
                  "P4 new record flagged current epoch/snap");
            check_eq32(qd, 32'h1234_5678, "P4 new record data");
            a_ack(8'h60); a_ack(8'h63); a_ack(8'h61);
        end

        //------------------------------------------------------------------
        // P5: adjacent resets of A and B keep the neighbour alive
        //------------------------------------------------------------------
        begin : p5
            logic [DATA_W-1:0] d; logic [2:0] st; logic [ID_W-1:0] rid; int lat;
            bit qf, old, okA, okB; logic [2:0] qst, qrs, qrsn; logic [1:0] qsrc;
            logic [DATA_W-1:0] qd;
            b_hw_sample = 32'hBEEF_0002;
            b_read(8'hB0, A_SNAP, d, st, rid, lat);
            check(st == RSP_OK && d == 32'hBEEF_0002, "P5 B pre-reset snapshot");
            b_write(8'hB2, A_RET0, 32'hBAAA_AAAA);
            a_hw_sample = 32'hA0A0_0003;
            a_read(8'hA0, A_SNAP, d, st, rid, lat);
            check(st == RSP_OK && d == 32'hA0A0_0003, "P5 A pre-reset snapshot");
            // Staggered/overlapping local reset pulses on both channels.
            fork
                rst_a_pulse(3);
                begin repeat (2) @(posedge clk); #1; rst_b_pulse(3); end
            join
            a_wait_data_valid(80, okA);
            b_wait_data_valid(80, okB);
            check(okA && okB, "P5 both channels recover after adjacent resets");
            b_query(8'hB0, qf, qst, qrs, qrsn, qsrc, old, qd);
            check(qf && qst == ST_DONE && old === 1'b1, "P5 B old record survives adjacent A/B resets");
            check_eq32(qd, 32'hBEEF_0002, "P5 B old data intact");
            b_read(8'hB3, A_RET0, d, st, rid, lat); b_ack(8'hB3);
            check_eq32(d, 32'hBAAA_AAAA, "P5 B retention survives its own local reset");
            b_hw_sample = 32'hBEEF_0009;
            b_read(8'hB1, A_SNAP, d, st, rid, lat);
            check(st == RSP_OK && d == 32'hBEEF_0009 && lat == 4, "P5 B new snap timing/value");
            b_query(8'hB1, qf, qst, qrs, qrsn, qsrc, old, qd);
            check(qf && old === 1'b0 && qst == ST_DONE, "P5 B new record current epoch");
            a_query(8'hA0, qf, qst, qrs, qrsn, qsrc, old, qd);
            check(qf && qst == ST_DONE && old === 1'b1, "P5 A old record survives");
            check_eq32(qd, 32'hA0A0_0003, "P5 A old data intact");
            a_read(8'hA3, A_RET0, d, st, rid, lat); a_ack(8'hA3);
            check_eq32(d, 32'hAAAA_AAAA, "P5 A retention intact through burst of resets");
            a_read(8'hA4, A_CHAN_ID, d, st, rid, lat); a_ack(8'hA4);
            check(lat == 2, "P5 A normal latency after adjacent resets");
            b_read(8'hB4, A_CHAN_ID, d, st, rid, lat); b_ack(8'hB4);
            check(lat == 2, "P5 B normal latency after adjacent resets");
            a_ack(8'hA0); b_ack(8'hB0); b_ack(8'hB1);
        end

        //------------------------------------------------------------------
        // P6: randomized reset races - no accepted read disappears
        //------------------------------------------------------------------
        begin : p6
            int t;
            for (t = 0; t < 40; t++) race_trial_a(8'h40 + t[7:0], t);
            for (t = 0; t < 30; t++) race_trial_b(8'h40 + t[7:0], t);
        end

        //------------------------------------------------------------------
        // P7: repeated-view ownership stability + recovery latency bound
        //------------------------------------------------------------------
        begin : p7
            logic [DATA_W-1:0] d; logic [2:0] st; logic [ID_W-1:0] rid; int lat;
            bit qf, old; logic [2:0] qst, qrs, qrsn; logic [1:0] qsrc;
            logic [DATA_W-1:0] qd1, qd2;
            bit ok;
            int i;
            a_wait_data_valid(80, ok);
            a_hw_sample = 32'h7777_0070;
            a_read(8'h70, A_SNAP, d, st, rid, lat);
            check(d == 32'h7777_0070, "P7 setup waiting-read record");
            rst_a_pulse(2);
            a_wait_data_valid(80, ok);
            for (i = 0; i < 5; i++) begin
                a_read(8'hC0 + i[7:0], A_OWNER, d, st, rid, lat);
                a_ack(8'hC0 + i[7:0]);
                check_eq32(d[ID_W-1:0], 32'h0000_0070,
                           $sformatf("P7 owner stable on repeated view %0d", i));
            end
            a_query(8'h70, qf, qst, qrs, qrsn, qsrc, old, qd1);
            a_query(8'h70, qf, qst, qrs, qrsn, qsrc, old, qd2);
            check(qd1 === qd2 && qst == ST_DONE, "P7 repeated record views identical");
            a_ack(8'h70);

            // First normal response after recovery vs steady-state baseline.
            a_read(8'h80, A_CHAN_ID, d, st, rid, lat);
            check(lat <= 2 + 1, $sformatf("P7 first post-reset normal latency <= base+1 (got %0d)", lat));
            check(lat == 2, $sformatf("P7 first post-reset normal latency at baseline (got %0d)", lat));
            a_ack(8'h80);
            for (i = 0; i < 10; i++) begin
                a_read(8'h81 + i[7:0], A_CHAN_ID, d, st, rid, lat);
                check(lat == 2, $sformatf("P7 steady normal latency %0d=2 (got %0d)", i, lat));
                a_ack(8'h81 + i[7:0]);
            end
            a_hw_sample = 32'h7777_008B;
            a_read(8'h8B, A_SNAP, d, st, rid, lat);
            check(lat == 4, $sformatf("P7 first post-reset snap latency at baseline (got %0d)", lat));
            a_ack(8'h8B);
        end

        //------------------------------------------------------------------
        // Final epoch accounting and report
        //------------------------------------------------------------------
        begin : p_final
            logic [DATA_W-1:0] d; logic [2:0] st; logic [ID_W-1:0] rid; int lat;
            a_read(8'hFE, A_EPOCH, d, st, rid, lat); a_ack(8'hFE);
            check_eq32(d, a_rst_pulses[EPOCH_W-1:0], "FINAL A epoch == reset pulse count");
            b_read(8'hFF, A_EPOCH, d, st, rid, lat); b_ack(8'hFF);
            check_eq32(d, b_rst_pulses[EPOCH_W-1:0], "FINAL B epoch == reset pulse count");
            $display("TB_SUMMARY checks=%0d errors=%0d a_rst=%0d b_rst=%0d",
                     checks, errors, a_rst_pulses, b_rst_pulses);
            if (errors == 0) begin
                $display("RESET_GUARD_TEST_PASS");
                $finish(0);
            end else begin
                $display("RESET_GUARD_TEST_FAIL errors=%0d", errors);
                $finish(1);
            end
        end
    end

endmodule
