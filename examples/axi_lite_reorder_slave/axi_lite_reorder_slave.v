// Synthesizable AXI4-Lite slave with independent AW/W acceptance and
// arrival-order transaction reassociation.
//
// The AW and W channels have separate small FIFOs.  Heads are paired in the
// order in which the same channel's transfers were accepted.  A write storage
// operation and one B response are created only when both halves and the
// WSTRB mask are available and a response slot is free.  BVALID/RVALID are
// held by occupancy state until the corresponding ready handshake.

module axi_lite_reorder_slave #(
    parameter integer DATA_WIDTH      = 32,
    parameter integer ADDR_WIDTH     = 32,
    parameter integer MEM_ADDR_BITS   = 12,
    parameter integer QUEUE_ADDR_BITS = 2
) (
    input  wire                    clk,
    input  wire                    rst,

    // AXI4-Lite write address channel
    input  wire [ADDR_WIDTH-1:0]   awaddr,
    input  wire                    awvalid,
    output wire                    awready,

    // AXI4-Lite write data channel
    input  wire [DATA_WIDTH-1:0]   wdata,
    input  wire [DATA_WIDTH/8-1:0] wstrb,
    input  wire                    wvalid,
    output wire                    wready,

    // AXI4-Lite write response channel
    output wire [1:0]              bresp,
    output wire                    bvalid,
    input  wire                    bready,

    // AXI4-Lite read address channel
    input  wire [ADDR_WIDTH-1:0]   araddr,
    input  wire                    arvalid,
    output wire                    arready,

    // AXI4-Lite read data channel
    output wire [DATA_WIDTH-1:0]   rdata,
    output wire [1:0]              rresp,
    output wire                    rvalid,
    input  wire                    rready,

    // One-cycle pulse aligned with the actual paired byte-store action.
    output wire                    write_commit
);

    localparam integer STRB_WIDTH = DATA_WIDTH / 8;
    localparam integer QUEUE_DEPTH = 1 << QUEUE_ADDR_BITS;
    localparam integer COUNT_WIDTH = QUEUE_ADDR_BITS + 1;
    localparam integer MEM_BYTES  = 1 << MEM_ADDR_BITS;
    localparam integer MEM_MASK    = MEM_BYTES - 1;
    localparam [COUNT_WIDTH-1:0] QUEUE_COUNT = (1 << QUEUE_ADDR_BITS);

    reg [ADDR_WIDTH-1:0]    aw_queue [0:QUEUE_DEPTH-1];
    reg [DATA_WIDTH+STRB_WIDTH-1:0] w_queue [0:QUEUE_DEPTH-1];
    reg [ADDR_WIDTH-1:0]    ar_queue [0:QUEUE_DEPTH-1];
    reg [DATA_WIDTH-1:0]    r_queue [0:QUEUE_DEPTH-1];
    reg [7:0]               memory [0:MEM_BYTES-1];

    reg [QUEUE_ADDR_BITS-1:0] aw_head, aw_tail;
    reg [QUEUE_ADDR_BITS-1:0] w_head, w_tail;
    reg [QUEUE_ADDR_BITS-1:0] ar_head, ar_tail;
    reg [QUEUE_ADDR_BITS-1:0] r_head, r_tail;

    reg [COUNT_WIDTH-1:0] aw_count;
    reg [COUNT_WIDTH-1:0] w_count;
    reg [COUNT_WIDTH-1:0] b_count;
    reg [COUNT_WIDTH-1:0] ar_count;
    reg [COUNT_WIDTH-1:0] r_count;

    reg write_commit_r;

    wire aw_handshake = awvalid && awready;
    wire w_handshake  = wvalid && wready;
    wire ar_handshake = arvalid && arready;
    wire b_handshake  = bvalid && bready;
    wire r_handshake  = rvalid && rready;

    wire aw_empty = (aw_count == {COUNT_WIDTH{1'b0}});
    wire w_empty  = (w_count  == {COUNT_WIDTH{1'b0}});
    wire b_full   = (b_count  == QUEUE_COUNT);
    wire ar_full  = (ar_count == QUEUE_COUNT);
    wire r_full   = (r_count  == QUEUE_COUNT);

    assign wready  = (w_count < QUEUE_COUNT);
    assign arready = !ar_full;

    // The write-address queue has its own occupancy limit.
    wire aw_full = (aw_count == QUEUE_COUNT);
    assign awready = !aw_full;

    assign bvalid = (b_count != {COUNT_WIDTH{1'b0}});
    assign bresp  = 2'b00;

    assign rvalid = (r_count != {COUNT_WIDTH{1'b0}});
    assign rresp  = 2'b00;
    assign rdata  = r_queue[r_head];
    assign write_commit = write_commit_r;

    wire [ADDR_WIDTH-1:0] head_awaddr = aw_queue[aw_head];
    wire [STRB_WIDTH-1:0] head_wstrb =
        w_queue[w_head][DATA_WIDTH +: STRB_WIDTH];
    wire [DATA_WIDTH-1:0] head_wdata =
        w_queue[w_head][0 +: DATA_WIDTH];

    // Pair only when both transaction halves and response capacity exist.
    wire pair_fire = !aw_empty && !w_empty && !b_full;

    wire read_fire = (ar_count != {COUNT_WIDTH{1'b0}}) && !r_full;

    integer byte_index;
    reg [DATA_WIDTH-1:0] read_data;

    always @* begin
        read_data = {DATA_WIDTH{1'b0}};
        for (byte_index = 0; byte_index < STRB_WIDTH; byte_index = byte_index + 1) begin
            read_data[byte_index*8 +: 8] =
                memory[(ar_queue[ar_head] + byte_index) & MEM_MASK];
        end
    end

    always @(posedge clk) begin
        if (rst) begin
            aw_head <= {QUEUE_ADDR_BITS{1'b0}};
            aw_tail <= {QUEUE_ADDR_BITS{1'b0}};
            w_head  <= {QUEUE_ADDR_BITS{1'b0}};
            w_tail  <= {QUEUE_ADDR_BITS{1'b0}};
            ar_head <= {QUEUE_ADDR_BITS{1'b0}};
            ar_tail <= {QUEUE_ADDR_BITS{1'b0}};
            r_head  <= {QUEUE_ADDR_BITS{1'b0}};
            r_tail  <= {QUEUE_ADDR_BITS{1'b0}};

            aw_count <= {COUNT_WIDTH{1'b0}};
            w_count  <= {COUNT_WIDTH{1'b0}};
            b_count  <= {COUNT_WIDTH{1'b0}};
            ar_count <= {COUNT_WIDTH{1'b0}};
            r_count  <= {COUNT_WIDTH{1'b0}};

            write_commit_r <= 1'b0;
        end else begin
            write_commit_r <= pair_fire;

            // Write address queue.
            if (aw_handshake) begin
                aw_queue[aw_tail] <= awaddr;
                aw_tail <= aw_tail + 1'b1;
            end
            if (pair_fire) begin
                aw_head <= aw_head + 1'b1;
            end
            aw_count <= aw_count +
                        {{COUNT_WIDTH-1{1'b0}}, aw_handshake} -
                        {{COUNT_WIDTH-1{1'b0}}, pair_fire};

            // Write data queue, carrying the current byte mask with data.
            if (w_handshake) begin
                w_queue[w_tail] <= {wstrb, wdata};
                w_tail <= w_tail + 1'b1;
            end
            if (pair_fire) begin
                w_head <= w_head + 1'b1;
            end
            w_count <= w_count +
                       {{COUNT_WIDTH-1{1'b0}}, w_handshake} -
                       {{COUNT_WIDTH-1{1'b0}}, pair_fire};

            // Actual partial-byte store for the paired legal transaction.
            if (pair_fire) begin
                for (byte_index = 0; byte_index < STRB_WIDTH; byte_index = byte_index + 1) begin
                    if (head_wstrb[byte_index]) begin
                        memory[(head_awaddr + byte_index) & MEM_MASK] <=
                            head_wdata[byte_index*8 +: 8];
                    end
                end
            end

            // Write response occupancy: one response per paired transaction.
            b_count <= b_count +
                       {{COUNT_WIDTH-1{1'b0}}, pair_fire} -
                       {{COUNT_WIDTH-1{1'b0}}, b_handshake};

            // Read address queue and read data queue.
            if (ar_handshake) begin
                ar_queue[ar_tail] <= araddr;
                ar_tail <= ar_tail + 1'b1;
            end
            if (read_fire) begin
                ar_head <= ar_head + 1'b1;
                r_queue[r_tail] <= read_data;
                r_tail <= r_tail + 1'b1;
            end
            if (r_handshake) begin
                r_head <= r_head + 1'b1;
            end

            ar_count <= ar_count +
                        {{COUNT_WIDTH-1{1'b0}}, ar_handshake} -
                        {{COUNT_WIDTH-1{1'b0}}, read_fire};
            r_count <= r_count +
                       {{COUNT_WIDTH-1{1'b0}}, read_fire} -
                       {{COUNT_WIDTH-1{1'b0}}, r_handshake};
        end
    end

endmodule
