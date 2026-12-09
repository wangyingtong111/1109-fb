// Back-to-back throughput check: one aligned write is offered on both AW and
// W channels every cycle.  The slave must accept one transfer per channel per
// cycle and return one B response per cycle once the pipeline fills.

module tb_axi_lite_reorder_throughput (
    input  wire clk,
    input  wire rst,
    output reg  test_done,
    output reg  test_pass
);

    localparam integer TXN_COUNT = 16;

    reg [15:0] drive_cycle;
    reg [31:0] awaddr_r;
    reg        awvalid_r;
    reg [31:0] wdata_r;
    reg [3:0]  wstrb_r;
    reg        wvalid_r;
    reg        bready_r;
    reg        rready_r;

    wire        awready;
    wire        wready;
    wire [1:0]  bresp;
    wire        bvalid;
    wire        arready;
    wire [31:0] rdata;
    wire [1:0]  rresp;
    wire        rvalid;
    wire        write_commit;

    always @(posedge clk) begin
        if (rst) begin
            drive_cycle <= 16'd0;
            awaddr_r    <= 32'd0;
            awvalid_r   <= 1'b0;
            wdata_r     <= 32'd0;
            wstrb_r     <= 4'd0;
            wvalid_r    <= 1'b0;
            bready_r    <= 1'b1;
            rready_r    <= 1'b1;
        end else begin
            drive_cycle <= drive_cycle + 16'd1;
            bready_r    <= 1'b1;
            rready_r    <= 1'b1;

            if (drive_cycle < TXN_COUNT[15:0]) begin
                awaddr_r  <= (drive_cycle * 32'd4);
                awvalid_r <= 1'b1;
                wdata_r   <= 32'hA000_0000 + drive_cycle;
                wstrb_r   <= 4'b1111;
                wvalid_r  <= 1'b1;
            end else begin
                awvalid_r <= 1'b0;
                wvalid_r  <= 1'b0;
            end
        end
    end

    axi_lite_reorder_slave dut (
        .clk(clk),
        .rst(rst),
        .awaddr(awaddr_r),
        .awvalid(awvalid_r),
        .awready(awready),
        .wdata(wdata_r),
        .wstrb(wstrb_r),
        .wvalid(wvalid_r),
        .wready(wready),
        .bresp(bresp),
        .bvalid(bvalid),
        .bready(bready_r),
        .araddr(32'd0),
        .arvalid(1'b0),
        .arready(arready),
        .rdata(rdata),
        .rresp(rresp),
        .rvalid(rvalid),
        .rready(rready_r),
        .write_commit(write_commit)
    );

    reg [5:0] aw_count;
    reg [5:0] w_count;
    reg [5:0] b_count;
    reg [15:0] first_b_cycle;
    reg [15:0] last_b_cycle;
    reg [31:0] gap_errors;
    reg        saw_first_b;
    reg        result_printed;

    always @(posedge clk) begin
        if (rst) begin
            aw_count <= 6'd0;
            w_count  <= 6'd0;
            b_count  <= 6'd0;
            first_b_cycle <= 16'd0;
            last_b_cycle  <= 16'd0;
            gap_errors <= 32'd0;
            saw_first_b <= 1'b0;
            result_printed <= 1'b0;
            test_done <= 1'b0;
            test_pass <= 1'b0;
        end else begin
            if (awvalid_r && awready)
                aw_count <= aw_count + 6'd1;
            if (wvalid_r && wready)
                w_count <= w_count + 6'd1;

            if (bvalid && bready_r) begin
                b_count <= b_count + 6'd1;
                last_b_cycle <= drive_cycle;
                if (!saw_first_b) begin
                    saw_first_b <= 1'b1;
                    first_b_cycle <= drive_cycle;
                end
            end else if (saw_first_b && b_count < TXN_COUNT[5:0] &&
                         drive_cycle > first_b_cycle) begin
                // With BREADY permanently high and a filled pipeline, a
                // missing handshake on an interior cycle is a throughput gap.
                if (!bvalid)
                    gap_errors <= gap_errors + 32'd1;
            end

            if (!result_printed && drive_cycle == 16'd80) begin
                result_printed <= 1'b1;
                $display("THROUGHPUT_RECORD txn=%0d aw=%0d w=%0d b=%0d first_b=%0d last_b=%0d gap_errors=%0d",
                         TXN_COUNT, aw_count, w_count, b_count,
                         first_b_cycle, last_b_cycle, gap_errors);
                if ((aw_count == TXN_COUNT[5:0]) &&
                    (w_count == TXN_COUNT[5:0]) &&
                    (b_count == TXN_COUNT[5:0]) &&
                    (gap_errors == 32'd0)) begin
                    test_pass <= 1'b1;
                    $display("THROUGHPUT_PASS");
                end else begin
                    test_pass <= 1'b0;
                    $display("THROUGHPUT_FAIL");
                end
                test_done <= 1'b1;
            end
        end
    end

endmodule
