`timescale 1ns/1ps
module sort8_stable #(
    parameter integer KEY_WIDTH  = 8,
    parameter integer TAG_WIDTH   = 8,
    parameter integer SLOT_WIDTH = 3
) (
    input  wire                       clk,
    input  wire                       rst_n,
    input  wire [8*KEY_WIDTH-1:0]     in_key,
    input  wire [8*TAG_WIDTH-1:0]     in_tag,
    input  wire [7:0]                 in_valid,
    input  wire                       sort_dir,
    input  wire                       frame_valid,
    output wire                       frame_ready,
    output wire                       out_frame_valid,
    input  wire                       out_ready,
    output wire [8*KEY_WIDTH-1:0]     out_key,
    output wire [8*TAG_WIDTH-1:0]     out_tag,
    output wire [7:0]                 out_lane_valid,
    output wire [8*SLOT_WIDTH-1:0]    out_slot,
    output wire [3:0]                 out_count
);
    localparam integer TAG_LSB      = 0;
    localparam integer KEY_LSB      = TAG_WIDTH;
    localparam integer SLOT_LSB     = KEY_WIDTH + TAG_WIDTH;
    localparam integer VALID_BIT    = SLOT_LSB + SLOT_WIDTH;
    localparam integer REC_WIDTH    = VALID_BIT + 1;

    wire [8*REC_WIDTH-1:0] in_rec;

    assign in_rec[0*REC_WIDTH + VALID_BIT] = in_valid[0];
    assign in_rec[0*REC_WIDTH + SLOT_LSB +: SLOT_WIDTH] = 3'd0;
    assign in_rec[0*REC_WIDTH + KEY_LSB +: KEY_WIDTH] =
        in_key[0*KEY_WIDTH +: KEY_WIDTH];
    assign in_rec[0*REC_WIDTH + TAG_LSB +: TAG_WIDTH] =
        in_tag[0*TAG_WIDTH +: TAG_WIDTH];

    assign in_rec[1*REC_WIDTH + VALID_BIT] = in_valid[1];
    assign in_rec[1*REC_WIDTH + SLOT_LSB +: SLOT_WIDTH] = 3'd1;
    assign in_rec[1*REC_WIDTH + KEY_LSB +: KEY_WIDTH] =
        in_key[1*KEY_WIDTH +: KEY_WIDTH];
    assign in_rec[1*REC_WIDTH + TAG_LSB +: TAG_WIDTH] =
        in_tag[1*TAG_WIDTH +: TAG_WIDTH];

    assign in_rec[2*REC_WIDTH + VALID_BIT] = in_valid[2];
    assign in_rec[2*REC_WIDTH + SLOT_LSB +: SLOT_WIDTH] = 3'd2;
    assign in_rec[2*REC_WIDTH + KEY_LSB +: KEY_WIDTH] =
        in_key[2*KEY_WIDTH +: KEY_WIDTH];
    assign in_rec[2*REC_WIDTH + TAG_LSB +: TAG_WIDTH] =
        in_tag[2*TAG_WIDTH +: TAG_WIDTH];

    assign in_rec[3*REC_WIDTH + VALID_BIT] = in_valid[3];
    assign in_rec[3*REC_WIDTH + SLOT_LSB +: SLOT_WIDTH] = 3'd3;
    assign in_rec[3*REC_WIDTH + KEY_LSB +: KEY_WIDTH] =
        in_key[3*KEY_WIDTH +: KEY_WIDTH];
    assign in_rec[3*REC_WIDTH + TAG_LSB +: TAG_WIDTH] =
        in_tag[3*TAG_WIDTH +: TAG_WIDTH];

    assign in_rec[4*REC_WIDTH + VALID_BIT] = in_valid[4];
    assign in_rec[4*REC_WIDTH + SLOT_LSB +: SLOT_WIDTH] = 3'd4;
    assign in_rec[4*REC_WIDTH + KEY_LSB +: KEY_WIDTH] =
        in_key[4*KEY_WIDTH +: KEY_WIDTH];
    assign in_rec[4*REC_WIDTH + TAG_LSB +: TAG_WIDTH] =
        in_tag[4*TAG_WIDTH +: TAG_WIDTH];

    assign in_rec[5*REC_WIDTH + VALID_BIT] = in_valid[5];
    assign in_rec[5*REC_WIDTH + SLOT_LSB +: SLOT_WIDTH] = 3'd5;
    assign in_rec[5*REC_WIDTH + KEY_LSB +: KEY_WIDTH] =
        in_key[5*KEY_WIDTH +: KEY_WIDTH];
    assign in_rec[5*REC_WIDTH + TAG_LSB +: TAG_WIDTH] =
        in_tag[5*TAG_WIDTH +: TAG_WIDTH];

    assign in_rec[6*REC_WIDTH + VALID_BIT] = in_valid[6];
    assign in_rec[6*REC_WIDTH + SLOT_LSB +: SLOT_WIDTH] = 3'd6;
    assign in_rec[6*REC_WIDTH + KEY_LSB +: KEY_WIDTH] =
        in_key[6*KEY_WIDTH +: KEY_WIDTH];
    assign in_rec[6*REC_WIDTH + TAG_LSB +: TAG_WIDTH] =
        in_tag[6*TAG_WIDTH +: TAG_WIDTH];

    assign in_rec[7*REC_WIDTH + VALID_BIT] = in_valid[7];
    assign in_rec[7*REC_WIDTH + SLOT_LSB +: SLOT_WIDTH] = 3'd7;
    assign in_rec[7*REC_WIDTH + KEY_LSB +: KEY_WIDTH] =
        in_key[7*KEY_WIDTH +: KEY_WIDTH];
    assign in_rec[7*REC_WIDTH + TAG_LSB +: TAG_WIDTH] =
        in_tag[7*TAG_WIDTH +: TAG_WIDTH];

    wire [8*REC_WIDTH-1:0] cmp_stage [0:6];
    assign cmp_stage[0] = in_rec;

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage0_pair0 (
        .sort_dir(sort_dir),
        .a(cmp_stage[0][0*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[0][1*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[1][0*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[1][1*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage0_pair1 (
        .sort_dir(sort_dir),
        .a(cmp_stage[0][3*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[0][2*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[1][3*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[1][2*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage0_pair2 (
        .sort_dir(sort_dir),
        .a(cmp_stage[0][5*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[0][4*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[1][5*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[1][4*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage0_pair3 (
        .sort_dir(sort_dir),
        .a(cmp_stage[0][6*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[0][7*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[1][6*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[1][7*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage1_pair0 (
        .sort_dir(sort_dir),
        .a(cmp_stage[1][0*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[1][2*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[2][0*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[2][2*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage1_pair1 (
        .sort_dir(sort_dir),
        .a(cmp_stage[1][1*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[1][3*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[2][1*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[2][3*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage1_pair2 (
        .sort_dir(sort_dir),
        .a(cmp_stage[1][6*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[1][4*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[2][6*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[2][4*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage1_pair3 (
        .sort_dir(sort_dir),
        .a(cmp_stage[1][7*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[1][5*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[2][7*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[2][5*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage2_pair0 (
        .sort_dir(sort_dir),
        .a(cmp_stage[2][0*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[2][1*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[3][0*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[3][1*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage2_pair1 (
        .sort_dir(sort_dir),
        .a(cmp_stage[2][2*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[2][3*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[3][2*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[3][3*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage2_pair2 (
        .sort_dir(sort_dir),
        .a(cmp_stage[2][5*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[2][4*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[3][5*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[3][4*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage2_pair3 (
        .sort_dir(sort_dir),
        .a(cmp_stage[2][7*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[2][6*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[3][7*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[3][6*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage3_pair0 (
        .sort_dir(sort_dir),
        .a(cmp_stage[3][0*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[3][4*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[4][0*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[4][4*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage3_pair1 (
        .sort_dir(sort_dir),
        .a(cmp_stage[3][1*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[3][5*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[4][1*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[4][5*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage3_pair2 (
        .sort_dir(sort_dir),
        .a(cmp_stage[3][2*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[3][6*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[4][2*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[4][6*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage3_pair3 (
        .sort_dir(sort_dir),
        .a(cmp_stage[3][3*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[3][7*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[4][3*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[4][7*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage4_pair0 (
        .sort_dir(sort_dir),
        .a(cmp_stage[4][0*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[4][2*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[5][0*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[5][2*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage4_pair1 (
        .sort_dir(sort_dir),
        .a(cmp_stage[4][1*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[4][3*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[5][1*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[5][3*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage4_pair2 (
        .sort_dir(sort_dir),
        .a(cmp_stage[4][4*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[4][6*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[5][4*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[5][6*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage4_pair3 (
        .sort_dir(sort_dir),
        .a(cmp_stage[4][5*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[4][7*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[5][5*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[5][7*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage5_pair0 (
        .sort_dir(sort_dir),
        .a(cmp_stage[5][0*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[5][1*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[6][0*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[6][1*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage5_pair1 (
        .sort_dir(sort_dir),
        .a(cmp_stage[5][2*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[5][3*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[6][2*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[6][3*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage5_pair2 (
        .sort_dir(sort_dir),
        .a(cmp_stage[5][4*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[5][5*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[6][4*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[6][5*REC_WIDTH +: REC_WIDTH])
    );

    sort8_compare #(.KEY_WIDTH(KEY_WIDTH), .TAG_WIDTH(TAG_WIDTH),
                    .SLOT_WIDTH(SLOT_WIDTH))
    u_stage5_pair3 (
        .sort_dir(sort_dir),
        .a(cmp_stage[5][6*REC_WIDTH +: REC_WIDTH]),
        .b(cmp_stage[5][7*REC_WIDTH +: REC_WIDTH]),
        .out_first(cmp_stage[6][6*REC_WIDTH +: REC_WIDTH]),
        .out_second(cmp_stage[6][7*REC_WIDTH +: REC_WIDTH])
    );

    reg [8*REC_WIDTH-1:0] out_record_r;
    reg                   out_frame_valid_r;

    assign out_frame_valid = out_frame_valid_r;
    assign frame_ready     = !out_frame_valid_r || out_ready;
    wire   accept_frame    = frame_valid && frame_ready;

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            out_frame_valid_r <= 1'b0;
            out_record_r      <= {8*REC_WIDTH{1'b0}};
        end else if (accept_frame) begin
            out_frame_valid_r <= 1'b1;
            out_record_r      <= cmp_stage[6];
        end else if (out_frame_valid_r && out_ready) begin
            out_frame_valid_r <= 1'b0;
            out_record_r      <= {8*REC_WIDTH{1'b0}};
        end
    end

    assign out_lane_valid[0] = out_record_r[0*REC_WIDTH + VALID_BIT];
    assign out_lane_valid[1] = out_record_r[1*REC_WIDTH + VALID_BIT];
    assign out_lane_valid[2] = out_record_r[2*REC_WIDTH + VALID_BIT];
    assign out_lane_valid[3] = out_record_r[3*REC_WIDTH + VALID_BIT];
    assign out_lane_valid[4] = out_record_r[4*REC_WIDTH + VALID_BIT];
    assign out_lane_valid[5] = out_record_r[5*REC_WIDTH + VALID_BIT];
    assign out_lane_valid[6] = out_record_r[6*REC_WIDTH + VALID_BIT];
    assign out_lane_valid[7] = out_record_r[7*REC_WIDTH + VALID_BIT];

    assign out_slot[0*SLOT_WIDTH +: SLOT_WIDTH] =
        out_record_r[0*REC_WIDTH + SLOT_LSB +: SLOT_WIDTH];
    assign out_slot[1*SLOT_WIDTH +: SLOT_WIDTH] =
        out_record_r[1*REC_WIDTH + SLOT_LSB +: SLOT_WIDTH];
    assign out_slot[2*SLOT_WIDTH +: SLOT_WIDTH] =
        out_record_r[2*REC_WIDTH + SLOT_LSB +: SLOT_WIDTH];
    assign out_slot[3*SLOT_WIDTH +: SLOT_WIDTH] =
        out_record_r[3*REC_WIDTH + SLOT_LSB +: SLOT_WIDTH];
    assign out_slot[4*SLOT_WIDTH +: SLOT_WIDTH] =
        out_record_r[4*REC_WIDTH + SLOT_LSB +: SLOT_WIDTH];
    assign out_slot[5*SLOT_WIDTH +: SLOT_WIDTH] =
        out_record_r[5*REC_WIDTH + SLOT_LSB +: SLOT_WIDTH];
    assign out_slot[6*SLOT_WIDTH +: SLOT_WIDTH] =
        out_record_r[6*REC_WIDTH + SLOT_LSB +: SLOT_WIDTH];
    assign out_slot[7*SLOT_WIDTH +: SLOT_WIDTH] =
        out_record_r[7*REC_WIDTH + SLOT_LSB +: SLOT_WIDTH];

    assign out_key[0*KEY_WIDTH +: KEY_WIDTH] =
        out_lane_valid[0]
            ? out_record_r[0*REC_WIDTH + KEY_LSB +: KEY_WIDTH]
            : {KEY_WIDTH{1'b0}};
    assign out_key[1*KEY_WIDTH +: KEY_WIDTH] =
        out_lane_valid[1]
            ? out_record_r[1*REC_WIDTH + KEY_LSB +: KEY_WIDTH]
            : {KEY_WIDTH{1'b0}};
    assign out_key[2*KEY_WIDTH +: KEY_WIDTH] =
        out_lane_valid[2]
            ? out_record_r[2*REC_WIDTH + KEY_LSB +: KEY_WIDTH]
            : {KEY_WIDTH{1'b0}};
    assign out_key[3*KEY_WIDTH +: KEY_WIDTH] =
        out_lane_valid[3]
            ? out_record_r[3*REC_WIDTH + KEY_LSB +: KEY_WIDTH]
            : {KEY_WIDTH{1'b0}};
    assign out_key[4*KEY_WIDTH +: KEY_WIDTH] =
        out_lane_valid[4]
            ? out_record_r[4*REC_WIDTH + KEY_LSB +: KEY_WIDTH]
            : {KEY_WIDTH{1'b0}};
    assign out_key[5*KEY_WIDTH +: KEY_WIDTH] =
        out_lane_valid[5]
            ? out_record_r[5*REC_WIDTH + KEY_LSB +: KEY_WIDTH]
            : {KEY_WIDTH{1'b0}};
    assign out_key[6*KEY_WIDTH +: KEY_WIDTH] =
        out_lane_valid[6]
            ? out_record_r[6*REC_WIDTH + KEY_LSB +: KEY_WIDTH]
            : {KEY_WIDTH{1'b0}};
    assign out_key[7*KEY_WIDTH +: KEY_WIDTH] =
        out_lane_valid[7]
            ? out_record_r[7*REC_WIDTH + KEY_LSB +: KEY_WIDTH]
            : {KEY_WIDTH{1'b0}};

    assign out_tag[0*TAG_WIDTH +: TAG_WIDTH] =
        out_lane_valid[0]
            ? out_record_r[0*REC_WIDTH + TAG_LSB +: TAG_WIDTH]
            : {TAG_WIDTH{1'b0}};
    assign out_tag[1*TAG_WIDTH +: TAG_WIDTH] =
        out_lane_valid[1]
            ? out_record_r[1*REC_WIDTH + TAG_LSB +: TAG_WIDTH]
            : {TAG_WIDTH{1'b0}};
    assign out_tag[2*TAG_WIDTH +: TAG_WIDTH] =
        out_lane_valid[2]
            ? out_record_r[2*REC_WIDTH + TAG_LSB +: TAG_WIDTH]
            : {TAG_WIDTH{1'b0}};
    assign out_tag[3*TAG_WIDTH +: TAG_WIDTH] =
        out_lane_valid[3]
            ? out_record_r[3*REC_WIDTH + TAG_LSB +: TAG_WIDTH]
            : {TAG_WIDTH{1'b0}};
    assign out_tag[4*TAG_WIDTH +: TAG_WIDTH] =
        out_lane_valid[4]
            ? out_record_r[4*REC_WIDTH + TAG_LSB +: TAG_WIDTH]
            : {TAG_WIDTH{1'b0}};
    assign out_tag[5*TAG_WIDTH +: TAG_WIDTH] =
        out_lane_valid[5]
            ? out_record_r[5*REC_WIDTH + TAG_LSB +: TAG_WIDTH]
            : {TAG_WIDTH{1'b0}};
    assign out_tag[6*TAG_WIDTH +: TAG_WIDTH] =
        out_lane_valid[6]
            ? out_record_r[6*REC_WIDTH + TAG_LSB +: TAG_WIDTH]
            : {TAG_WIDTH{1'b0}};
    assign out_tag[7*TAG_WIDTH +: TAG_WIDTH] =
        out_lane_valid[7]
            ? out_record_r[7*REC_WIDTH + TAG_LSB +: TAG_WIDTH]
            : {TAG_WIDTH{1'b0}};

    function [3:0] count_set_bits;
        input [7:0] bits;
        integer index;
        begin
            count_set_bits = 4'd0;
            for (index = 0; index < 8; index = index + 1)
                count_set_bits = count_set_bits + bits[index];
        end
    endfunction

    assign out_count = count_set_bits(out_lane_valid);
endmodule

module sort8_compare #(
    parameter integer KEY_WIDTH  = 8,
    parameter integer TAG_WIDTH   = 8,
    parameter integer SLOT_WIDTH = 3,
    parameter integer REC_WIDTH  = 1 + SLOT_WIDTH + KEY_WIDTH + TAG_WIDTH
) (
    input  wire                  sort_dir,
    input  wire [REC_WIDTH-1:0] a,
    input  wire [REC_WIDTH-1:0] b,
    output wire [REC_WIDTH-1:0] out_first,
    output wire [REC_WIDTH-1:0] out_second
);
    localparam integer TAG_LSB   = 0;
    localparam integer KEY_LSB  = TAG_WIDTH;
    localparam integer SLOT_LSB = KEY_WIDTH + TAG_WIDTH;
    localparam integer VALID_BIT = SLOT_LSB + SLOT_WIDTH;
    function automatic reg compare_before;
        input [REC_WIDTH-1:0] lhs;
        input [REC_WIDTH-1:0] rhs;
        input                 direction;
        reg                   lhs_valid;
        reg                   rhs_valid;
        reg [SLOT_WIDTH-1:0]  lhs_slot;
        reg [SLOT_WIDTH-1:0]  rhs_slot;
        reg [KEY_WIDTH-1:0]   lhs_key;
        reg [KEY_WIDTH-1:0]   rhs_key;
        begin
            lhs_valid = lhs[VALID_BIT];
            rhs_valid = rhs[VALID_BIT];
            lhs_slot  = lhs[SLOT_LSB +: SLOT_WIDTH];
            rhs_slot  = rhs[SLOT_LSB +: SLOT_WIDTH];
            lhs_key   = lhs[KEY_LSB +: KEY_WIDTH];
            rhs_key   = rhs[KEY_LSB +: KEY_WIDTH];

            if (lhs_valid && !rhs_valid)
                compare_before = 1'b1;
            else if (!lhs_valid && rhs_valid)
                compare_before = 1'b0;
            else if (!lhs_valid)
                compare_before = lhs_slot < rhs_slot;
            else if (lhs_key != rhs_key)
                compare_before = direction ? (lhs_key > rhs_key)
                                            : (lhs_key < rhs_key);
            else
                compare_before = lhs_slot < rhs_slot;
        end
    endfunction

    wire first_is_a = compare_before(a, b, sort_dir);

    assign out_first  = first_is_a ? a : b;
    assign out_second = first_is_a ? b : a;
endmodule
