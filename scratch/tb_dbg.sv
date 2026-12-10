`timescale 1ns/1ps

module tb_dbg;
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

    always @(posedge clk) begin
        if (!rst) begin
            if (arvalid && arready)
                $display("cyc %0d AR  handshake addr=%h", cycle, araddr);
            if (awvalid && awready)
                $display("cyc %0d AW  handshake addr=%h", cycle, awaddr);
            if (wvalid && wready)
                $display("cyc %0d W   handshake data=%h", cycle, wdata);
            if (rvalid && rready)
                $display("cyc %0d R   handshake data=%h resp=%0d", cycle, rdata, rresp);
            if (bvalid && bready)
                $display("cyc %0d B   handshake resp=%0d", cycle, bresp);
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

    initial begin
        $dumpfile("scratch/build/tb_dbg.vcd");
        $dumpvars(0, tb_dbg);
        repeat (3) @(posedge clk);
        rst = 0;
        repeat (2) @(posedge clk);

        send_wr(4'h0, 32'h11111111);
        repeat (2) @(posedge clk);

        rready = 0;
        bready = 1;
        send_ar(4'h0);
        send_ar(4'h4);
        send_ar(4'h8);
        send_ar(4'hc);

        repeat (10) @(posedge clk);
        send_wr(4'h0, 32'h22222222);

        repeat (30) @(posedge clk);
        $display("done cyc=%0d", cycle);
        $finish;
    end
endmodule
