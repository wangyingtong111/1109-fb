// Bounded provenance ledger for software-configurable counter thresholds.
//
// Each channel is one threshold comparator.  The module compares the state before
// a clock edge with the state that will be loaded at that edge.  A record is
// captured once, in the same cycle as the observed transition, and then stored
// in a fixed-depth FIFO.  Head records are immutable until explicitly
// acknowledged.  When the FIFO is full, new records are counted and the
// overflow sticky status is asserted instead of overwriting a waiting record.

module threshold_event_ledger #(
    parameter int CHANNELS = 1,
    parameter int WIDTH = 4,
    parameter int DEPTH = 8,
    parameter int SEQ_WIDTH = 24,
    parameter int VERSION_WIDTH = 16,
    parameter int DROP_WIDTH = 16,
    parameter int CHAN_WIDTH = (CHANNELS <= 1) ? 1 : $clog2(CHANNELS),
    parameter int PTR_WIDTH = (DEPTH <= 1) ? 1 : $clog2(DEPTH),
    parameter int OCC_WIDTH = $clog2(DEPTH + 1),
    parameter int RECORD_WIDTH =
        SEQ_WIDTH + CHAN_WIDTH + 2 + 1 + 1 + 3 + 1 + 4 +
        2*VERSION_WIDTH + 4*WIDTH,
    parameter logic [CHANNELS-1:0] LOWER_CHANNEL = '0
) (
    input logic clk,
    input logic rst,

    // Current registered values (state before the active clock edge).
    input logic [CHANNELS*WIDTH-1:0] count_value,
    input logic [CHANNELS*WIDTH-1:0] threshold_value,

    // Combinational next values and load enables from the counter/registers.
    input logic [CHANNELS*WIDTH-1:0] count_next,
    input logic [CHANNELS*WIDTH-1:0] threshold_next,
    input logic [CHANNELS-1:0] count_load,
    input logic [CHANNELS-1:0] threshold_load,

    // Direction and boundary attributes supplied by the counter generator.
    input logic [CHANNELS-1:0] count_up,
    input logic [CHANNELS-1:0] count_wrap,
    input logic [CHANNELS-1:0] count_saturate,

    // Console acknowledge consumes the head record.  overflow_clear is W1C.
    input logic ack,
    input logic overflow_clear,

    output logic [SEQ_WIDTH-1:0] head_seq,
    output logic [CHAN_WIDTH-1:0] head_channel,
    output logic [1:0] head_kind,       // 1=count, 2=config, 3=both
    output logic head_lower,           // 0=upper comparator, 1=lower
    output logic head_enter,           // 1=inactive->active, 0=active->inactive
    output logic [2:0] head_motion,    // 0=hold, 1=up, 2=down, 3=wrap-up, 4=wrap-down, 5=sat-up, 6=sat-down
    output logic head_threshold_up,
    output logic head_count_cross,
    output logic head_config_relation,
    output logic head_wrap,
    output logic head_saturate,
    output logic [VERSION_WIDTH-1:0] head_count_version,
    output logic [VERSION_WIDTH-1:0] head_threshold_version,
    output logic [WIDTH-1:0] head_count_old,
    output logic [WIDTH-1:0] head_count_new,
    output logic [WIDTH-1:0] head_threshold_old,
    output logic [WIDTH-1:0] head_threshold_new,
    output logic [RECORD_WIDTH-1:0] head_record,

    output logic pending,
    output logic full,
    output logic overflow,
    output logic [OCC_WIDTH-1:0] occupancy,
    output logic [DROP_WIDTH-1:0] dropped_count,
    output logic [SEQ_WIDTH-1:0] event_sequence
);

    localparam int KIND_WIDTH = 2;
    localparam int MOTION_WIDTH = 3;
    localparam int FLAGS_WIDTH = 4;

    localparam int O_SEQ = 0;
    localparam int O_CHAN = O_SEQ + SEQ_WIDTH;
    localparam int O_KIND = O_CHAN + CHAN_WIDTH;
    localparam int O_LOWER = O_KIND + KIND_WIDTH;
    localparam int O_ENTER = O_LOWER + 1;
    localparam int O_MOTION = O_ENTER + 1;
    localparam int O_CFG_UP = O_MOTION + MOTION_WIDTH;
    localparam int O_FLAGS = O_CFG_UP + 1;
    localparam int O_CVER = O_FLAGS + FLAGS_WIDTH;
    localparam int O_TVER = O_CVER + VERSION_WIDTH;
    localparam int O_C0 = O_TVER + VERSION_WIDTH;
    localparam int O_C1 = O_C0 + WIDTH;
    localparam int O_T0 = O_C1 + WIDTH;
    localparam int O_T1 = O_T0 + WIDTH;
    localparam logic [OCC_WIDTH-1:0] DEPTH_OCC = DEPTH;

    typedef logic [RECORD_WIDTH-1:0] record_t;

    record_t event_mem [0:DEPTH-1];
    record_t incoming_record [0:CHANNELS-1];

    logic [PTR_WIDTH-1:0] read_ptr;
    logic [PTR_WIDTH-1:0] write_ptr;
    logic [OCC_WIDTH-1:0] occupancy_q;
    logic overflow_q;
    logic [DROP_WIDTH-1:0] dropped_count_q;
    logic [SEQ_WIDTH-1:0] sequence_q;
    logic [VERSION_WIDTH-1:0] count_version [0:CHANNELS-1];
    logic [VERSION_WIDTH-1:0] threshold_version [0:CHANNELS-1];

    assign occupancy = occupancy_q;
    assign pending = occupancy_q != '0;
    assign full = occupancy_q == DEPTH_OCC;
    assign overflow = overflow_q;
    assign dropped_count = dropped_count_q;
    assign event_sequence = sequence_q;
    assign head_record = event_mem[read_ptr];

    assign head_seq = head_record[O_SEQ +: SEQ_WIDTH];
    assign head_channel = head_record[O_CHAN +: CHAN_WIDTH];
    assign head_kind = head_record[O_KIND +: KIND_WIDTH];
    assign head_lower = head_record[O_LOWER];
    assign head_enter = head_record[O_ENTER];
    assign head_motion = head_record[O_MOTION +: MOTION_WIDTH];
    assign head_threshold_up = head_record[O_CFG_UP];
    assign {head_count_cross, head_config_relation, head_wrap, head_saturate} =
        head_record[O_FLAGS +: FLAGS_WIDTH];
    assign head_count_version = head_record[O_CVER +: VERSION_WIDTH];
    assign head_threshold_version = head_record[O_TVER +: VERSION_WIDTH];
    assign head_count_old = head_record[O_C0 +: WIDTH];
    assign head_count_new = head_record[O_C1 +: WIDTH];
    assign head_threshold_old = head_record[O_T0 +: WIDTH];
    assign head_threshold_new = head_record[O_T1 +: WIDTH];

    function automatic logic compare_level(
        input logic lower_channel,
        input logic [WIDTH-1:0] count_value_f,
        input logic [WIDTH-1:0] threshold_value_f
    );
        if (lower_channel) begin
            return count_value_f <= threshold_value_f;
        end
        return count_value_f >= threshold_value_f;
    endfunction

    function automatic [PTR_WIDTH-1:0] advance_ptr(
        input [PTR_WIDTH-1:0] ptr,
        input int delta
    );
        // Keep pointer arithmetic valid for event depths that are not powers
        // of two. The integer expression is reduced before truncation to the
        // configured pointer width.
        advance_ptr = (ptr + delta) % DEPTH;
    endfunction

    function automatic record_t pack_record(
        input logic [SEQ_WIDTH-1:0] seq_value,
        input logic [CHAN_WIDTH-1:0] channel_value,
        input logic [1:0] kind_value,
        input logic lower_value,
        input logic enter_value,
        input logic [2:0] motion_value,
        input logic threshold_up_value,
        input logic [3:0] flags_value,
        input logic [VERSION_WIDTH-1:0] count_ver_value,
        input logic [VERSION_WIDTH-1:0] threshold_ver_value,
        input logic [WIDTH-1:0] count_old_value,
        input logic [WIDTH-1:0] count_new_value,
        input logic [WIDTH-1:0] threshold_old_value,
        input logic [WIDTH-1:0] threshold_new_value
    );
        // The offset table below treats seq as the LSB field, so concatenate
        // fields from the highest recorded snapshot down to the sequence id.
        pack_record = {
            threshold_new_value,
            threshold_old_value,
            count_new_value,
            count_old_value,
            threshold_ver_value,
            count_ver_value,
            flags_value,
            threshold_up_value,
            motion_value,
            enter_value,
            lower_value,
            kind_value,
            channel_value,
            seq_value
        };
    endfunction

    always_ff @(posedge clk) begin
        integer channel_index;
        integer record_index;
        integer incoming_count;
        integer accepted_count;
        integer free_slots;
        integer dropped_this_cycle;
        integer write_index;

        logic [WIDTH-1:0] count_old;
        logic [WIDTH-1:0] count_new;
        logic [WIDTH-1:0] threshold_old;
        logic [WIDTH-1:0] threshold_new;
        logic lower_channel;
        logic old_level;
        logic new_level;
        logic count_cross_old_threshold;
        logic count_cross_new_threshold;
        logic config_relation_old_count;
        logic config_relation_new_count;
        logic count_changed;
        logic threshold_changed;
        logic count_cross;
        logic config_relation;
        logic [2:0] motion;
        logic threshold_up;
        logic [3:0] flags;
        logic [1:0] kind;
        logic enter_edge;
        logic pop_head;
        logic overflow_next;
        logic drop_happened;
        logic [DROP_WIDTH-1:0] dropped_next;
        logic [SEQ_WIDTH-1:0] sequence_next;
        logic [CHAN_WIDTH-1:0] channel_id;

        if (rst) begin
            for (record_index = 0; record_index < DEPTH; record_index++) begin
                event_mem[record_index] <= '0;
            end
            for (channel_index = 0; channel_index < CHANNELS; channel_index++) begin
                count_version[channel_index] <= '0;
                threshold_version[channel_index] <= '0;
            end
            read_ptr <= '0;
            write_ptr <= '0;
            occupancy_q <= '0;
            overflow_q <= '0;
            dropped_count_q <= '0;
            sequence_q <= '0;
        end else begin
            pop_head = ack && (occupancy_q != '0);
            incoming_count = 0;
            sequence_next = sequence_q;

            for (channel_index = 0; channel_index < CHANNELS; channel_index++) begin
                lower_channel = LOWER_CHANNEL[channel_index];
                count_old = count_value[channel_index*WIDTH +: WIDTH];
                threshold_old = threshold_value[channel_index*WIDTH +: WIDTH];

                count_new = count_load[channel_index]
                    ? count_next[channel_index*WIDTH +: WIDTH]
                    : count_old;
                threshold_new = threshold_load[channel_index]
                    ? threshold_next[channel_index*WIDTH +: WIDTH]
                    : threshold_old;

                count_changed = (count_new != count_old);
                threshold_changed = (threshold_new != threshold_old);

                old_level = compare_level(lower_channel, count_old, threshold_old);
                new_level = compare_level(lower_channel, count_new, threshold_new);

                count_cross_old_threshold =
                    compare_level(lower_channel, count_new, threshold_old) !=
                    compare_level(lower_channel, count_old, threshold_old);
                count_cross_new_threshold =
                    compare_level(lower_channel, count_new, threshold_new) !=
                    compare_level(lower_channel, count_old, threshold_new);
                count_cross = count_cross_old_threshold || count_cross_new_threshold;

                config_relation_old_count =
                    compare_level(lower_channel, count_old, threshold_new) !=
                    compare_level(lower_channel, count_old, threshold_old);
                config_relation_new_count =
                    compare_level(lower_channel, count_new, threshold_new) !=
                    compare_level(lower_channel, count_new, threshold_old);
                config_relation =
                    config_relation_old_count || config_relation_new_count;

                if (count_changed && threshold_changed) begin
                    kind = 2'd3;
                end else if (count_changed) begin
                    kind = 2'd1;
                end else begin
                    kind = 2'd2;
                end

                if (!count_changed) begin
                    motion = 3'd0;
                end else if (count_wrap[channel_index]) begin
                    motion = count_up[channel_index] ? 3'd3 : 3'd4;
                end else if (count_saturate[channel_index]) begin
                    motion = count_up[channel_index] ? 3'd5 : 3'd6;
                end else begin
                    // Ordinary movement follows the actual old/new values,
                    // not a direction strobe.
                    motion = (count_new > count_old) ? 3'd1 : 3'd2;
                end

                threshold_up = threshold_new > threshold_old;
                flags = {
                    count_cross,
                    config_relation,
                    count_wrap[channel_index],
                    count_saturate[channel_index]
                };
                enter_edge = new_level;
                channel_id = channel_index;

                // Records describe an observable comparator transition.  The
                // count/config contribution flags preserve attribution even
                // when both sources update in the same cycle.
                if (old_level != new_level) begin
                    incoming_record[incoming_count] = pack_record(
                        sequence_next,
                        channel_id,
                        kind,
                        lower_channel,
                        enter_edge,
                        motion,
                        threshold_up,
                        flags,
                        count_version[channel_index] + count_changed,
                        threshold_version[channel_index] + threshold_changed,
                        count_old,
                        count_new,
                        threshold_old,
                        threshold_new
                    );
                    incoming_count++;
                    sequence_next++;
                end

                count_version[channel_index] <=
                    count_version[channel_index] + count_changed;
                threshold_version[channel_index] <=
                    threshold_version[channel_index] + threshold_changed;
            end

            free_slots = DEPTH - occupancy_q + (pop_head ? 1 : 0);
            drop_happened = incoming_count > free_slots;
            if (drop_happened) begin
                dropped_this_cycle = incoming_count - free_slots;
                accepted_count = free_slots;
            end else begin
                dropped_this_cycle = 0;
                accepted_count = incoming_count;
            end

            overflow_next = (overflow_q && !overflow_clear) || drop_happened;

            for (record_index = 0; record_index < CHANNELS; record_index++) begin
                if (record_index < accepted_count) begin
                    write_index = advance_ptr(write_ptr, record_index);
                    event_mem[write_index] <= incoming_record[record_index];
                end
            end

            if (pop_head) begin
                read_ptr <= advance_ptr(read_ptr, 1);
            end

            if (accepted_count > 0) begin
                write_ptr <= advance_ptr(write_ptr, accepted_count);
            end

            occupancy_q <= occupancy_q - (pop_head ? 1'b1 : 1'b0) + accepted_count;
            overflow_q <= overflow_next;
            sequence_q <= sequence_next;

            if (dropped_this_cycle > 0) begin
                dropped_next = dropped_count_q + dropped_this_cycle[DROP_WIDTH-1:0];
                if (dropped_next < dropped_count_q) begin
                    dropped_count_q <= '1;
                end else begin
                    dropped_count_q <= dropped_next;
                end
            end
        end
    end

    // Synthesis/debug visibility: no combinational loops or latches are intended.
    // The queue is clocked and all outputs are registered or continuous reads
    // of the clocked storage array.

endmodule
