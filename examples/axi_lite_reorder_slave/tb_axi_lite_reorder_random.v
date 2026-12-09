// Deterministic randomized interleaving test for axi_lite_reorder_slave.
// The AW and W drivers each preserve command order, so the DUT's FIFO-head
// pairing must associate the k-th accepted address with the k-th accepted data.
// A byte-accurate reference memory checks every transaction by readback.

module tb_axi_lite_reorder_random #(
    parameter integer SEED = 1,
    parameter integer TXN_COUNT = 24,
    parameter integer MEM_ADDR_BITS = 10
) (
    input  wire clk,
    input  wire rst,
    output reg  test_done,
    output reg  test_pass
);

    localparam integer STRB_WIDTH = 4;
    localparam integer MEM_BYTES = 1 << MEM_ADDR_BITS;
    localparam integer MEM_MASK = MEM_BYTES - 1;

    wire [31:0] awaddr;
    wire        awvalid;
    wire        awready;
    wire [31:0] wdata;
    wire [3:0]  wstrb;
    wire        wvalid;
    wire        wready;
    wire [1:0]  bresp;
    wire        bvalid;
    reg         bready;
    wire [31:0] araddr;
    wire        arvalid;
    wire        arready;
    wire [31:0] rdata;
    wire [1:0]  rresp;
    wire        rvalid;
    reg         rready;
    wire        write_commit;

    reg [31:0] tx_addr [0:TXN_COUNT-1];
    reg [31:0] tx_data [0:TXN_COUNT-1];
    reg [3:0]  tx_strb [0:TXN_COUNT-1];
    reg [7:0]  aw_gap [0:TXN_COUNT-1];
    reg [7:0]  w_gap [0:TXN_COUNT-1];
    reg [7:0]  ref_memory [0:MEM_BYTES-1];

    reg [31:0] lfsr;
    reg [15:0] cycle_count;
    reg         drain_mode;
    reg         read_phase;

    reg [5:0] commit_index;
    reg [5:0] b_count;
    reg [31:0] error_count;

    function [31:0] prng_next;
        input [31:0] value;
        reg [31:0] x;
        begin
            x = value;
            x = x ^ (x << 13);
            x = x ^ (x >> 17);
            x = x ^ (x << 5);
            prng_next = x;
        end
    endfunction

    function [31:0] reference_read;
        input [31:0] address;
        integer lane;
        reg [31:0] result;
        begin
            result = 32'd0;
            for (lane = 0; lane < STRB_WIDTH; lane = lane + 1) begin
                result[lane*8 +: 8] =
                    ref_memory[(address + lane) & MEM_MASK];
            end
            reference_read = result;
        end
    endfunction

    integer init_index;
    integer write_lane;
    reg [31:0] seed_state;
    initial begin
        seed_state = SEED;
        for (init_index = 0; init_index < MEM_BYTES; init_index = init_index + 1)
            ref_memory[init_index] = 8'd0;
        for (init_index = 0; init_index < TXN_COUNT; init_index = init_index + 1) begin
            seed_state = prng_next(seed_state);
            tx_addr[init_index] = seed_state % (MEM_BYTES - 8);
            seed_state = prng_next(seed_state);
            tx_data[init_index] = seed_state;
            seed_state = prng_next(seed_state);
            tx_strb[init_index] = seed_state[3:0] | 4'b0001;
            seed_state = prng_next(seed_state);
            aw_gap[init_index] = seed_state[7:0] % 8'd45;
            seed_state = prng_next(seed_state);
            w_gap[init_index]  = seed_state[7:0] % 8'd18;
        end
    end

    always @(posedge clk) begin
        if (rst) begin
            cycle_count <= 16'd0;
            lfsr <= SEED[31:0] ^ 32'h1234_5678;
        end else begin
            cycle_count <= cycle_count + 16'd1;
            lfsr <= prng_next(lfsr);
        end
    end

    always @(posedge clk) begin
        if (rst)
            bready <= 1'b1;
        else if (drain_mode)
            bready <= 1'b1;
        else
            bready <= lfsr[0] || lfsr[1];
    end

    always @(posedge clk) rready <= 1'b1;

    // AW driver with per-command random gaps.
    reg [5:0] aw_index;
    reg [2:0] aw_state;
    reg [7:0] aw_gap_left;
    reg       awvalid_r;
    reg [31:0] awaddr_r;
    localparam AW_IDLE = 3'd0;
    localparam AW_GAP  = 3'd1;
    localparam AW_HS   = 3'd2;

    assign awaddr = awaddr_r;
    assign awvalid = awvalid_r;

    always @(posedge clk) begin
        if (rst) begin
            aw_index <= 6'd0;
            aw_state <= AW_IDLE;
            aw_gap_left <= 8'd0;
            awvalid_r <= 1'b0;
            awaddr_r <= 32'd0;
        end else begin
            case (aw_state)
                AW_IDLE: begin
                    awvalid_r <= 1'b0;
                    if (aw_index < TXN_COUNT[5:0]) begin
                        awaddr_r <= tx_addr[aw_index];
                        aw_gap_left <= aw_gap[aw_index];
                        aw_state <= AW_GAP;
                    end
                end
                AW_GAP: begin
                    if (aw_gap_left == 8'd0) begin
                        awvalid_r <= 1'b1;
                        aw_state <= AW_HS;
                    end else begin
                        aw_gap_left <= aw_gap_left - 8'd1;
                    end
                end
                AW_HS: begin
                    if (awvalid_r && awready) begin
                        awvalid_r <= 1'b0;
                        aw_index <= aw_index + 6'd1;
                        aw_state <= AW_IDLE;
                    end
                end
                default: aw_state <= AW_IDLE;
            endcase
        end
    end

    // W driver with shorter gaps, frequently sending data first.
    reg [5:0] w_index;
    reg [2:0] w_state;
    reg [7:0] w_gap_left;
    reg       wvalid_r;
    reg [31:0] wdata_r;
    reg [3:0]  wstrb_r;
    localparam W_IDLE = 3'd0;
    localparam W_GAP  = 3'd1;
    localparam W_HS   = 3'd2;

    assign wdata = wdata_r;
    assign wstrb = wstrb_r;
    assign wvalid = wvalid_r;

    always @(posedge clk) begin
        if (rst) begin
            w_index <= 6'd0;
            w_state <= W_IDLE;
            w_gap_left <= 8'd0;
            wvalid_r <= 1'b0;
            wdata_r <= 32'd0;
            wstrb_r <= 4'd0;
        end else begin
            case (w_state)
                W_IDLE: begin
                    wvalid_r <= 1'b0;
                    if (w_index < TXN_COUNT[5:0]) begin
                        wdata_r <= tx_data[w_index];
                        wstrb_r <= tx_strb[w_index];
                        w_gap_left <= w_gap[w_index];
                        w_state <= W_GAP;
                    end
                end
                W_GAP: begin
                    if (w_gap_left == 8'd0) begin
                        wvalid_r <= 1'b1;
                        w_state <= W_HS;
                    end else begin
                        w_gap_left <= w_gap_left - 8'd1;
                    end
                end
                W_HS: begin
                    if (wvalid_r && wready) begin
                        wvalid_r <= 1'b0;
                        w_index <= w_index + 6'd1;
                        w_state <= W_IDLE;
                    end
                end
                default: w_state <= W_IDLE;
            endcase
        end
    end

    // Readback sequencer: one read at a time after all writes drain.
    reg [5:0] read_index;
    reg [2:0] ar_state;
    reg       arvalid_r;
    reg [31:0] araddr_r;
    localparam AR_IDLE = 3'd0;
    localparam AR_HS   = 3'd1;
    localparam AR_RD   = 3'd2;

    assign araddr = araddr_r;
    assign arvalid = arvalid_r;

    always @(posedge clk) begin
        if (rst) begin
            read_index <= 6'd0;
            ar_state <= AR_IDLE;
            arvalid_r <= 1'b0;
            araddr_r <= 32'd0;
            error_count <= 32'd0;
        end else begin
            case (ar_state)
                AR_IDLE: begin
                    arvalid_r <= 1'b0;
                    if (read_phase && read_index < TXN_COUNT[5:0]) begin
                        araddr_r <= tx_addr[read_index];
                        arvalid_r <= 1'b1;
                        ar_state <= AR_HS;
                    end
                end
                AR_HS: begin
                    if (arvalid_r && arready) begin
                        arvalid_r <= 1'b0;
                        ar_state <= AR_RD;
                    end
                end
                AR_RD: begin
                    if (rvalid && rready) begin
                        if (rdata !== reference_read(tx_addr[read_index])) begin
                            error_count <= error_count + 32'd1;
                            $display("RANDOM_READ_MISMATCH seed=%0d index=%0d addr=%08x got=%08x expected=%08x",
                                     SEED, read_index, tx_addr[read_index],
                                     rdata, reference_read(tx_addr[read_index]));
                        end
                        read_index <= read_index + 6'd1;
                        ar_state <= AR_IDLE;
                    end
                end
                default: ar_state <= AR_IDLE;
            endcase
        end
    end

    axi_lite_reorder_slave #(
        .DATA_WIDTH(32),
        .ADDR_WIDTH(32),
        .MEM_ADDR_BITS(MEM_ADDR_BITS),
        .QUEUE_ADDR_BITS(2)
    ) dut (
        .clk(clk),
        .rst(rst),
        .awaddr(awaddr),
        .awvalid(awvalid),
        .awready(awready),
        .wdata(wdata),
        .wstrb(wstrb),
        .wvalid(wvalid),
        .wready(wready),
        .bresp(bresp),
        .bvalid(bvalid),
        .bready(bready),
        .araddr(araddr),
        .arvalid(arvalid),
        .arready(arready),
        .rdata(rdata),
        .rresp(rresp),
        .rvalid(rvalid),
        .rready(rready),
        .write_commit(write_commit)
    );

    always @(posedge clk) begin
        if (rst) begin
            commit_index <= 6'd0;
            b_count <= 6'd0;
        end else begin
            if (write_commit) begin
                for (write_lane = 0; write_lane < STRB_WIDTH; write_lane = write_lane + 1) begin
                    if (tx_strb[commit_index][write_lane]) begin
                        ref_memory[(tx_addr[commit_index] + write_lane) & MEM_MASK] <=
                            tx_data[commit_index][write_lane*8 +: 8];
                    end
                end
                commit_index <= commit_index + 6'd1;
            end
            if (bvalid && bready)
                b_count <= b_count + 6'd1;
        end
    end

    localparam MAIN_RUN   = 2'd0;
    localparam MAIN_DRAIN = 2'd1;
    localparam MAIN_READ  = 2'd2;
    localparam MAIN_DONE  = 2'd3;
    localparam MAIN_FINISH = 3'd4;
    reg [2:0] main_state;

    always @(posedge clk) begin
        if (rst) begin
            main_state <= MAIN_RUN;
            drain_mode <= 1'b0;
            read_phase <= 1'b0;
            test_done <= 1'b0;
            test_pass <= 1'b0;
        end else begin
            case (main_state)
                MAIN_RUN: begin
                    if ((aw_index == TXN_COUNT[5:0]) &&
                        (w_index == TXN_COUNT[5:0])) begin
                        drain_mode <= 1'b1;
                        main_state <= MAIN_DRAIN;
                    end
                end
                MAIN_DRAIN: begin
                    if (b_count == TXN_COUNT[5:0]) begin
                        read_phase <= 1'b1;
                        main_state <= MAIN_READ;
                    end
                end
                MAIN_READ: begin
                    if (read_index == TXN_COUNT[5:0]) begin
                        main_state <= MAIN_DONE;
                    end
                end
                MAIN_DONE: begin
                    $display("RANDOM_RECORD seed=%0d txn=%0d commits=%0d b=%0d reads=%0d errors=%0d",
                             SEED, TXN_COUNT, commit_index, b_count,
                             read_index, error_count);
                    if ((commit_index == TXN_COUNT[5:0]) &&
                        (b_count == TXN_COUNT[5:0]) &&
                        (read_index == TXN_COUNT[5:0]) &&
                        (error_count == 32'd0)) begin
                        test_pass <= 1'b1;
                        $display("RANDOM_PASS seed=%0d", SEED);
                    end else begin
                        test_pass <= 1'b0;
                        $display("RANDOM_FAIL seed=%0d", SEED);
                    end
                    test_done <= 1'b1;
                    main_state <= MAIN_FINISH;
                end
                MAIN_FINISH: begin
                    test_done <= 1'b1;
                end
                default: main_state <= MAIN_RUN;
            endcase
        end
    end

endmodule
