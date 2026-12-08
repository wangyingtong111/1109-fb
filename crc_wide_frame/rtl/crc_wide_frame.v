// Wide-word CRC frame engine with an explicit partial final byte count.
//
// Byte-lane convention: s_data[8*b +: 8] is payload byte b in transmission
// order, starting with lane 0.  A normal non-final word always contains
// DATA_BYTES valid bytes.  On the final word, s_tail_bytes gives the number
// of valid low lanes (1..DATA_BYTES); value zero is accepted as the legacy
// full-word final convention.  An empty frame is an accepted s_valid beat with
// s_start=1 and s_empty=1 and no data word.
//
// The CRC state register is instantiated once.  Tail length only selects how
// many unrolled byte steps feed the same next-state combinational function;
// it never creates a separate CRC state register per tail length.

`timescale 1ns / 1ps

module crc_wide_frame #(
    parameter integer DATA_WIDTH = 32,
    parameter integer CRC_WIDTH = 16,
    parameter [CRC_WIDTH-1:0] POLY = 16'h8005,
    parameter [CRC_WIDTH-1:0] INIT = 16'h0000,
    parameter REFLECT_IN = 1'b1,
    parameter REFLECT_OUT = 1'b1,
    parameter [CRC_WIDTH-1:0] XOR_OUT = 16'h0000,
    parameter integer FRAME_ID_WIDTH = 8,
    parameter integer TAIL_COUNT_WIDTH = 3
) (
    input  wire                         clk,
    input  wire                         reset,

    input  wire [FRAME_ID_WIDTH-1:0]    s_frame_id,
    input  wire                         s_valid,
    input  wire                         s_start,
    input  wire                         s_last,
    input  wire                         s_empty,
    input  wire [DATA_WIDTH-1:0]        s_data,
    input  wire [TAIL_COUNT_WIDTH-1:0]  s_tail_bytes,
    output wire                         s_ready,

    output wire [CRC_WIDTH-1:0]         crc_state,
    output reg  [CRC_WIDTH-1:0]         m_crc,
    output reg                          m_result_valid,
    output reg  [FRAME_ID_WIDTH-1:0]     m_result_id,
    output reg                          m_result_empty,
    output reg  [7:0]                   m_result_seq,
    input  wire                         m_result_ready,
    output wire                         m_result_held,
    output wire                         m_frame_active
);

    localparam integer DATA_BYTES = DATA_WIDTH / 8;
    localparam [TAIL_COUNT_WIDTH-1:0] FULL_TAIL_COUNT = DATA_BYTES[TAIL_COUNT_WIDTH-1:0];

    function [7:0] reflect_byte;
        input [7:0] value;
        integer bit_index;
        begin
            for (bit_index = 0; bit_index < 8; bit_index = bit_index + 1) begin
                reflect_byte[bit_index] = value[7 - bit_index];
            end
        end
    endfunction

    function [CRC_WIDTH-1:0] reflect_crc;
        input [CRC_WIDTH-1:0] value;
        integer bit_index;
        begin
            for (bit_index = 0; bit_index < CRC_WIDTH; bit_index = bit_index + 1) begin
                reflect_crc[bit_index] = value[CRC_WIDTH - 1 - bit_index];
            end
        end
    endfunction

    function [CRC_WIDTH-1:0] crc_byte_step;
        input [CRC_WIDTH-1:0] state;
        input [7:0]           byte_value;
        integer bit_index;
        reg [CRC_WIDTH-1:0]   next_state;
        reg [CRC_WIDTH-1:0]   aligned_byte;
        begin
            aligned_byte = {byte_value, {(CRC_WIDTH - 8) {1'b0}}};
            next_state   = state ^ aligned_byte;

            for (bit_index = 0; bit_index < 8; bit_index = bit_index + 1) begin
                if (next_state[CRC_WIDTH-1]) begin
                    next_state = (next_state << 1) ^ POLY;
                end else begin
                    next_state = next_state << 1;
                end
            end
            crc_byte_step = next_state;
        end
    endfunction

    function [CRC_WIDTH-1:0] crc_word_update;
        input [CRC_WIDTH-1:0]            state;
        input [DATA_WIDTH-1:0]           word;
        input [TAIL_COUNT_WIDTH-1:0]     tail_count;
        integer lane;
        reg [CRC_WIDTH-1:0]              current_state;
        reg [7:0]                        lane_byte;
        reg [7:0]                        processed_byte;
        begin
            current_state = state;

            for (lane = 0; lane < DATA_BYTES; lane = lane + 1) begin
                if (lane < tail_count) begin
                    lane_byte      = word[lane*8 +: 8];
                    processed_byte = REFLECT_IN ? reflect_byte(lane_byte) : lane_byte;
                    current_state  = crc_byte_step(current_state, processed_byte);
                end
            end
            crc_word_update = current_state;
        end
    endfunction

    function [CRC_WIDTH-1:0] format_crc;
        input [CRC_WIDTH-1:0] raw_crc;
        reg [CRC_WIDTH-1:0]   reflected_crc;
        begin
            reflected_crc = REFLECT_OUT ? reflect_crc(raw_crc) : raw_crc;
            format_crc    = reflected_crc ^ XOR_OUT;
        end
    endfunction

    reg [CRC_WIDTH-1:0]     crc_reg;
    reg [FRAME_ID_WIDTH-1:0] frame_id_reg;
    reg                     frame_active_reg;

    wire result_handshake = m_result_valid && m_result_ready;

    // The single result slot is held until the stop-and-wait receiver takes it.
    // A new frame start is not accepted while that slot is occupied and the
    // receiver has not yet asserted m_result_ready.
    assign s_ready = !m_result_valid || m_result_ready;

    wire accepted_beat   = s_valid && s_ready;
    wire start_beat      = accepted_beat && s_start;
    wire data_beat       = accepted_beat && !s_empty;
    wire final_data_beat = data_beat && s_last;
    wire empty_beat      = accepted_beat && s_empty && s_start;
    wire frame_complete  = final_data_beat || empty_beat;

    wire [TAIL_COUNT_WIDTH-1:0] effective_tail;
    assign effective_tail =
        (s_last && (s_tail_bytes == {TAIL_COUNT_WIDTH{1'b0}})) ?
            FULL_TAIL_COUNT :
        s_last ? s_tail_bytes :
            FULL_TAIL_COUNT;

    wire [CRC_WIDTH-1:0] crc_source = start_beat ? INIT : crc_reg;
    wire [CRC_WIDTH-1:0] crc_next   =
        crc_word_update(crc_source, s_data, effective_tail);
    wire [CRC_WIDTH-1:0] final_raw_crc = empty_beat ? INIT : crc_next;
    wire [CRC_WIDTH-1:0] completed_crc = format_crc(final_raw_crc);

    assign crc_state       = crc_reg;
    assign m_result_held   = m_result_valid && !m_result_ready;
    assign m_frame_active  = frame_active_reg;

    always @(posedge clk) begin
        if (reset) begin
            crc_reg           <= INIT;
            frame_id_reg      <= {FRAME_ID_WIDTH{1'b0}};
            frame_active_reg  <= 1'b0;
            m_crc             <= format_crc(INIT);
            m_result_valid    <= 1'b0;
            m_result_id       <= {FRAME_ID_WIDTH{1'b0}};
            m_result_empty    <= 1'b0;
            m_result_seq      <= 8'd0;
        end else begin
            if (accepted_beat) begin
                if (s_start) begin
                    frame_id_reg <= s_frame_id;
                end
                if (data_beat) begin
                    crc_reg <= crc_next;
                end else if (start_beat) begin
                    crc_reg <= INIT;
                end
                if (start_beat) begin
                    frame_active_reg <= 1'b1;
                end
                if (frame_complete) begin
                    frame_active_reg <= 1'b0;
                end
            end

            if (frame_complete) begin
                m_crc          <= completed_crc;
                m_result_valid <= 1'b1;
                m_result_id    <= s_start ? s_frame_id : frame_id_reg;
                m_result_empty <= empty_beat;
                m_result_seq   <= m_result_seq + 8'd1;
            end else if (result_handshake) begin
                m_result_valid <= 1'b0;
            end
        end
    end

endmodule
