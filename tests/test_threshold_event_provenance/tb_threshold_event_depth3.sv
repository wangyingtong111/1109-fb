`timescale 1ns/1ps

module tb_threshold_event_depth3;

    localparam int CHANNELS = 1;
    localparam int WIDTH = 4;
    localparam int DEPTH = 3;
    localparam int SEQ_WIDTH = 8;
    localparam int VERSION_WIDTH = 8;
    localparam int DROP_WIDTH = 8;
    localparam int CHAN_WIDTH = 1;
    localparam int RECORD_WIDTH =
        SEQ_WIDTH + CHAN_WIDTH + 2 + 1 + 1 + 3 + 1 + 4 +
        2*VERSION_WIDTH + 4*WIDTH;

    logic clk = 0;
    logic rst = 1;
    logic [WIDTH-1:0] count_value;
    logic [WIDTH-1:0] threshold_value;
    logic [WIDTH-1:0] count_next;
    logic [WIDTH-1:0] threshold_next;
    logic count_load;
    logic threshold_load;
    logic count_up;
    logic count_wrap;
    logic count_saturate;
    logic ack;
    logic overflow_clear;

    logic [SEQ_WIDTH-1:0] head_seq;
    logic [CHAN_WIDTH-1:0] head_channel;
    logic [1:0] head_kind;
    logic head_lower;
    logic head_enter;
    logic [2:0] head_motion;
    logic head_threshold_up;
    logic head_count_cross;
    logic head_config_relation;
    logic head_wrap;
    logic head_saturate;
    logic [VERSION_WIDTH-1:0] head_count_version;
    logic [VERSION_WIDTH-1:0] head_threshold_version;
    logic [WIDTH-1:0] head_count_old;
    logic [WIDTH-1:0] head_count_new;
    logic [WIDTH-1:0] head_threshold_old;
    logic [WIDTH-1:0] head_threshold_new;
    logic [RECORD_WIDTH-1:0] head_record;
    logic pending;
    logic full;
    logic overflow;
    logic [$clog2(DEPTH+1)-1:0] occupancy;
    logic [DROP_WIDTH-1:0] dropped_count;
    logic [SEQ_WIDTH-1:0] event_sequence;

    integer errors = 0;
    integer checks = 0;

    always #5 clk = ~clk;

    threshold_event_ledger #(
        .CHANNELS(CHANNELS),
        .WIDTH(WIDTH),
        .DEPTH(DEPTH),
        .SEQ_WIDTH(SEQ_WIDTH),
        .VERSION_WIDTH(VERSION_WIDTH),
        .DROP_WIDTH(DROP_WIDTH),
        .CHAN_WIDTH(CHAN_WIDTH),
        .LOWER_CHANNEL(1'b0)
    ) dut (
        .clk(clk),
        .rst(rst),
        .count_value(count_value),
        .threshold_value(threshold_value),
        .count_next(count_next),
        .threshold_next(threshold_next),
        .count_load(count_load),
        .threshold_load(threshold_load),
        .count_up(count_up),
        .count_wrap(count_wrap),
        .count_saturate(count_saturate),
        .ack(ack),
        .overflow_clear(overflow_clear),
        .head_seq(head_seq),
        .head_channel(head_channel),
        .head_kind(head_kind),
        .head_lower(head_lower),
        .head_enter(head_enter),
        .head_motion(head_motion),
        .head_threshold_up(head_threshold_up),
        .head_count_cross(head_count_cross),
        .head_config_relation(head_config_relation),
        .head_wrap(head_wrap),
        .head_saturate(head_saturate),
        .head_count_version(head_count_version),
        .head_threshold_version(head_threshold_version),
        .head_count_old(head_count_old),
        .head_count_new(head_count_new),
        .head_threshold_old(head_threshold_old),
        .head_threshold_new(head_threshold_new),
        .head_record(head_record),
        .pending(pending),
        .full(full),
        .overflow(overflow),
        .occupancy(occupancy),
        .dropped_count(dropped_count),
        .event_sequence(event_sequence)
    );

    task automatic check_value(input string name, input [31:0] actual, input [31:0] expected);
        checks++;
        if (actual !== expected) begin
            errors++;
            $error("FAIL %s: actual=%0d expected=%0d", name, actual, expected);
        end
    endtask

    task automatic check_logic(input string name, input logic actual, input logic expected);
        checks++;
        if (actual !== expected) begin
            errors++;
            $error("FAIL %s: actual=%b expected=%b", name, actual, expected);
        end
    endtask

    task automatic settle;
        begin
            @(posedge clk);
            #1;
        end
    endtask

    task automatic clear_inputs;
        begin
            count_value = 4'd3;
            count_next = 4'd3;
            threshold_value = 4'd4;
            threshold_next = 4'd4;
            count_load = 1'b0;
            threshold_load = 1'b0;
            count_up = 1'b1;
            count_wrap = 1'b0;
            count_saturate = 1'b0;
            ack = 1'b0;
            overflow_clear = 1'b0;
        end
    endtask

    task automatic write_threshold(input [WIDTH-1:0] value, input logic do_ack);
        begin
            threshold_next = value;
            threshold_load = 1'b1;
            ack = do_ack;
            settle();
            threshold_value = value;
            threshold_load = 1'b0;
            ack = 1'b0;
        end
    endtask

    initial begin
        clear_inputs();
        repeat (3) @(posedge clk);
        @(negedge clk);
        rst = 1'b0;
        settle();

        check_value("reset occupancy", occupancy, 0);
        check_value("reset sequence", event_sequence, 0);

        write_threshold(4'd2, 1'b0); // seq 0: enter
        check_value("depth3 first seq", head_seq, 0);
        check_value("depth3 first occupancy", occupancy, 1);

        write_threshold(4'd4, 1'b0); // seq 1: exit
        write_threshold(4'd2, 1'b0); // seq 2: enter -> full
        check_value("depth3 full occupancy", occupancy, 3);
        check_logic("depth3 full flag", full, 1'b1);
        check_value("depth3 oldest head", head_seq, 0);

        // A non-power-of-two ring: pop seq 0 and push seq 3 through the same slot.
        write_threshold(4'd4, 1'b1);
        check_value("depth3 overlap head", head_seq, 1);
        check_value("depth3 overlap occupancy", occupancy, 3);
        check_logic("depth3 overlap full", full, 1'b1);
        check_logic("depth3 overlap no drop", overflow, 1'b0);
        check_value("depth3 overlap sequence", event_sequence, 4);

        ack = 1'b1;
        settle();
        ack = 1'b0;
        check_value("depth3 drain second", head_seq, 2);
        ack = 1'b1;
        settle();
        ack = 1'b0;
        check_value("depth3 drain third", head_seq, 3);
        ack = 1'b1;
        settle();
        ack = 1'b0;
        check_logic("depth3 drained", pending, 1'b0);
        check_value("depth3 final occupancy", occupancy, 0);

        // Both values update in one cycle, but only the threshold movement can
        // explain the comparator transition. Kind records the simultaneous
        // update while the contribution flags remain causal.
        count_value = 4'd4;
        threshold_value = 4'd4;
        count_next = 4'd5;
        threshold_next = 4'd6;
        count_load = 1'b1;
        threshold_load = 1'b1;
        count_up = 1'b1;
        settle();
        count_value = 4'd5;
        threshold_value = 4'd6;
        count_load = 1'b0;
        threshold_load = 1'b0;
        check_value("depth3 attributed seq", head_seq, 4);
        check_value("depth3 attributed kind", head_kind, 3);
        check_logic("depth3 attributed count contribution", head_count_cross, 1'b0);
        check_logic("depth3 attributed config contribution", head_config_relation, 1'b1);
        check_logic("depth3 attributed exit", head_enter, 1'b0);
        check_value("depth3 attributed motion", head_motion, 1);
        check_value("depth3 attributed count version", head_count_version, 1);
        check_value("depth3 attributed threshold version", head_threshold_version, 5);
        ack = 1'b1;
        settle();
        ack = 1'b0;

        if (errors == 0) begin
            $display("THRESHOLD_EVENT_DEPTH3_PASS checks=%0d", checks);
            $finish(0);
        end else begin
            $error("THRESHOLD_EVENT_DEPTH3_FAIL errors=%0d checks=%0d", errors, checks);
            $finish(1);
        end
    end

    initial begin
        #50000;
        $error("THRESHOLD_EVENT_DEPTH3_TIMEOUT");
        $finish(1);
    end
endmodule
