// Generated automatically via PyRTL
// As one initial test of synthesis, map to FPGA with:
//   yosys -p "synth_xilinx -top wrap_reminder_8bit" thisfile.v

module wrap_reminder_8bit(clk, wrap_reminder_ack, wrap_reminder_schedule, wrap_reminder_schedule_target, wrap_reminder_timestamp, wrap_reminder_ack_accepted, wrap_reminder_ack_event_id, wrap_reminder_armed, wrap_reminder_due, wrap_reminder_new_event_id, wrap_reminder_notify, wrap_reminder_pending, wrap_reminder_schedule_accepted, wrap_reminder_schedule_distance, wrap_reminder_schedule_rejected, wrap_reminder_schedule_status, wrap_reminder_state_out, wrap_reminder_target_distance, wrap_reminder_target_out);
    input clk;
    input wrap_reminder_ack;
    input wrap_reminder_schedule;
    input[7:0] wrap_reminder_schedule_target;
    input[7:0] wrap_reminder_timestamp;
    output wrap_reminder_ack_accepted;
    output[3:0] wrap_reminder_ack_event_id;
    output wrap_reminder_armed;
    output wrap_reminder_due;
    output[3:0] wrap_reminder_new_event_id;
    output wrap_reminder_notify;
    output wrap_reminder_pending;
    output wrap_reminder_schedule_accepted;
    output[7:0] wrap_reminder_schedule_distance;
    output wrap_reminder_schedule_rejected;
    output[2:0] wrap_reminder_schedule_status;
    output[1:0] wrap_reminder_state_out;
    output[7:0] wrap_reminder_target_distance;
    output[7:0] wrap_reminder_target_out;

    // Registers
    reg[3:0] wrap_reminder_event_id;
    reg[1:0] wrap_reminder_state;
    reg[7:0] wrap_reminder_target;

    // Temporaries
    wire[8:0] tmp37;
    wire[7:0] tmp38;
    wire[8:0] tmp39;
    wire tmp41;
    wire tmp44;
    wire tmp45;
    wire tmp46;
    wire tmp56;
    wire tmp58;
    wire[4:0] tmp59;
    wire[3:0] tmp60;

    // Combinational logic
    assign tmp37 = (wrap_reminder_schedule_target - wrap_reminder_timestamp);
    assign tmp38 = (tmp37[7:0]);
    assign tmp39 = (wrap_reminder_target - wrap_reminder_timestamp);
    assign tmp41 = (tmp38 == 8'd0);
    assign tmp44 = (tmp38 < 8'd128);
    assign tmp45 = (wrap_reminder_schedule & tmp44);
    assign tmp46 = (tmp45 & tmp41);
    assign tmp56 = (((wrap_reminder_timestamp == wrap_reminder_target) & (wrap_reminder_state == 2'd1)) | tmp46);
    assign tmp58 = (wrap_reminder_ack & (wrap_reminder_state == 2'd2));
    assign tmp59 = (wrap_reminder_event_id + 4'd1);
    assign tmp60 = (tmp59[3:0]);
    assign wrap_reminder_ack_accepted = tmp58;
    assign wrap_reminder_ack_event_id = (tmp58 ? wrap_reminder_event_id : 4'd0);
    assign wrap_reminder_armed = (wrap_reminder_state == 2'd1);
    assign wrap_reminder_due = tmp56;
    assign wrap_reminder_new_event_id = (tmp56 ? tmp60 : 4'd0);
    assign wrap_reminder_notify = ((wrap_reminder_state == 2'd2) | tmp56);
    assign wrap_reminder_pending = ~((wrap_reminder_state == 2'd0));
    assign wrap_reminder_schedule_accepted = tmp45;
    assign wrap_reminder_schedule_distance = tmp38;
    assign wrap_reminder_schedule_rejected = (wrap_reminder_schedule & ~(tmp44));
    assign wrap_reminder_schedule_status = (wrap_reminder_schedule ? (tmp41 ? 3'd2 : (tmp44 ? 3'd1 : ((tmp38 == 8'd128) ? 3'd3 : 3'd4))) : 3'd0);
    assign wrap_reminder_state_out = wrap_reminder_state;
    assign wrap_reminder_target_distance = (tmp39[7:0]);
    assign wrap_reminder_target_out = wrap_reminder_target;

    // Register logic
    always @(posedge clk) begin
        wrap_reminder_event_id <= (tmp56 ? tmp60 : wrap_reminder_event_id);
        wrap_reminder_state <= (tmp56 ? 2'd2 : (tmp45 ? (tmp46 ? 2'd2 : 2'd1) : (tmp58 ? 2'd0 : wrap_reminder_state)));
        wrap_reminder_target <= (tmp45 ? wrap_reminder_schedule_target : wrap_reminder_target);
    end
endmodule
