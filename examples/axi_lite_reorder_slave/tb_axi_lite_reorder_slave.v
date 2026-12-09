// Cycle-accurate directed testbench for axi_lite_reorder_slave.
//
// This module has clock/reset ports so the Yosys `sim` pass can drive the
// clock and reset directly.  A small Icarus wrapper is provided for ordinary
// Verilog simulators.  The command queues intentionally schedule two W
// transfers before their AW transfers and keep BREADY low across four
// outstanding responses.

module tb_axi_lite_reorder_slave (
    input  wire clk,
    input  wire rst,
    output reg  test_done,
    output reg  test_pass
);

    localparam integer AW_NUM = 8;
    localparam integer W_NUM  = 8;
    localparam integer AR_NUM = 7;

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

    reg dut_rst;
    reg [15:0] cycle_count;

    // Command schedules.  Start times are cycles after the harness reset.
    reg [31:0] aw_cmd_addr [0:AW_NUM-1];
    reg [15:0] aw_cmd_start [0:AW_NUM-1];
    reg [31:0] w_cmd_data [0:W_NUM-1];
    reg [3:0]  w_cmd_strb [0:W_NUM-1];
    reg [15:0] w_cmd_start [0:W_NUM-1];
    reg [31:0] ar_cmd_addr [0:AR_NUM-1];
    reg [15:0] ar_cmd_start [0:AR_NUM-1];
    reg [31:0] read_expected [0:AR_NUM-1];

    initial begin
        // Basic ordered writes and reads.
        aw_cmd_addr[0] = 32'h0000_0000; aw_cmd_start[0] = 20;
        aw_cmd_addr[1] = 32'h0000_0004; aw_cmd_start[1] = 40;

        // Two write-data beats arrive before both addresses.
        aw_cmd_addr[2] = 32'h0000_0100; aw_cmd_start[2] = 100;
        aw_cmd_addr[3] = 32'h0000_0104; aw_cmd_start[3] = 105;

        // Mask/address isolation while BREADY is paused.
        aw_cmd_addr[4] = 32'h0000_0200; aw_cmd_start[4] = 175;
        aw_cmd_addr[5] = 32'h0000_0204; aw_cmd_start[5] = 180;

        // AW-only half request, flushed by the first DUT reset.
        aw_cmd_addr[6] = 32'h0000_0300; aw_cmd_start[6] = 275;

        // Fresh legal write after the second reset.
        aw_cmd_addr[7] = 32'h0000_0300; aw_cmd_start[7] = 380;

        w_cmd_data[0] = 32'h1234_5678; w_cmd_strb[0] = 4'b1111; w_cmd_start[0] = 25;
        w_cmd_data[1] = 32'h0000_00AB; w_cmd_strb[1] = 4'b0001; w_cmd_start[1] = 45;

        w_cmd_data[2] = 32'hD0D0_0001; w_cmd_strb[2] = 4'b1111; w_cmd_start[2] = 70;
        w_cmd_data[3] = 32'h0000_BEEF; w_cmd_strb[3] = 4'b0011; w_cmd_start[3] = 72;

        w_cmd_data[4] = 32'h0000_00A5; w_cmd_strb[4] = 4'b0001; w_cmd_start[4] = 170;
        w_cmd_data[5] = 32'h0000_005A; w_cmd_strb[5] = 4'b0001; w_cmd_start[5] = 172;

        // W-only half request, flushed by the second DUT reset.
        w_cmd_data[6] = 32'h0000_1234; w_cmd_strb[6] = 4'b1111; w_cmd_start[6] = 320;

        w_cmd_data[7] = 32'h0000_0077; w_cmd_strb[7] = 4'b0001; w_cmd_start[7] = 385;

        ar_cmd_addr[0] = 32'h0000_0000; ar_cmd_start[0] = 55;
        ar_cmd_addr[1] = 32'h0000_0004; ar_cmd_start[1] = 60;
        ar_cmd_addr[2] = 32'h0000_0100; ar_cmd_start[2] = 256;
        ar_cmd_addr[3] = 32'h0000_0104; ar_cmd_start[3] = 260;
        ar_cmd_addr[4] = 32'h0000_0200; ar_cmd_start[4] = 264;
        ar_cmd_addr[5] = 32'h0000_0204; ar_cmd_start[5] = 268;
        ar_cmd_addr[6] = 32'h0000_0300; ar_cmd_start[6] = 420;

        read_expected[0] = 32'h1234_5678;
        read_expected[1] = 32'h0000_00AB;
        read_expected[2] = 32'hD0D0_0001;
        read_expected[3] = 32'h0000_BEEF;
        read_expected[4] = 32'h0000_00A5;
        read_expected[5] = 32'h0000_005A;
        read_expected[6] = 32'h0000_0077;
    end

    always @(posedge clk) begin
        if (rst)
            cycle_count <= 16'd0;
        else
            cycle_count <= cycle_count + 16'd1;
    end

    // The harness reset also gives the DUT an initial clean reset.  Two later
    // pulses truncate the AW-only and W-only half transactions.
    always @(posedge clk) begin
        if (rst)
            dut_rst <= 1'b1;
        else
            dut_rst <=
                ((cycle_count >= 16'd290) && (cycle_count < 16'd306)) ||
                ((cycle_count >= 16'd340) && (cycle_count < 16'd356));
    end

    // Pause BREADY long enough to prove BVALID/BRESP remain stable and that
    // later transactions keep their own masks and addresses.
    always @(posedge clk) begin
        if (rst)
            bready <= 1'b1;
        else
            bready <= !((cycle_count >= 16'd90) && (cycle_count < 16'd250));
    end

    always @(posedge clk) begin
        if (rst)
            rready <= 1'b1;
        else
            rready <= 1'b1;
    end

    // Independent AW command driver.
    reg [3:0] aw_index;
    reg [1:0] aw_state;
    reg       awvalid_r;
    reg [31:0] awaddr_r;
    localparam AW_IDLE = 2'd0;
    localparam AW_WAIT = 2'd1;
    localparam AW_HS   = 2'd2;

    assign awaddr  = awaddr_r;
    assign awvalid = awvalid_r;

    always @(posedge clk) begin
        if (rst) begin
            aw_index  <= 4'd0;
            aw_state  <= AW_IDLE;
            awvalid_r <= 1'b0;
            awaddr_r  <= 32'd0;
        end else begin
            case (aw_state)
                AW_IDLE: begin
                    awvalid_r <= 1'b0;
                    if (aw_index < AW_NUM[3:0]) begin
                        awaddr_r <= aw_cmd_addr[aw_index];
                        aw_state <= AW_WAIT;
                    end
                end
                AW_WAIT: begin
                    if (cycle_count >= aw_cmd_start[aw_index]) begin
                        awvalid_r <= 1'b1;
                        aw_state  <= AW_HS;
                    end
                end
                AW_HS: begin
                    if (awvalid_r && awready) begin
                        awvalid_r <= 1'b0;
                        aw_index  <= aw_index + 4'd1;
                        aw_state  <= AW_IDLE;
                    end
                end
                default: aw_state <= AW_IDLE;
            endcase
        end
    end

    // Independent W command driver, carrying each mask with its data.
    reg [3:0] w_index;
    reg [1:0] w_state;
    reg       wvalid_r;
    reg [31:0] wdata_r;
    reg [3:0]  wstrb_r;
    localparam W_IDLE = 2'd0;
    localparam W_WAIT = 2'd1;
    localparam W_HS   = 2'd2;

    assign wdata  = wdata_r;
    assign wstrb  = wstrb_r;
    assign wvalid = wvalid_r;

    always @(posedge clk) begin
        if (rst) begin
            w_index   <= 4'd0;
            w_state   <= W_IDLE;
            wvalid_r <= 1'b0;
            wdata_r  <= 32'd0;
            wstrb_r  <= 4'd0;
        end else begin
            case (w_state)
                W_IDLE: begin
                    wvalid_r <= 1'b0;
                    if (w_index < W_NUM[3:0]) begin
                        wdata_r <= w_cmd_data[w_index];
                        wstrb_r <= w_cmd_strb[w_index];
                        w_state <= W_WAIT;
                    end
                end
                W_WAIT: begin
                    if (cycle_count >= w_cmd_start[w_index]) begin
                        wvalid_r <= 1'b1;
                        w_state  <= W_HS;
                    end
                end
                W_HS: begin
                    if (wvalid_r && wready) begin
                        wvalid_r <= 1'b0;
                        w_index  <= w_index + 4'd1;
                        w_state  <= W_IDLE;
                    end
                end
                default: w_state <= W_IDLE;
            endcase
        end
    end

    // Independent AR command driver.
    reg [2:0] ar_index;
    reg [1:0] ar_state;
    reg       arvalid_r;
    reg [31:0] araddr_r;
    localparam AR_IDLE = 2'd0;
    localparam AR_WAIT = 2'd1;
    localparam AR_HS   = 2'd2;

    assign araddr  = araddr_r;
    assign arvalid = arvalid_r;

    always @(posedge clk) begin
        if (rst) begin
            ar_index   <= 3'd0;
            ar_state   <= AR_IDLE;
            arvalid_r <= 1'b0;
            araddr_r  <= 32'd0;
        end else begin
            case (ar_state)
                AR_IDLE: begin
                    arvalid_r <= 1'b0;
                    if (ar_index < AR_NUM[2:0]) begin
                        araddr_r <= ar_cmd_addr[ar_index];
                        ar_state <= AR_WAIT;
                    end
                end
                AR_WAIT: begin
                    if (cycle_count >= ar_cmd_start[ar_index]) begin
                        arvalid_r <= 1'b1;
                        ar_state  <= AR_HS;
                    end
                end
                AR_HS: begin
                    if (arvalid_r && arready) begin
                        arvalid_r <= 1'b0;
                        ar_index  <= ar_index + 3'd1;
                        ar_state  <= AR_IDLE;
                    end
                end
                default: ar_state <= AR_IDLE;
            endcase
        end
    end

    axi_lite_reorder_slave dut (
        .clk(clk),
        .rst(dut_rst),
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

    // Run-record counters.
    reg [31:0] count_aw;
    reg [31:0] count_w;
    reg [31:0] count_b;
    reg [31:0] count_commit;
    reg [31:0] count_ar;
    reg [31:0] count_r;
    reg [31:0] data_errors;
    reg [31:0] b_stability_errors;
    reg [31:0] early_response_errors;
    reg [31:0] b_valid_drop_errors;
    reg [2:0]  r_check_index;

    reg       b_held;
    reg [1:0] b_held_resp;

    always @(posedge clk) begin
        if (rst) begin
            count_aw      <= 32'd0;
            count_w       <= 32'd0;
            count_b       <= 32'd0;
            count_commit  <= 32'd0;
            count_ar      <= 32'd0;
            count_r       <= 32'd0;
            data_errors   <= 32'd0;
            b_stability_errors <= 32'd0;
            early_response_errors <= 32'd0;
            b_valid_drop_errors <= 32'd0;
            r_check_index <= 3'd0;
            b_held        <= 1'b0;
            b_held_resp   <= 2'b00;
        end else begin
            if (awvalid && awready)
                count_aw <= count_aw + 32'd1;
            if (wvalid && wready)
                count_w <= count_w + 32'd1;
            if (bvalid && bready)
                count_b <= count_b + 32'd1;
            if (write_commit)
                count_commit <= count_commit + 32'd1;
            if (arvalid && arready)
                count_ar <= count_ar + 32'd1;

            // The first two W beats are accepted around cycles 70-73; their
            // AW transfers do not start until cycle 100.  No B may exist in
            // the gap after both data halves have been accepted.
            if ((cycle_count >= 16'd75) && (cycle_count < 16'd99) && bvalid) begin
                early_response_errors <= early_response_errors + 32'd1;
                $display("EARLY_RESPONSE_ERROR cycle=%0d", cycle_count);
            end

            if (rvalid && rready) begin
                count_r <= count_r + 32'd1;
                if (rdata !== read_expected[r_check_index]) begin
                    data_errors <= data_errors + 32'd1;
                    $display("DATA_MISMATCH index=%0d got=%08x expected=%08x",
                             r_check_index, rdata, read_expected[r_check_index]);
                end
                r_check_index <= r_check_index + 3'd1;
            end

            if (dut_rst) begin
                b_held <= 1'b0;
            end else if (bvalid && bready) begin
                b_held <= 1'b0;
            end else if (bvalid && !bready) begin
                if (!b_held) begin
                    b_held      <= 1'b1;
                    b_held_resp <= bresp;
                end else if (bresp !== b_held_resp) begin
                    b_stability_errors <= b_stability_errors + 32'd1;
                    $display("B_STABILITY_ERROR resp=%02x held=%02x",
                             bresp, b_held_resp);
                end
            end else if (!bvalid && b_held) begin
                b_valid_drop_errors <= b_valid_drop_errors + 32'd1;
                $display("B_VALID_DROP_ERROR cycle=%0d", cycle_count);
            end
        end
    end

    always @(posedge clk) begin
        if (rst) begin
            test_done  <= 1'b0;
            test_pass  <= 1'b0;
        end else if (cycle_count == 16'd470) begin
            $display("RUN_RECORD aw=%0d w=%0d commit=%0d b=%0d ar=%0d r=%0d data_errors=%0d b_stability_errors=%0d early_response_errors=%0d b_valid_drop_errors=%0d",
                     count_aw, count_w, count_commit, count_b,
                     count_ar, count_r, data_errors, b_stability_errors,
                     early_response_errors, b_valid_drop_errors);

            if ((count_aw == 32'd8) && (count_w == 32'd8) &&
                (count_commit == 32'd7) && (count_b == 32'd7) &&
                (count_ar == 32'd7) && (count_r == 32'd7) &&
                (data_errors == 32'd0) &&
                (b_stability_errors == 32'd0) &&
                (early_response_errors == 32'd0) &&
                (b_valid_drop_errors == 32'd0)) begin
                test_pass <= 1'b1;
                $display("RUN_PASS axi_lite_reorder_slave");
            end else begin
                test_pass <= 1'b0;
                $display("RUN_FAIL axi_lite_reorder_slave");
            end
            test_done <= 1'b1;
        end
    end

endmodule
