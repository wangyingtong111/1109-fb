`line 116 "lib/tb_base.sv" 0
module tb;
    timeunit 10ps;
    timeprecision 1ps;

    class bitswap_cls #(W=1);
        static function logic [W-1:0] bitswap(logic [W-1:0] x);
            logic [W-1:0] result;
            result = {<<{x}};
            return result;
        endfunction
    endclass
    `define bitswap(x) (bitswap_cls#($bits(x))::bitswap(x))

    logic rst = '1;
    logic clk = '0;
    initial forever begin
        #5ns;
        clk = ~clk;
    end

    logic rst_n, arst, arst_n;
    assign rst_n = ~rst;
    assign arst = rst;
    assign arst_n = ~rst;

    //--------------------------------------------------------------------------
    // DUT Signal declarations
    //--------------------------------------------------------------------------

    //--------------------------------------------------------------------------
    // Clocking
    //--------------------------------------------------------------------------
    default clocking cb @(posedge clk);
        default input #1step output #1;
        output rst;
    endclocking

    //--------------------------------------------------------------------------
    // CPUIF
    //--------------------------------------------------------------------------
    logic s_axil_awready;
    logic s_axil_awvalid;
    logic [3:0] s_axil_awaddr;
    logic [2:0] s_axil_awprot;
    logic s_axil_wready;
    logic s_axil_wvalid;
    logic [31:0] s_axil_wdata;
    logic [3:0] s_axil_wstrb;
    logic s_axil_bready;
    logic s_axil_bvalid;
    logic [1:0] s_axil_bresp;
    logic s_axil_arready;
    logic s_axil_arvalid;
    logic [3:0] s_axil_araddr;
    logic [2:0] s_axil_arprot;
    logic s_axil_rready;
    logic s_axil_rvalid;
    logic [31:0] s_axil_rdata;
    logic [1:0] s_axil_rresp;

    integer axi_cycle = 0;
    integer axi_errors = 0;
    integer axi_r_count = 0;
    integer axi_b_count = 0;

    logic [31:0] expected_rdata_queue[$];
    logic [1:0] expected_rresp_queue[$];
    logic [1:0] expected_bresp_queue[$];

    always @(posedge clk) begin
        axi_cycle <= axi_cycle + 1;
    end

    initial begin
        s_axil_awvalid = 1'b0;
        s_axil_awaddr = '0;
        s_axil_awprot = '0;
        s_axil_wvalid = 1'b0;
        s_axil_wdata = '0;
        s_axil_wstrb = '0;
        s_axil_bready = 1'b1;
        s_axil_arvalid = 1'b0;
        s_axil_araddr = '0;
        s_axil_arprot = '0;
        s_axil_rready = 1'b0;
    end

    always @(posedge clk) begin
        if (!rst) begin
            if (s_axil_rvalid && s_axil_rready) begin
                axi_r_count++;
                if (expected_rdata_queue.size() == 0) begin
                    $error("Unexpected R response at cycle %0d: data=%h resp=%0d",
                           axi_cycle, s_axil_rdata, s_axil_rresp);
                    axi_errors++;
                end else begin
                    automatic logic [31:0] expected_data =
                        expected_rdata_queue.pop_front();
                    automatic logic [1:0] expected_resp = expected_rresp_queue.pop_front();
                    if (s_axil_rdata !== expected_data || s_axil_rresp !== expected_resp) begin
                        $error("R mismatch at cycle %0d: got data=%h resp=%0d, expected data=%h resp=%0d",
                               axi_cycle, s_axil_rdata, s_axil_rresp, expected_data, expected_resp);
                        axi_errors++;
                    end
                end
            end

            if (s_axil_bvalid && s_axil_bready) begin
                axi_b_count++;
                if (expected_bresp_queue.size() == 0) begin
                    $error("Unexpected B response at cycle %0d: resp=%0d", axi_cycle, s_axil_bresp);
                    axi_errors++;
                end else begin
                    automatic logic [1:0] expected_resp = expected_bresp_queue.pop_front();
                    if (s_axil_bresp !== expected_resp) begin
                        $error("B mismatch at cycle %0d: got resp=%0d, expected %0d",
                               axi_cycle, s_axil_bresp, expected_resp);
                        axi_errors++;
                    end
                end
            end
        end
    end

    task automatic axi_send_ar(input [3:0] addr);
        @(negedge clk);
        s_axil_araddr = addr;
        s_axil_arvalid = 1'b1;
        @(posedge clk);
        while (s_axil_arready !== 1'b1) @(posedge clk);
        @(negedge clk);
        s_axil_arvalid = 1'b0;
    endtask

    task automatic axi_send_wr(
        input [3:0] addr,
        input [31:0] data
    );
        @(negedge clk);
        s_axil_awaddr = addr;
        s_axil_awvalid = 1'b1;
        @(posedge clk);
        while (s_axil_awready !== 1'b1) @(posedge clk);
        @(negedge clk);
        s_axil_awvalid = 1'b0;

        @(negedge clk);
        s_axil_wdata = data;
        s_axil_wstrb = '1;
        s_axil_wvalid = 1'b1;
        @(posedge clk);
        while (s_axil_wready !== 1'b1) @(posedge clk);
        @(negedge clk);
        s_axil_wvalid = 1'b0;
    endtask

    task automatic axi_wait_counts(input integer target_r, input integer target_b, input integer max_cycles);
        integer waited;
        waited = 0;
        while ((axi_r_count < target_r || axi_b_count < target_b) && waited < max_cycles) begin
            @(posedge clk);
            waited++;
        end
        if (axi_r_count < target_r || axi_b_count < target_b) begin
            $error("Response timeout: R=%0d/%0d B=%0d/%0d",
                   axi_r_count, target_r, axi_b_count, target_b);
            axi_errors++;
        end
    endtask

    task automatic run_axi4lite_response_regression;
        wait (!rst);
        repeat (2) @(posedge clk);

        axi_errors = 0;
        axi_r_count = 0;
        axi_b_count = 0;
        s_axil_rready = 1'b0;
        s_axil_bready = 1'b1;

        expected_bresp_queue.push_back(2'b00);
        axi_send_wr(4'h0, 32'h11111111);
        expected_bresp_queue.push_back(2'b00);
        axi_send_wr(4'h4, 32'hAAAAAAAA);
        axi_wait_counts(0, 2, 100);

        // Three reads and one independent write occupy the four-deep reference
        // outstanding configuration. Keep RREADY low while BREADY is high.
        expected_rdata_queue.push_back(32'h11111111);
        expected_rresp_queue.push_back(2'b00);
        expected_rdata_queue.push_back(32'h00000000);
        expected_rresp_queue.push_back(2'b10);
        expected_rdata_queue.push_back(32'h12345678);
        expected_rresp_queue.push_back(2'b00);
        axi_send_ar(4'h0);
        axi_send_ar(4'hc);
        axi_send_ar(4'h8);

        expected_bresp_queue.push_back(2'b00);
        axi_send_wr(4'h0, 32'h22222222);

        axi_wait_counts(0, 3, 300);
        if (axi_r_count != 0) begin
            $error("R handshake occurred while RREADY was low: count=%0d", axi_r_count);
            axi_errors++;
        end

        for (int i = 0; i < 6; i++) begin
            @(negedge clk);
            if (s_axil_rvalid !== 1'b1 ||
                s_axil_rdata !== 32'h11111111 ||
                s_axil_rresp !== 2'b00) begin
                $error("Stalled read head changed: valid=%0b data=%h resp=%0d",
                       s_axil_rvalid, s_axil_rdata, s_axil_rresp);
                axi_errors++;
            end
        end

        s_axil_rready = 1'b1;
        axi_wait_counts(3, 3, 300);

        // The first read of consume performs the read-to-clear; the following
        // read must observe the cleared state.
        expected_rdata_queue.push_back(32'hAAAAAAAA);
        expected_rresp_queue.push_back(2'b00);
        axi_send_ar(4'h4);
        axi_wait_counts(4, 3, 100);

        expected_rdata_queue.push_back(32'h00000000);
        expected_rresp_queue.push_back(2'b00);
        axi_send_ar(4'h4);
        axi_wait_counts(5, 3, 100);

        expected_rdata_queue.push_back(32'h22222222);
        expected_rresp_queue.push_back(2'b00);
        axi_send_ar(4'h0);
        axi_wait_counts(6, 3, 100);

        repeat (10) @(posedge clk);
        if (axi_errors == 0 &&
            expected_rdata_queue.size() == 0 &&
            expected_rresp_queue.size() == 0 &&
            expected_bresp_queue.size() == 0) begin
            $display("AXI4-Lite response queue regression passed: R=%0d B=%0d",
                     axi_r_count, axi_b_count);
            $finish(0);
        end else begin
            $error("AXI4-Lite response queue regression failed: errors=%0d R=%0d B=%0d",
                   axi_errors, axi_r_count, axi_b_count);
            $finish(1);
        end
    endtask

    //--------------------------------------------------------------------------
    // DUT
    //--------------------------------------------------------------------------
    `line 116 "lib/tb_base.sv" 0
    regblock dut (.*);
    `line 116 "lib/tb_base.sv" 0

    //--------------------------------------------------------------------------
    // Test Sequence
    //--------------------------------------------------------------------------
    initial begin
        cb.rst <= '1;

        begin
            `line 116 "lib/tb_base.sv" 0
            ##1;
            cb.rst <= '0;
            ##2;
            run_axi4lite_response_regression();

        end
        `line 116 "lib/tb_base.sv" 0
        ##5;
        $finish();
    end

    //--------------------------------------------------------------------------
    // Monitor for timeout
    //--------------------------------------------------------------------------
    initial begin
        ##5000;
        $fatal(1, "Test timed out after 5000 clock cycles");
    end

endmodule