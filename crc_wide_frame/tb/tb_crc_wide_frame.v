`timescale 1ns / 1ps

module tb_crc_wide_frame;

    localparam integer DATA_WIDTH = 32;
    localparam integer FRAME_ID_WIDTH = 8;
    localparam integer TAIL_COUNT_WIDTH = 3;
    localparam integer MEM_DEPTH = 256;

`ifdef CRC_CFG_ARC
    localparam integer CRC_WIDTH = 16;
    localparam [CRC_WIDTH-1:0] CRC_POLY = 16'h8005;
    localparam [CRC_WIDTH-1:0] CRC_INIT = 16'h0000;
    localparam CRC_REFLECT_IN = 1'b1;
    localparam CRC_REFLECT_OUT = 1'b1;
    localparam [CRC_WIDTH-1:0] CRC_XOR_OUT = 16'h0000;
`elsif CRC_CFG_CCITT_FALSE
    localparam integer CRC_WIDTH = 16;
    localparam [CRC_WIDTH-1:0] CRC_POLY = 16'h1021;
    localparam [CRC_WIDTH-1:0] CRC_INIT = 16'hffff;
    localparam CRC_REFLECT_IN = 1'b0;
    localparam CRC_REFLECT_OUT = 1'b0;
    localparam [CRC_WIDTH-1:0] CRC_XOR_OUT = 16'h0000;
`else
    // The Python runner always selects one known catalogue configuration.
    localparam integer CRC_WIDTH = 16;
    localparam [CRC_WIDTH-1:0] CRC_POLY = 16'h8005;
    localparam [CRC_WIDTH-1:0] CRC_INIT = 16'h0000;
    localparam CRC_REFLECT_IN = 1'b1;
    localparam CRC_REFLECT_OUT = 1'b1;
    localparam [CRC_WIDTH-1:0] CRC_XOR_OUT = 16'h0000;
`endif

    reg clk;
    reg reset;

    reg [63:0] command;
    reg [63:0] command_mem [0:MEM_DEPTH-1];

    wire [FRAME_ID_WIDTH-1:0] s_frame_id = command[15:8];
    wire                      s_valid     = command[0];
    wire                      s_start     = command[1];
    wire                      s_last      = command[2];
    wire                      s_empty     = command[3];
    wire                      m_result_ready = command[4];
    wire [TAIL_COUNT_WIDTH-1:0] s_tail_bytes = command[18:16];
    wire [DATA_WIDTH-1:0]      s_data       = command[63:32];

    wire                      s_ready;
    wire [CRC_WIDTH-1:0]      crc_state;
    wire [CRC_WIDTH-1:0]      m_crc;
    wire                      m_result_valid;
    wire [FRAME_ID_WIDTH-1:0] m_result_id;
    wire                      m_result_empty;
    wire [7:0]                m_result_seq;
    wire                      m_result_held;
    wire                      m_frame_active;

    integer trace_fd;
    integer cycle_index;
    integer error_count;
    reg [7:0] last_logged_seq;

    initial clk = 1'b0;
    always #5 clk = ~clk;

    crc_wide_frame #(
        .DATA_WIDTH(DATA_WIDTH),
        .CRC_WIDTH(CRC_WIDTH),
        .POLY(CRC_POLY),
        .INIT(CRC_INIT),
        .REFLECT_IN(CRC_REFLECT_IN),
        .REFLECT_OUT(CRC_REFLECT_OUT),
        .XOR_OUT(CRC_XOR_OUT),
        .FRAME_ID_WIDTH(FRAME_ID_WIDTH),
        .TAIL_COUNT_WIDTH(TAIL_COUNT_WIDTH)
    ) dut (
        .clk(clk),
        .reset(reset),
        .s_frame_id(s_frame_id),
        .s_valid(s_valid),
        .s_start(s_start),
        .s_last(s_last),
        .s_empty(s_empty),
        .s_data(s_data),
        .s_tail_bytes(s_tail_bytes),
        .s_ready(s_ready),
        .crc_state(crc_state),
        .m_crc(m_crc),
        .m_result_valid(m_result_valid),
        .m_result_id(m_result_id),
        .m_result_empty(m_result_empty),
        .m_result_seq(m_result_seq),
        .m_result_ready(m_result_ready),
        .m_result_held(m_result_held),
        .m_frame_active(m_frame_active)
    );

    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, tb_crc_wide_frame);
    end

    initial begin
        trace_fd = $fopen("trace.log", "w");
        error_count = 0;
        last_logged_seq = 8'd0;
        reset = 1'b1;
        command = 64'd0;

        $readmemh("scenario.hex", command_mem);

        repeat (3) @(posedge clk);
        @(negedge clk);
        reset = 1'b0;

        for (cycle_index = 0; cycle_index < MEM_DEPTH; cycle_index = cycle_index + 1) begin
            command = command_mem[cycle_index];
            @(negedge clk);
        end

        command = 64'h00000000_00000010; // bit 4: keep result_ready high
        repeat (24) @(posedge clk);

        $fclose(trace_fd);
        if (error_count != 0) begin
            $display("TB_FAILED errors=%0d", error_count);
            $finish(1);
        end
        $display("TB_PASS cycle_count=%0d result_seq=%0d", MEM_DEPTH, m_result_seq);
        $finish(0);
    end

    always @(posedge clk) begin
        if (!reset) begin
            if (s_valid && s_ready && s_last && !s_empty &&
                (s_tail_bytes > 3'd4 || s_tail_bytes == 3'd0)) begin
                // Zero is the documented legacy full-word encoding; only
                // values above DATA_BYTES are invalid.
                if (s_tail_bytes > 3'd4) begin
                    error_count = error_count + 1;
                    $display("TB_ERROR invalid tail count %0d at cycle %0d",
                             s_tail_bytes, cycle_index);
                end
            end

            if (m_result_valid && m_result_seq !== last_logged_seq) begin
                last_logged_seq <= m_result_seq;
                $fdisplay(trace_fd,
                    "RESULT time_ns=%0t cycle=%0d seq=%0d id=%0d crc=%04h empty=%0d held=%0d ready=%0d",
                    $time, cycle_index, m_result_seq, m_result_id, m_crc,
                    m_result_empty, m_result_held, m_result_ready);
            end
        end
    end

    initial begin
        #2_000_000;
        $display("TB_TIMEOUT");
        $finish(2);
    end

endmodule
