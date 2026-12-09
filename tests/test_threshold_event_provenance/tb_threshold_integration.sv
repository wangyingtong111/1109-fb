`timescale 1ns/1ps

module tb_threshold_integration;

    logic clk = 0;
    logic rst = 1;

    logic increment = 0;
    logic tev_ack = 0;
    logic tev_overflow_clear = 0;

    logic s_cpuif_req = 0;
    logic s_cpuif_req_is_wr = 0;
    logic [2:0] s_cpuif_addr = 0;
    logic [31:0] s_cpuif_wr_data = 0;
    logic [31:0] s_cpuif_wr_biten = 0;
    wire s_cpuif_req_stall_wr;
    wire s_cpuif_req_stall_rd;
    wire s_cpuif_rd_ack;
    wire s_cpuif_rd_err;
    wire [31:0] s_cpuif_rd_data;
    wire s_cpuif_wr_ack;
    wire s_cpuif_wr_err;

    wire [3:0] count;
    wire level;

    wire [23:0] tev_head_seq;
    wire [0:0] tev_head_channel;
    wire [1:0] tev_head_kind;
    wire tev_head_lower;
    wire tev_head_enter;
    wire [2:0] tev_head_motion;
    wire tev_head_threshold_up;
    wire tev_head_count_cross;
    wire tev_head_config_relation;
    wire tev_head_wrap;
    wire tev_head_saturate;
    wire [15:0] tev_head_count_version;
    wire [15:0] tev_head_threshold_version;
    wire [3:0] tev_head_count_old;
    wire [3:0] tev_head_count_new;
    wire [3:0] tev_head_threshold_old;
    wire [3:0] tev_head_threshold_new;
    wire [84:0] tev_head_record;
    wire tev_pending;
    wire tev_full;
    wire tev_overflow;
    wire [3:0] tev_occupancy;
    wire [15:0] tev_dropped_count;
    wire [23:0] tev_event_sequence;

    integer errors = 0;
    integer checks = 0;
    integer index;

    always #5 clk = ~clk;

    threshold_integration_adapter dut (
        .clk(clk),
        .rst(rst),
        .increment(increment),
        .s_cpuif_req(s_cpuif_req),
        .s_cpuif_req_is_wr(s_cpuif_req_is_wr),
        .s_cpuif_addr(s_cpuif_addr),
        .s_cpuif_wr_data(s_cpuif_wr_data),
        .s_cpuif_wr_biten(s_cpuif_wr_biten),
        .s_cpuif_req_stall_wr(s_cpuif_req_stall_wr),
        .s_cpuif_req_stall_rd(s_cpuif_req_stall_rd),
        .s_cpuif_rd_ack(s_cpuif_rd_ack),
        .s_cpuif_rd_err(s_cpuif_rd_err),
        .s_cpuif_rd_data(s_cpuif_rd_data),
        .s_cpuif_wr_ack(s_cpuif_wr_ack),
        .s_cpuif_wr_err(s_cpuif_wr_err),
        .count(count),
        .level(level),
        .tev_ack(tev_ack),
        .tev_overflow_clear(tev_overflow_clear),
        .tev_head_seq(tev_head_seq),
        .tev_head_channel(tev_head_channel),
        .tev_head_kind(tev_head_kind),
        .tev_head_lower(tev_head_lower),
        .tev_head_enter(tev_head_enter),
        .tev_head_motion(tev_head_motion),
        .tev_head_threshold_up(tev_head_threshold_up),
        .tev_head_count_cross(tev_head_count_cross),
        .tev_head_config_relation(tev_head_config_relation),
        .tev_head_wrap(tev_head_wrap),
        .tev_head_saturate(tev_head_saturate),
        .tev_head_count_version(tev_head_count_version),
        .tev_head_threshold_version(tev_head_threshold_version),
        .tev_head_count_old(tev_head_count_old),
        .tev_head_count_new(tev_head_count_new),
        .tev_head_threshold_old(tev_head_threshold_old),
        .tev_head_threshold_new(tev_head_threshold_new),
        .tev_head_record(tev_head_record),
        .tev_pending(tev_pending),
        .tev_full(tev_full),
        .tev_overflow(tev_overflow),
        .tev_occupancy(tev_occupancy),
        .tev_dropped_count(tev_dropped_count),
        .tev_event_sequence(tev_event_sequence)
    );

    task automatic check_logical(input string name, input logic actual, input logic expected);
        checks++;
        if (actual !== expected) begin
            errors++;
            $error("FAIL %s: actual=%b expected=%b", name, actual, expected);
        end else begin
            $display("PASS %s", name);
        end
    endtask

    task automatic check_value(input string name, input [31:0] actual, input [31:0] expected);
        checks++;
        if (actual !== expected) begin
            errors++;
            $error("FAIL %s: actual=%0d (0x%h) expected=%0d (0x%h)",
                   name, actual, actual, expected, expected);
        end else begin
            $display("PASS %s=%0d", name, actual);
        end
    endtask

    task automatic write_upper(input [3:0] bound);
        begin
            @(negedge clk);
            s_cpuif_req = 1'b1;
            s_cpuif_req_is_wr = 1'b1;
            s_cpuif_addr = 3'd4;
            s_cpuif_wr_data = {28'b0, bound};
            s_cpuif_wr_biten = 32'h0000_000f;
            @(posedge clk);
            #1;
            s_cpuif_req = 1'b0;
            s_cpuif_req_is_wr = 1'b0;
            s_cpuif_addr = 3'd0;
            s_cpuif_wr_data = 32'b0;
            s_cpuif_wr_biten = 32'b0;
        end
    endtask

    task automatic increment_once;
        begin
            @(negedge clk);
            increment = 1'b1;
            @(posedge clk);
            #1;
            increment = 1'b0;
        end
    endtask

    task automatic ack_once;
        begin
            @(negedge clk);
            tev_ack = 1'b1;
            @(posedge clk);
            #1;
            tev_ack = 1'b0;
        end
    endtask

    initial begin
        repeat (3) @(posedge clk);
        @(negedge clk);
        rst = 1'b0;
        @(posedge clk);
        #1;

        for (index = 0; index < 3; index++) begin
            increment_once();
        end
        check_value("count held at three", count, 3);
        check_logical("baseline upper level low", level, 1'b0);
        check_logical("no provenance event before config", tev_pending, 1'b0);

        // The first acceptance case: count remains 3, software lowers 6 -> 2.
        write_upper(4'd2);
        check_value("config case count", count, 3);
        check_logical("config case monitor level", level, 1'b1);
        check_logical("config case ledger pending", tev_pending, 1'b1);
        check_value("config case seq", tev_head_seq, 0);
        check_value("config case kind", tev_head_kind, 2);
        check_logical("config case enter", tev_head_enter, 1'b1);
        check_logical("config case source config", tev_head_config_relation, 1'b1);
        check_logical("config case source count absent", tev_head_count_cross, 1'b0);
        check_value("config case count snapshot", tev_head_count_old, 3);
        check_value("config case threshold old", tev_head_threshold_old, 6);
        check_value("config case threshold new", tev_head_threshold_new, 2);

        ack_once();
        check_logical("config event acknowledged", tev_pending, 1'b0);

        // Restore threshold to 5; this configuration-only exit is also consumed.
        write_upper(4'd5);
        check_value("restore config seq", tev_head_seq, 1);
        check_value("restore config kind", tev_head_kind, 2);
        check_logical("restore config exits", tev_head_enter, 1'b0);
        ack_once();

        // The second acceptance case: no threshold write; count 4 -> 5 crosses 5.
        increment_once();
        check_value("count to four", count, 4);
        check_logical("count four level low", level, 1'b0);
        check_logical("no event at four", tev_pending, 1'b0);

        increment_once();
        check_value("count to five", count, 5);
        check_logical("count five monitor level", level, 1'b1);
        check_logical("count crossing ledger pending", tev_pending, 1'b1);
        check_value("count case seq", tev_head_seq, 2);
        check_value("count case kind", tev_head_kind, 1);
        check_logical("count case enter", tev_head_enter, 1'b1);
        check_logical("count case source count", tev_head_count_cross, 1'b1);
        check_logical("count case source config absent", tev_head_config_relation, 1'b0);
        check_value("count case old", tev_head_count_old, 4);
        check_value("count case new", tev_head_count_new, 5);
        check_value("count case threshold stable", tev_head_threshold_new, 5);

        // Fill to 15, then wrap 15 -> 0 while acknowledging the waiting seq 2.
        for (index = 0; index < 10; index++) begin
            increment_once();
        end
        check_value("count at fifteen", count, 15);
        check_logical("waiting count event still immutable", tev_head_seq, 2);

        @(negedge clk);
        increment = 1'b1;
        tev_ack = 1'b1;
        @(posedge clk);
        #1;
        increment = 1'b0;
        tev_ack = 1'b0;
        check_value("wrap concurrent ack head seq", tev_head_seq, 3);
        check_value("wrap kind", tev_head_kind, 1);
        check_logical("wrap exits upper region", tev_head_enter, 1'b0);
        check_value("wrap motion", tev_head_motion, 3);
        check_logical("wrap flag", tev_head_wrap, 1'b1);
        check_value("wrap old count", tev_head_count_old, 15);
        check_value("wrap new count", tev_head_count_new, 0);
        check_value("wrap occupancy remains one", tev_occupancy, 1);

        ack_once();
        check_logical("integration queue drained", tev_pending, 1'b0);
        check_logical("integration no overflow", tev_overflow, 1'b0);

        if (errors == 0) begin
            $display("THRESHOLD_INTEGRATION_TEST_PASS checks=%0d", checks);
            $finish(0);
        end else begin
            $error("THRESHOLD_INTEGRATION_TEST_FAIL errors=%0d checks=%0d", errors, checks);
            $finish(1);
        end
    end

    initial begin
        #200000;
        $error("THRESHOLD_INTEGRATION_TIMEOUT");
        $finish(1);
    end
endmodule
