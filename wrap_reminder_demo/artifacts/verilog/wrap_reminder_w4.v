// Generated automatically via PyRTL
// As one initial test of synthesis, map to FPGA with:
//   yosys -p "synth_xilinx -top wrap_reminder_4bit" thisfile.v

module wrap_reminder_4bit(clk, wrap_reminder_ack, wrap_reminder_schedule, wrap_reminder_schedule_target, wrap_reminder_timestamp, wrap_reminder_ack_accepted, wrap_reminder_ack_event_id, wrap_reminder_armed, wrap_reminder_due, wrap_reminder_new_event_id, wrap_reminder_notify, wrap_reminder_pending, wrap_reminder_schedule_accepted, wrap_reminder_schedule_distance, wrap_reminder_schedule_rejected, wrap_reminder_schedule_status, wrap_reminder_state_out, wrap_reminder_target_distance, wrap_reminder_target_out);
    input clk;
    input wrap_reminder_ack;
    input wrap_reminder_schedule;
    input[3:0] wrap_reminder_schedule_target;
    input[3:0] wrap_reminder_timestamp;
    output wrap_reminder_ack_accepted;
    output[3:0] wrap_reminder_ack_event_id;
    output wrap_reminder_armed;
    output wrap_reminder_due;
    output[3:0] wrap_reminder_new_event_id;
    output wrap_reminder_notify;
    output wrap_reminder_pending;
    output wrap_reminder_schedule_accepted;
    output[3:0] wrap_reminder_schedule_distance;
    output wrap_reminder_schedule_rejected;
    output[2:0] wrap_reminder_schedule_status;
    output[1:0] wrap_reminder_state_out;
    output[3:0] wrap_reminder_target_distance;
    output[3:0] wrap_reminder_target_out;

    // Registers
    reg[3:0] wrap_reminder_event_id;
    reg[1:0] wrap_reminder_state;
    reg[3:0] wrap_reminder_target;

    // Temporaries
    wire[4:0] tmp0;
    wire[3:0] tmp1;
    wire[4:0] tmp2;
    wire tmp4;
    wire tmp7;
    wire tmp8;
    wire tmp9;
    wire tmp19;
    wire tmp21;
    wire[4:0] tmp22;
    wire[3:0] tmp23;

    // Combinational logic
    assign tmp0 = (wrap_reminder_schedule_target - wrap_reminder_timestamp);
    assign tmp1 = (tmp0[3:0]);
    assign tmp2 = (wrap_reminder_target - wrap_reminder_timestamp);
    assign tmp4 = (tmp1 == 4'd0);
    assign tmp7 = (tmp1 < 4'd8);
    assign tmp8 = (wrap_reminder_schedule & tmp7);
    assign tmp9 = (tmp8 & tmp4);
    assign tmp19 = (((wrap_reminder_timestamp == wrap_reminder_target) & (wrap_reminder_state == 2'd1)) | tmp9);
    assign tmp21 = (wrap_reminder_ack & (wrap_reminder_state == 2'd2));
    assign tmp22 = (wrap_reminder_event_id + 4'd1);
    assign tmp23 = (tmp22[3:0]);
    assign wrap_reminder_ack_accepted = tmp21;
    assign wrap_reminder_ack_event_id = (tmp21 ? wrap_reminder_event_id : 4'd0);
    assign wrap_reminder_armed = (wrap_reminder_state == 2'd1);
    assign wrap_reminder_due = tmp19;
    assign wrap_reminder_new_event_id = (tmp19 ? tmp23 : 4'd0);
    assign wrap_reminder_notify = ((wrap_reminder_state == 2'd2) | tmp19);
    assign wrap_reminder_pending = ~((wrap_reminder_state == 2'd0));
    assign wrap_reminder_schedule_accepted = tmp8;
    assign wrap_reminder_schedule_distance = tmp1;
    assign wrap_reminder_schedule_rejected = (wrap_reminder_schedule & ~(tmp7));
    assign wrap_reminder_schedule_status = (wrap_reminder_schedule ? (tmp4 ? 3'd2 : (tmp7 ? 3'd1 : ((tmp1 == 4'd8) ? 3'd3 : 3'd4))) : 3'd0);
    assign wrap_reminder_state_out = wrap_reminder_state;
    assign wrap_reminder_target_distance = (tmp2[3:0]);
    assign wrap_reminder_target_out = wrap_reminder_target;

    // Register logic
    always @(posedge clk) begin
        wrap_reminder_event_id <= (tmp19 ? tmp23 : wrap_reminder_event_id);
        wrap_reminder_state <= (tmp19 ? 2'd2 : (tmp8 ? (tmp9 ? 2'd2 : 2'd1) : (tmp21 ? 2'd0 : wrap_reminder_state)));
        wrap_reminder_target <= (tmp8 ? wrap_reminder_schedule_target : wrap_reminder_target);
    end
endmodule
