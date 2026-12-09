`timescale 1ns/1ps

module tb_threshold_event;

    localparam int CHANNELS = 2;
    localparam int WIDTH = 4;
    localparam int DEPTH = 4;
    localparam int SEQ_WIDTH = 8;
    localparam int VERSION_WIDTH = 8;
    localparam int DROP_WIDTH = 8;
    localparam int CHAN_WIDTH = 1;
    localparam int RECORD_WIDTH =
        SEQ_WIDTH + CHAN_WIDTH + 2 + 1 + 1 + 3 + 1 + 4 +
        2*VERSION_WIDTH + 4*WIDTH;

    logic clk = 0;
    logic rst = 1;

    logic [CHANNELS*WIDTH-1:0] count_value;
    logic [CHANNELS*WIDTH-1:0] threshold_value;
    logic [CHANNELS*WIDTH-1:0] count_next;
    logic [CHANNELS*WIDTH-1:0] threshold_next;
    logic [CHANNELS-1:0] count_load;
    logic [CHANNELS-1:0] threshold_load;
    logic [CHANNELS-1:0] count_up;
    logic [CHANNELS-1:0] count_wrap;
    logic [CHANNELS-1:0] count_saturate;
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
        .LOWER_CHANNEL(2'b10)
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

    task automatic check_logical(
        input string name,
        input logic actual,
        input logic expected
    );
        checks++;
        if (actual !== expected) begin
            errors++;
            $error("FAIL %s: actual=%b expected=%b", name, actual, expected);
        end else begin
            $display("PASS %s", name);
        end
    endtask

    task automatic check_value(
        input string name,
        input [31:0] actual,
        input [31:0] expected
    );
        checks++;
        if (actual !== expected) begin
            errors++;
            $error("FAIL %s: actual=%0d (0x%08h) expected=%0d (0x%08h)",
                   name, actual, actual, expected, expected);
        end else begin
            $display("PASS %s=%0d", name, actual);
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
            count_value = '0;
            threshold_value = '0;
            count_next = '0;
            threshold_next = '0;
            count_load = '0;
            threshold_load = '0;
            count_up = '0;
            count_wrap = '0;
            count_saturate = '0;
            ack = 1'b0;
            overflow_clear = 1'b0;
        end
    endtask

    task automatic ack_once;
        begin
            ack = 1'b1;
            settle();
            ack = 1'b0;
        end
    endtask

    task automatic config_upper_ch0(input [WIDTH-1:0] new_threshold);
        begin
            count_value[WIDTH-1:0] = 4'd3;
            count_next[WIDTH-1:0] = 4'd3;
            count_load[0] = 1'b0;
            count_up[0] = 1'b0;
            count_wrap[0] = 1'b0;
            count_saturate[0] = 1'b0;
            threshold_next[WIDTH-1:0] = new_threshold;
            threshold_load[0] = 1'b1;
            ack = 1'b0;
            overflow_clear = 1'b0;
            settle();
            threshold_value[WIDTH-1:0] = new_threshold;
            threshold_load[0] = 1'b0;
        end
    endtask

    initial begin
        clear_inputs();
        rst = 1'b1;
        repeat (3) @(posedge clk);
        @(negedge clk);
        rst = 1'b0;
        settle();

        check_logical("reset pending", pending, 1'b0);
        check_logical("reset full", full, 1'b0);
        check_logical("reset overflow", overflow, 1'b0);
        check_value("reset occupancy", occupancy, 0);
        check_value("reset dropped", dropped_count, 0);
        check_value("reset sequence", event_sequence, 0);

        // Scenario 1: count held at 3; upper threshold changes 4 -> 2.
        threshold_value[WIDTH-1:0] = 4'd4;
        config_upper_ch0(4'd2);
        check_value("config-only seq", head_seq, 0);
        check_value("config-only channel", head_channel, 0);
        check_value("config-only kind", head_kind, 2);
        check_logical("config-only upper side", head_lower, 1'b0);
        check_logical("config-only enter", head_enter, 1'b1);
        check_value("config-only motion", head_motion, 0);
        check_logical("config-only threshold down", head_threshold_up, 1'b0);
        check_logical("config-only no count cross", head_count_cross, 1'b0);
        check_logical("config-only relation", head_config_relation, 1'b1);
        check_value("config-only count old", head_count_old, 3);
        check_value("config-only count new", head_count_new, 3);
        check_value("config-only threshold old", head_threshold_old, 4);
        check_value("config-only threshold new", head_threshold_new, 2);
        check_value("config-only count version", head_count_version, 0);
        check_value("config-only threshold version", head_threshold_version, 1);
        check_value("config-only occupancy", occupancy, 1);
        ack_once();
        check_logical("after ack pending", pending, 1'b0);
        check_value("after ack occupancy", occupancy, 0);

        // Scenario 2: threshold unchanged at 5; count 4 -> 5 crosses equality.
        count_value[WIDTH-1:0] = 4'd4;
        threshold_value[WIDTH-1:0] = 4'd5;
        count_next[WIDTH-1:0] = 4'd5;
        count_load[0] = 1'b1;
        count_up[0] = 1'b1;
        threshold_load[0] = 1'b0;
        settle();
        count_value[WIDTH-1:0] = 4'd5;
        count_load[0] = 1'b0;
        check_value("count-only seq", head_seq, 1);
        check_value("count-only kind", head_kind, 1);
        check_logical("count-only enter at equality", head_enter, 1'b1);
        check_value("count-only motion up", head_motion, 1);
        check_logical("count-only crossing flag", head_count_cross, 1'b1);
        check_logical("count-only no config", head_config_relation, 1'b0);
        check_value("count-only old/new", {head_count_old, head_count_new}, {4'd4,4'd5});
        check_value("count-only threshold snapshot", head_threshold_old, 5);
        check_value("count-only count version", head_count_version, 1);
        check_value("count-only threshold version", head_threshold_version, 1);
        ack_once();

        // Same cycle: count 4->5 and upper threshold 6->5 jointly enter.
        count_value[WIDTH-1:0] = 4'd4;
        threshold_value[WIDTH-1:0] = 4'd6;
        count_next[WIDTH-1:0] = 4'd5;
        threshold_next[WIDTH-1:0] = 4'd5;
        count_load[0] = 1'b1;
        count_up[0] = 1'b1;
        threshold_load[0] = 1'b1;
        settle();
        count_value[WIDTH-1:0] = 4'd5;
        threshold_value[WIDTH-1:0] = 4'd5;
        count_load[0] = 1'b0;
        threshold_load[0] = 1'b0;
        check_value("dual seq", head_seq, 2);
        check_value("dual kind both", head_kind, 3);
        check_logical("dual enter", head_enter, 1'b1);
        check_logical("dual count contribution", head_count_cross, 1'b1);
        check_logical("dual config contribution", head_config_relation, 1'b1);
        check_value("dual versions", {head_count_version, head_threshold_version}, {8'd2,8'd2});
        ack_once();

        // Simultaneous count and threshold updates can cancel the final level
        // transition; the ledger must not invent a monitor notification.
        count_value[WIDTH-1:0] = 4'd3;
        threshold_value[WIDTH-1:0] = 4'd5;
        count_next[WIDTH-1:0] = 4'd6;
        threshold_next[WIDTH-1:0] = 4'd8;
        count_load[0] = 1'b1;
        count_up[0] = 1'b1;
        threshold_load[0] = 1'b1;
        settle();
        count_value[WIDTH-1:0] = 4'd6;
        threshold_value[WIDTH-1:0] = 4'd8;
        count_load[0] = 1'b0;
        threshold_load[0] = 1'b0;
        check_logical("canceled dual produces no level event", pending, 1'b0);

        // A multi-value jump is one crossing, not one event per intermediate value.
        count_value[WIDTH-1:0] = 4'd0;
        threshold_value[WIDTH-1:0] = 4'd3;
        count_next[WIDTH-1:0] = 4'd7;
        count_load[0] = 1'b1;
        count_up[0] = 1'b1;
        settle();
        count_value[WIDTH-1:0] = 4'd7;
        count_load[0] = 1'b0;
        check_value("jump seq", head_seq, 3);
        check_value("jump old", head_count_old, 0);
        check_value("jump new", head_count_new, 7);
        check_value("jump kind", head_kind, 1);
        ack_once();

        // Modulo wrap from 15 to 0 exits the upper region with one wrap event.
        count_value[WIDTH-1:0] = 4'd15;
        threshold_value[WIDTH-1:0] = 4'd5;
        count_next[WIDTH-1:0] = 4'd0;
        count_load[0] = 1'b1;
        count_up[0] = 1'b1;
        count_wrap[0] = 1'b1;
        settle();
        count_value[WIDTH-1:0] = 4'd0;
        count_load[0] = 1'b0;
        count_wrap[0] = 1'b0;
        check_value("wrap seq", head_seq, 4);
        check_logical("wrap exits", head_enter, 1'b0);
        check_value("wrap motion", head_motion, 3);
        check_logical("wrap flag", head_wrap, 1'b1);
        check_value("wrap old/new", {head_count_old, head_count_new}, {4'd15,4'd0});
        ack_once();

        // Saturating arrival reports once; repeated saturated holds do not repeat.
        count_value[WIDTH-1:0] = 4'd14;
        threshold_value[WIDTH-1:0] = 4'd15;
        count_next[WIDTH-1:0] = 4'd15;
        count_load[0] = 1'b1;
        count_up[0] = 1'b1;
        count_saturate[0] = 1'b1;
        settle();
        count_value[WIDTH-1:0] = 4'd15;
        count_load[0] = 1'b0;
        count_saturate[0] = 1'b0;
        check_value("saturate seq", head_seq, 5);
        check_value("saturate motion", head_motion, 5);
        check_logical("saturate flag", head_saturate, 1'b1);
        ack_once();

        count_next[WIDTH-1:0] = 4'd15;
        count_load[0] = 1'b1;
        count_up[0] = 1'b1;
        count_saturate[0] = 1'b1;
        settle();
        count_load[0] = 1'b0;
        count_saturate[0] = 1'b0;
        check_logical("saturated hold no event pending", pending, 1'b0);

        // Lower comparator configuration and downward count crossing.
        count_value[7:4] = 4'd4;
        threshold_value[7:4] = 4'd3;
        threshold_next[7:4] = 4'd4;
        threshold_load[1] = 1'b1;
        settle();
        threshold_value[7:4] = 4'd4;
        threshold_load[1] = 1'b0;
        check_value("lower config seq", head_seq, 6);
        check_value("lower channel", head_channel, 1);
        check_logical("lower side", head_lower, 1'b1);
        check_value("lower config kind", head_kind, 2);
        check_logical("lower config enter", head_enter, 1'b1);
        check_logical("lower threshold up", head_threshold_up, 1'b1);
        ack_once();

        count_value[7:4] = 4'd5;
        threshold_value[7:4] = 4'd4;
        count_next[7:4] = 4'd4;
        count_load[1] = 1'b1;
        count_up[1] = 1'b0;
        settle();
        count_value[7:4] = 4'd4;
        count_load[1] = 1'b0;
        check_value("lower count seq", head_seq, 7);
        check_value("lower count kind", head_kind, 1);
        check_value("lower down motion", head_motion, 2);
        check_logical("lower count enter", head_enter, 1'b1);
        ack_once();

        // Fill the four-deep queue with immutable waiting records.
        threshold_value[WIDTH-1:0] = 4'd4;
        config_upper_ch0(4'd2); // seq 8
        config_upper_ch0(4'd4); // seq 9
        config_upper_ch0(4'd2); // seq 10
        config_upper_ch0(4'd4); // seq 11
        check_value("filled occupancy", occupancy, 4);
        check_logical("filled full", full, 1'b1);
        check_value("filled head oldest", head_seq, 8);

        // Ack oldest and accept a new event in the same cycle.
        threshold_value[WIDTH-1:0] = 4'd4;
        threshold_next[WIDTH-1:0] = 4'd2;
        threshold_load[0] = 1'b1;
        ack = 1'b1;
        settle();
        ack = 1'b0;
        threshold_value[WIDTH-1:0] = 4'd2;
        threshold_load[0] = 1'b0;
        check_value("concurrent ack+push head", head_seq, 9);
        check_value("concurrent occupancy", occupancy, 4);
        check_logical("concurrent still full", full, 1'b1);
        check_logical("concurrent no overflow", overflow, 1'b0);

        ack_once();
        check_value("drain order 2", head_seq, 10);
        check_value("drain occ 3", occupancy, 3);
        ack_once();
        check_value("drain order 3", head_seq, 11);
        check_value("drain occ 2", occupancy, 2);
        ack_once();
        check_value("drain order new tail", head_seq, 12);
        check_value("drain occ 1", occupancy, 1);
        ack_once();
        check_logical("drained pending", pending, 1'b0);
        check_value("drained occupancy", occupancy, 0);

        // Reset for capacity-exhaustion and simultaneous multi-channel drop.
        rst = 1'b1;
        repeat (2) @(posedge clk);
        @(negedge clk);
        rst = 1'b0;
        settle();
        clear_inputs();

        threshold_value[WIDTH-1:0] = 4'd6;
        config_upper_ch0(4'd2); // seq 0
        config_upper_ch0(4'd6); // seq 1
        config_upper_ch0(4'd2); // seq 2
        config_upper_ch0(4'd6); // seq 3
        check_value("refill occupancy", occupancy, 4);
        check_value("refill head", head_seq, 0);

        // Two channels fire together while the queue is full: both are dropped.
        count_value[WIDTH-1:0] = 4'd3;
        threshold_value[WIDTH-1:0] = 4'd6;
        threshold_next[WIDTH-1:0] = 4'd2;
        threshold_load[0] = 1'b1;
        count_value[7:4] = 4'd4;
        threshold_value[7:4] = 4'd3;
        threshold_next[7:4] = 4'd4;
        threshold_load[1] = 1'b1;
        settle();
        threshold_value[WIDTH-1:0] = 4'd2;
        threshold_value[7:4] = 4'd4;
        threshold_load = 2'b00;
        check_value("full drop occupancy", occupancy, 4);
        check_logical("full remains full", full, 1'b1);
        check_logical("full overflow visible", overflow, 1'b1);
        check_value("full dropped count", dropped_count, 2);
        check_value("full head preserved", head_seq, 0);

        // Ack and one new event same cycle: one slot is reused, sticky overflow stays.
        threshold_value[WIDTH-1:0] = 4'd2;
        threshold_next[WIDTH-1:0] = 4'd6;
        threshold_load[0] = 1'b1;
        ack = 1'b1;
        settle();
        ack = 1'b0;
        threshold_value[WIDTH-1:0] = 4'd6;
        threshold_load[0] = 1'b0;
        check_value("overflow concurrent head", head_seq, 1);
        check_value("overflow concurrent occupancy", occupancy, 4);
        check_logical("overflow sticky remains", overflow, 1'b1);
        check_value("dropped cumulative remains", dropped_count, 2);

        overflow_clear = 1'b1;
        settle();
        overflow_clear = 1'b0;
        check_logical("overflow cleared", overflow, 1'b0);
        check_value("dropped history retained", dropped_count, 2);

        ack_once();
        check_value("overflow drain seq1", head_seq, 2);
        ack_once();
        check_value("overflow drain seq2", head_seq, 3);
        ack_once();
        check_value("overflow drain accepted tail after dropped gap", head_seq, 6);
        ack_once();
        check_logical("overflow queue empty", pending, 1'b0);

        // Lower-threshold wrap and saturation boundaries use the same
        // enter/exit, motion, wrap/saturate and version definitions.
        count_value[7:4] = 4'd0;
        threshold_value[7:4] = 4'd5;
        count_next[7:4] = 4'd15;
        count_load[1] = 1'b1;
        count_up[1] = 1'b0;
        count_wrap[1] = 1'b1;
        settle();
        count_value[7:4] = 4'd15;
        count_load[1] = 1'b0;
        count_wrap[1] = 1'b0;
        check_value("lower wrap seq", head_seq, 7);
        check_value("lower wrap kind", head_kind, 1);
        check_logical("lower wrap exits", head_enter, 1'b0);
        check_value("lower wrap motion", head_motion, 4);
        check_logical("lower wrap flag", head_wrap, 1'b1);
        check_value("lower wrap old/new", {head_count_old, head_count_new}, {4'd0, 4'd15});
        ack_once();

        count_value[7:4] = 4'd1;
        threshold_value[7:4] = 4'd0;
        count_next[7:4] = 4'd0;
        count_load[1] = 1'b1;
        count_up[1] = 1'b0;
        count_saturate[1] = 1'b1;
        settle();
        count_value[7:4] = 4'd0;
        count_load[1] = 1'b0;
        count_saturate[1] = 1'b0;
        check_value("lower saturate seq", head_seq, 8);
        check_value("lower saturate motion", head_motion, 6);
        check_logical("lower saturate flag", head_saturate, 1'b1);
        check_logical("lower saturate enter", head_enter, 1'b1);
        ack_once();

        if (errors == 0) begin
            $display("THRESHOLD_EVENT_TEST_PASS checks=%0d", checks);
            $finish(0);
        end else begin
            $error("THRESHOLD_EVENT_TEST_FAIL errors=%0d checks=%0d", errors, checks);
            $finish(1);
        end
    end

    initial begin
        #100000;
        $error("TIMEOUT");
        $finish(1);
    end
endmodule

