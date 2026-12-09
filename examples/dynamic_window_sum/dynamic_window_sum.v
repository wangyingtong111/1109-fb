`timescale 1ns / 1ps

module dynamic_window_sum #(
    parameter integer DATA_WIDTH = 16,
    parameter integer MAX_WINDOW = 8,
    parameter integer TAG_WIDTH = 4,
    parameter integer ROUND_WIDTH = 4,
    parameter integer OUTPUT_FIFO_DEPTH = 8,
    parameter integer WINDOW_WIDTH = $clog2(MAX_WINDOW + 1),
    parameter integer FIFO_ADDR_WIDTH =
        ($clog2(OUTPUT_FIFO_DEPTH) < 1) ? 1 : $clog2(OUTPUT_FIFO_DEPTH),
    parameter integer FIFO_COUNT_WIDTH = $clog2(OUTPUT_FIFO_DEPTH + 1),
    parameter integer ACC_WIDTH = DATA_WIDTH + WINDOW_WIDTH,
    parameter integer SUM_WIDTH = ACC_WIDTH
) (
    input wire clk,
    input wire rst,

    input wire [DATA_WIDTH-1:0] sample_data,
    input wire sample_valid,
    output wire sample_ready,

    input wire [WINDOW_WIDTH-1:0] window_len,
    input wire [TAG_WIDTH-1:0] config_tag,
    input wire round_reset,
    input wire status_clear,

    output wire [SUM_WIDTH-1:0] result_sum,
    output wire [WINDOW_WIDTH-1:0] result_window,
    output wire [WINDOW_WIDTH-1:0] result_count,
    output wire [TAG_WIDTH-1:0] result_tag,
    output wire [ROUND_WIDTH-1:0] result_round,
    output wire result_overflow,
    output wire result_valid,
    input wire result_ready,

    output wire overflow_sticky,
    output wire [WINDOW_WIDTH-1:0] sample_count,
    output wire [WINDOW_WIDTH-1:0] active_window,
    output wire [FIFO_COUNT_WIDTH-1:0] output_count,
    output wire [ROUND_WIDTH-1:0] round_current
);

    localparam [WINDOW_WIDTH-1:0] MAX_WINDOW_VALUE = MAX_WINDOW;

    reg [DATA_WIDTH-1:0] sample_memory [0:MAX_WINDOW-1];
    reg [WINDOW_WIDTH-1:0] sample_write_ptr;
    reg [WINDOW_WIDTH-1:0] stored_sample_count;

    reg [ROUND_WIDTH-1:0] round_id;
    reg overflow_sticky_reg;

    reg [SUM_WIDTH-1:0] result_fifo_sum [0:OUTPUT_FIFO_DEPTH-1];
    reg [WINDOW_WIDTH-1:0] result_fifo_window [0:OUTPUT_FIFO_DEPTH-1];
    reg [WINDOW_WIDTH-1:0] result_fifo_count [0:OUTPUT_FIFO_DEPTH-1];
    reg [TAG_WIDTH-1:0] result_fifo_tag [0:OUTPUT_FIFO_DEPTH-1];
    reg [ROUND_WIDTH-1:0] result_fifo_round [0:OUTPUT_FIFO_DEPTH-1];
    reg result_fifo_overflow [0:OUTPUT_FIFO_DEPTH-1];

    reg [FIFO_ADDR_WIDTH-1:0] fifo_write_ptr;
    reg [FIFO_ADDR_WIDTH-1:0] fifo_read_ptr;
    reg [FIFO_COUNT_WIDTH-1:0] fifo_count;

    wire [WINDOW_WIDTH-1:0] effective_window;
    wire [WINDOW_WIDTH-1:0] available_count;
    wire output_pop;
    wire fifo_full;
    wire fifo_push_allowed;
    wire sample_accept;

    reg [ACC_WIDTH-1:0] exact_window_sum;
    reg [SUM_WIDTH-1:0] result_sum_next;
    reg [WINDOW_WIDTH-1:0] result_window_next;
    reg [WINDOW_WIDTH-1:0] result_count_next;
    reg result_overflow_next;

    integer sum_index;
    integer memory_address;

    assign effective_window =
        (window_len == {WINDOW_WIDTH{1'b0}}) ? 1'b1 :
        (window_len > MAX_WINDOW) ? MAX_WINDOW_VALUE :
        window_len;

    assign available_count =
        (stored_sample_count >= MAX_WINDOW_VALUE) ?
        MAX_WINDOW_VALUE :
        (stored_sample_count + 1'b1);

    assign fifo_full = (fifo_count == OUTPUT_FIFO_DEPTH);
    assign output_pop = result_valid && result_ready;
    assign fifo_push_allowed = !fifo_full || output_pop;
    assign sample_ready = !rst && !round_reset && fifo_push_allowed;
    assign sample_accept = sample_valid && sample_ready;

    assign result_sum = result_fifo_sum[fifo_read_ptr];
    assign result_window = result_fifo_window[fifo_read_ptr];
    assign result_count = result_fifo_count[fifo_read_ptr];
    assign result_tag = result_fifo_tag[fifo_read_ptr];
    assign result_round = result_fifo_round[fifo_read_ptr];
    assign result_overflow = result_fifo_overflow[fifo_read_ptr];
    assign result_valid = (fifo_count != {FIFO_COUNT_WIDTH{1'b0}});

    assign overflow_sticky = overflow_sticky_reg;
    assign sample_count = stored_sample_count;
    assign active_window = effective_window;
    assign output_count = fifo_count;
    assign round_current = round_id;

    always @* begin
        exact_window_sum = {ACC_WIDTH{1'b0}};
        result_window_next = effective_window;
        if (effective_window < available_count) begin
            result_count_next = effective_window;
        end else begin
            result_count_next = available_count;
        end
        result_overflow_next = 1'b0;
        result_sum_next = {SUM_WIDTH{1'b0}};
        memory_address = 0;

        for (sum_index = 0; sum_index < MAX_WINDOW; sum_index = sum_index + 1) begin
            if ((sum_index < effective_window) &&
                (sum_index < available_count)) begin
                if (sum_index == 0) begin
                    exact_window_sum =
                        exact_window_sum +
                        {{(ACC_WIDTH-DATA_WIDTH){1'b0}}, sample_data};
                end else begin
                    memory_address = sample_write_ptr + MAX_WINDOW - sum_index;
                    if (memory_address >= MAX_WINDOW) begin
                        memory_address = memory_address - MAX_WINDOW;
                    end
                    exact_window_sum =
                        exact_window_sum +
                        {{(ACC_WIDTH-DATA_WIDTH){1'b0}},
                         sample_memory[memory_address]};
                end
            end
        end

        result_sum_next = exact_window_sum;
        if (SUM_WIDTH < ACC_WIDTH) begin
            result_overflow_next =
                (exact_window_sum >> SUM_WIDTH) != {ACC_WIDTH{1'b0}};
        end
    end

    always @(posedge clk) begin
        if (rst) begin
            sample_write_ptr <= {WINDOW_WIDTH{1'b0}};
            stored_sample_count <= {WINDOW_WIDTH{1'b0}};
            round_id <= {{(ROUND_WIDTH-1){1'b0}}, 1'b1};
            overflow_sticky_reg <= 1'b0;

            fifo_write_ptr <= {FIFO_ADDR_WIDTH{1'b0}};
            fifo_read_ptr <= {FIFO_ADDR_WIDTH{1'b0}};
            fifo_count <= {FIFO_COUNT_WIDTH{1'b0}};
        end else begin
            if (sample_accept) begin
                sample_memory[sample_write_ptr] <= sample_data;

                if (sample_write_ptr == MAX_WINDOW_VALUE - 1'b1) begin
                    sample_write_ptr <= {WINDOW_WIDTH{1'b0}};
                end else begin
                    sample_write_ptr <= sample_write_ptr + 1'b1;
                end

                if (stored_sample_count >= MAX_WINDOW_VALUE) begin
                    stored_sample_count <= MAX_WINDOW_VALUE;
                end else begin
                    stored_sample_count <= stored_sample_count + 1'b1;
                end

                result_fifo_sum[fifo_write_ptr] <= result_sum_next;
                result_fifo_window[fifo_write_ptr] <= result_window_next;
                result_fifo_count[fifo_write_ptr] <= result_count_next;
                result_fifo_tag[fifo_write_ptr] <= config_tag;
                result_fifo_round[fifo_write_ptr] <= round_id;
                result_fifo_overflow[fifo_write_ptr] <= result_overflow_next;

                if (fifo_write_ptr == OUTPUT_FIFO_DEPTH - 1) begin
                    fifo_write_ptr <= {FIFO_ADDR_WIDTH{1'b0}};
                end else begin
                    fifo_write_ptr <= fifo_write_ptr + 1'b1;
                end
            end

            if (output_pop) begin
                if (fifo_read_ptr == OUTPUT_FIFO_DEPTH - 1) begin
                    fifo_read_ptr <= {FIFO_ADDR_WIDTH{1'b0}};
                end else begin
                    fifo_read_ptr <= fifo_read_ptr + 1'b1;
                end
            end

            if (sample_accept && output_pop) begin
                fifo_count <= fifo_count;
            end else if (sample_accept) begin
                fifo_count <= fifo_count + 1'b1;
            end else if (output_pop) begin
                fifo_count <= fifo_count - 1'b1;
            end

            if (round_reset) begin
                round_id <= round_id + 1'b1;
                sample_write_ptr <= {WINDOW_WIDTH{1'b0}};
                stored_sample_count <= {WINDOW_WIDTH{1'b0}};
            end

            if (status_clear) begin
                overflow_sticky_reg <= 1'b0;
            end else if (sample_accept && result_overflow_next) begin
                overflow_sticky_reg <= 1'b1;
            end
        end
    end

endmodule
