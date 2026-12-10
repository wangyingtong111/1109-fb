`timescale 1ns/1ps

module tb_stress;
    logic clk = 0;
    logic rst = 1;
    always #5 clk = ~clk;

    logic [3:0] awaddr;
    logic [2:0] awprot = 0;
    logic awvalid = 0, awready;
    logic [31:0] wdata = 0;
    logic [3:0] wstrb = 4'hf;
    logic wvalid = 0, wready;
    logic bready = 0, bvalid;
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
    integer num_reads = 0;
    integer num_writes = 0;
    integer seed = 32'h12345678;
    bit ready_random = 1;

    always @(posedge clk) cycle <= cycle + 1;

    always @(posedge clk) begin
        if (!rst && ready_random) begin
            rready <= (($random(seed) % 10) < 4);
            bready <= ($random(seed) & 1'b1);
        end
    end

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
                    $error("cyc %0d: unexpected R data=%h", cycle, rdata);
                    errors++;
                end else begin
                    automatic logic [31:0] expected_data = exp_rdata.pop_front();
                    automatic logic [1:0] expected_resp = exp_rresp.pop_front();
                    if (rdata !== expected_data || rresp !== expected_resp) begin
                        $error("cyc %0d: R mismatch got %h/%0d expected %h/%0d",
                               cycle, rdata, rresp, expected_data, expected_resp);
                        errors++;
                    end
                end
            end
            if (bvalid && bready) begin
                b_count++;
                if (exp_bresp.size() == 0) begin
                    $error("cyc %0d: unexpected B resp=%0d", cycle, bresp);
                    errors++;
                end else begin
                    automatic logic [1:0] expected_resp = exp_bresp.pop_front();
                    if (bresp !== expected_resp) begin
                        $error("cyc %0d: B mismatch got %0d expected %0d", cycle, bresp, expected_resp);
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

    task automatic wait_counts(input integer max_cycles);
        integer waited;
        waited = 0;
        while ((r_count < num_reads || b_count < num_writes) && waited < max_cycles) begin
            @(posedge clk);
            waited++;
        end
        if (r_count < num_reads || b_count < num_writes) begin
            $error("timeout r=%0d/%0d b=%0d/%0d", r_count, num_reads, b_count, num_writes);
            errors++;
        end
    endtask

    initial begin
        integer i;
        integer choice;
        repeat (3) @(posedge clk);
        rst = 0;
        repeat (2) @(posedge clk);

        for (i = 0; i < 80; i++) begin
            choice = $random(seed) & 31;
            if (choice < 16) begin
                num_reads++;
                if (($random(seed) & 1) == 0) begin
                    exp_rdata.push_back(32'h12345678);
                    exp_rresp.push_back(2'b00);
                    send_ar(4'h8);
                end else begin
                    exp_rdata.push_back(32'h00000000);
                    exp_rresp.push_back(2'b10);
                    send_ar(4'hc);
                end
            end else begin
                num_writes++;
                exp_bresp.push_back(2'b00);
                send_wr(($random(seed) & 1) ? 4'h0 : 4'h4, $random(seed));
            end
        end

        wait_counts(20000);
        ready_random = 0;
        rready = 1;
        bready = 1;
        wait_counts(5000);

        repeat (20) @(posedge clk);
        if (errors == 0 && exp_rdata.size() == 0 && exp_rresp.size() == 0 && exp_bresp.size() == 0 &&
            r_count == num_reads && b_count == num_writes) begin
            $display("STRESS PASSED: reads=%0d writes=%0d cycles=%0d", r_count, b_count, cycle);
            $finish(0);
        end else begin
            $error("STRESS FAILED errors=%0d counts r=%0d/%0d b=%0d/%0d queues=%0d/%0d/%0d",
                   errors, r_count, num_reads, b_count, num_writes,
                   exp_rdata.size(), exp_rresp.size(), exp_bresp.size());
            $finish(1);
        end
    end

    initial begin
        #2000000;
        $error("global stress timeout");
        $finish(1);
    end
endmodule
