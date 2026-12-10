/* Machine-generated using Migen */
module samplepath(
	input in_valid,
	input [7:0] in_data,
	input [3:0] in_tag,
	input pause,
	input flush,
	input alarm_event,
	input alarm_ack,
	output out_valid,
	output [7:0] out_data,
	output [3:0] out_tag,
	output alarm,
	output reg [3:0] alarm_count,
	output stage1_valid,
	output [7:0] stage1_data,
	output [3:0] stage1_tag,
	input sys_clk,
	input sys_rst
);

reg s1_valid = 1'd0;
reg [7:0] s1_data = 8'd0;
reg [3:0] s1_tag = 4'd0;
reg s2_valid = 1'd0;
reg [7:0] s2_data = 8'd0;
reg [3:0] s2_tag = 4'd0;

// synthesis translate_off
reg dummy_s;
initial dummy_s <= 1'd0;
// synthesis translate_on

assign out_valid = s2_valid;
assign out_data = s2_data;
assign out_tag = s2_tag;
assign alarm = (alarm_count != 1'd0);
assign stage1_valid = s1_valid;
assign stage1_data = s1_data;
assign stage1_tag = s1_tag;

always @(posedge sys_clk) begin
	if (flush) begin
		s2_valid <= 1'd0;
		s1_valid <= 1'd0;
	end else begin
		if ((~pause)) begin
			s2_valid <= s1_valid;
			s2_data <= s1_data;
			s2_tag <= s1_tag;
			s1_valid <= in_valid;
			s1_data <= in_data;
			s1_tag <= in_tag;
		end
	end
	if (alarm_ack) begin
		if ((alarm_event & (~(alarm_count == 4'd15)))) begin
			alarm_count <= 1'd1;
		end else begin
			alarm_count <= 1'd0;
		end
	end else begin
		if ((alarm_event & (~(alarm_count == 4'd15)))) begin
			alarm_count <= (alarm_count + 1'd1);
		end
	end
	if (sys_rst) begin
		alarm_count <= 4'd0;
		s1_valid <= 1'd0;
		s1_data <= 8'd0;
		s1_tag <= 4'd0;
		s2_valid <= 1'd0;
		s2_data <= 8'd0;
		s2_tag <= 4'd0;
	end
end

endmodule

