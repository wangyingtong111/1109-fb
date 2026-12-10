`timescale 1ns/1ps

module tb_four;
    logic clk = 0;
    logic rst = 1;
    always #5 clk = ~clk;

    logic [3:0] awaddr;
    logic [2:0] awprot = 0;
    logic awvalid = 0, awready;
    logic [31:0] wdata = 0;
    logic [3:0] wstrb = 4'hf;
    logic wvalid = 0, wready;
    logic bready = 1, bvalid;
    logic [1:0] bresp;
    logic [3:0] araddr;
    logic [2:0] arprot = 0;
    logic arvalid = 0, arready;
    logic rready = 0, rvalid;
    logic [31:0] rdata;
    logic [1:0] rresp;

    integer cycle = 0;
    integer errors = 0;
    integer r_count = 0;
    integer b_count = 0;
    always @(posedge clk) cycle <= cycle + 1;

    regblock dut (
        .clk(clk), .rst(rst),
        .s_axil_awready(awready), .s_axil_awvalid(awvalid),
        .s_axil_awaddr(awaddr), .s_axil_awprot(awprot),
        .s_axil_wready(wready), .s_axil_wvalid(wvalid),
        .s_axil_wdata(wdata), .s_axil_wstrb(wstrb),
        .s_axil_bready(bready), .s_axil_bvalid(bvalid), .s_axil_bresp(bresp),
        .s_axil_arready(arready), .s_axil_arvalid(arvalid),
        .s_axil_araddr(araddr), .s_axil_arprot(arprot),
        .s_axil_rready(rready), .s_axil_rvalid(rvalid),
        .s_axil_rdata(rdata), .s_axil_rresp(rresp)
    );

    logic [31:0] exp_rdata[$];
    logic [1:0] exp_rresp[$];
    logic [1:0] exp_bresp[$];

    always @(posedge clk) begin
        if (!rst) begin
            if (rvalid && rready) begin
                r_count++;
                if (exp_rdata.size() == 0) begin
                    $error("cyc %0d: unexpected R response data=%h resp=%0d", cycle, rdata, rresp);
                    errors++;
                end else begin
                    automatic logic [31:0] expected_data = exp_rdata.pop_front();
                    automatic logic [1:0] expected_resp = exp_rresp.pop_front();
                    $display("cyc %0d: R[%0d] data=%h resp=%0d", cycle, r_count, rdata, rresp);
                    if (rdata !== expected_data || rresp !== expected_resp) begin
                        $error("cyc %0d: R mismatch got data=%h resp=%0d expected data=%h resp=%0d",
                               cycle, rdata, rresp, expected_data, expected_resp);
                        errors++;
                    end
                end
            end

            if (bvalid && bready) begin
                b_count++;
                if (exp_bresp.size() == 0) begin
                    $error("cyc %0d: unexpected B response resp=%0d", cycle, bresp);
                    errors++;
                end else begin
                    automatic logic [1:0] expected_resp = exp_bresp.pop_front();
                    $display("cyc %0d: B[%0d] resp=%0d", cycle, b_count, bresp);
                    if (bresp !== expected_resp) begin
                        $error("cyc %0d: B mismatch got resp=%0d expected %0d", cycle, bresp, expected_resp);
                        errors++;
                    end
                end
            end
        end
    end

    task automatic send_ar(input [3:0] addr);
        @(negedge clk);
        araddr = addr;
        arvalid = 1;
        @(posedge clk);
        while (arready !== 1'b1) @(posedge clk);
        @(negedge clk);
        arvalid = 0;
    endtask

    task automatic send_wr(input [3:0] addr, input [31:0] data);
        @(negedge clk);
        awaddr = addr;
        awvalid = 1;
        @(posedge clk);
        while (awready !== 1'b1) @(posedge clk);
        @(negedge clk);
        awvalid = 0;

        @(negedge clk);
        wdata = data;
        wvalid = 1;
        @(posedge clk);
        while (wready !== 1'b1) @(posedge clk);
        @(negedge clk);
        wvalid = 0;
    endtask

    task automatic wait_count(input integer target_r, input integer target_b, input integer max_cycles);
        integer waited;
        waited = 0;
        while ((r_count < target_r || b_count < target_b) && waited < max_cycles) begin
            @(posedge clk);
            waited++;
        end
        if (r_count < target_r || b_count < target_b) begin
            $error("timeout waiting counts r=%0d/%0d b=%0d/%0d", r_count, target_r, b_count, target_b);
            errors++;
        end
    endtask

    initial begin
        repeat (3) @(posedge clk);
        rst = 0;
        repeat (2) @(posedge clk);

        rready = 0;
        bready = 1;

        exp_bresp.push_back(2'b00);
        send_wr(4'h0, 32'h11111111);
        exp_bresp.push_back(2'b00);
        send_wr(4'h4, 32'hAAAAAAAA);
        wait_count(0, 2, 100);

        exp_rdata.push_back(32'h11111111);
        exp_rresp.push_back(2'b00);
        exp_rdata.push_back(32'h00000000);
        exp_rresp.push_back(2'b10);
        exp_rdata.push_back(32'h12345678);
        exp_rresp.push_back(2'b00);
        send_ar(4'h0);
        send_ar(4'hc);
        send_ar(4'h8);

        exp_bresp.push_back(2'b00);
        send_wr(4'h0, 32'h22222222);

        wait_count(0, 3, 300);
        if (r_count != 0) begin
            $error("read channel accepted %0d responses while RREADY was low", r_count);
            errors++;
        end

        for (int i = 0; i < 6; i++) begin
            @(negedge clk);
            if (rvalid !== 1'b1 || rdata !== 32'h11111111 || rresp !== 2'b00) begin
                $error("stalled read head changed: valid=%0b data=%h resp=%0d", rvalid, rdata, rresp);
                errors++;
            end
        end

        rready = 1;
        wait_count(3, 3, 300);

        exp_rdata.push_back(32'hAAAAAAAA);
        exp_rresp.push_back(2'b00);
        send_ar(4'h4);
        wait_count(4, 3, 100);

        exp_rdata.push_back(32'h00000000);
        exp_rresp.push_back(2'b00);
        send_ar(4'h4);
        wait_count(5, 3, 100);

        exp_rdata.push_back(32'h22222222);
        exp_rresp.push_back(2'b00);
        send_ar(4'h0);
        wait_count(6, 3, 100);

        repeat (10) @(posedge clk);
        if (errors == 0 && exp_rdata.size() == 0 && exp_rresp.size() == 0 && exp_bresp.size() == 0) begin
            $display("FOUR-OUTSTANDING CHECK PASSED: r=%0d b=%0d", r_count, b_count);
            $finish(0);
        end else begin
            $error("CHECK FAILED: errors=%0d queues r=%0d/%0d b=%0d",
                   errors, exp_rdata.size(), exp_rresp.size(), exp_bresp.size());
            $finish(1);
        end
    end

    initial begin
        #100000;
        $error("global simulation timeout");
        $finish(1);
    end
endmodule
