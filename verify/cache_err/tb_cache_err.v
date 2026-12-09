// Self-checking waveform testbench for the Wishbone write-back cache error
// path. It drives the failed transaction from a Verilog master and checks
// ACK/ERR, slave addresses, byte masks, and the bytes actually delivered.
`timescale 1ns/1ps

module tb_cache_err;

localparam integer LINE_WORDS = 4;

reg         sys_clk = 0;
reg         sys_rst = 1;

reg  [11:0]  master_adr   = 0;
reg  [127:0] master_dat_w = 0;
wire [127:0] master_dat_r;
reg  [15:0]  master_sel   = 0;
reg          master_cyc   = 0;
reg          master_stb   = 0;
reg          master_we    = 0;
reg  [2:0]   master_cti   = 0;
reg  [1:0]   master_bte   = 0;
wire         master_ack;
wire         master_err;

wire [13:0]  slave_adr;
wire [31:0]  slave_dat_w;
reg  [31:0]  slave_dat_r = 0;
wire [3:0]   slave_sel;
wire         slave_cyc;
wire         slave_stb;
reg          slave_ack   = 0;
wire         slave_we;
wire         slave_err;

reg  [7:0]   latency        = 1;
reg          arm_err        = 0;
reg  [7:0]   err_after_acks = 0;
reg          err_pending    = 0;
reg  [7:0]   acks_left      = 0;
reg  [7:0]   count          = 0;

wire beat_done = slave_cyc & slave_stb & (count == latency);
wire err_now   = beat_done & err_pending & (acks_left == 8'd0);

assign slave_err = err_now;

cache_top dut (
    .sys_clk(sys_clk), .sys_rst(sys_rst),
    .master_adr(master_adr), .master_dat_w(master_dat_w),
    .master_dat_r(master_dat_r), .master_sel(master_sel),
    .master_cyc(master_cyc), .master_stb(master_stb),
    .master_ack(master_ack), .master_we(master_we),
    .master_cti(master_cti), .master_bte(master_bte),
    .master_err(master_err),
    .slave_adr(slave_adr), .slave_dat_w(slave_dat_w),
    .slave_dat_r(slave_dat_r), .slave_sel(slave_sel),
    .slave_cyc(slave_cyc), .slave_stb(slave_stb),
    .slave_ack(slave_ack), .slave_we(slave_we),
    .slave_cti(3'd0), .slave_bte(2'd0), .slave_err(slave_err)
);

always #5 sys_clk = ~sys_clk;

reg [31:0] backing [0:1023];
integer i;
initial begin
    for (i = 0; i < 1024; i = i + 1)
        backing[i] = init_word(i);
end

function [31:0] init_word(input integer address);
    init_word = 32'h12345678 ^ (address * 32'h01020305);
endfunction

function [127:0] line_pattern(input integer line);
    integer lane;
    begin
        line_pattern = 128'd0;
        for (lane = 0; lane < LINE_WORDS; lane = lane + 1)
            line_pattern[32*lane +: 32] = init_word(LINE_WORDS*line + lane);
    end
endfunction

integer write_count = 0;
integer read_count  = 0;
integer err_count   = 0;
reg [13:0] write_addr [0:63];
reg [31:0] write_data [0:63];
reg [3:0]  write_sel  [0:63];
reg [13:0] err_addr;
reg        err_we;

always @(posedge sys_clk) begin
    slave_ack   <= 1'b0;
    slave_dat_r <= 32'd0;

    if (arm_err) begin
        err_pending <= 1'b1;
        acks_left   <= err_after_acks;
    end
    if (err_now)
        err_pending <= 1'b0;

    if (~slave_cyc) begin
        count <= 8'd0;
    end else if (slave_ack) begin
        count     <= 8'd0;
        acks_left <= acks_left - 1'b1;
    end else if (slave_err) begin
        count <= 8'd0;
    end else begin
        count <= count + 1'b1;
    end

    if (beat_done && !err_now) begin
        slave_ack <= 1'b1;
        if (slave_we) begin
            if (slave_sel[0]) backing[slave_adr][7:0]   <= slave_dat_w[7:0];
            if (slave_sel[1]) backing[slave_adr][15:8]  <= slave_dat_w[15:8];
            if (slave_sel[2]) backing[slave_adr][23:16] <= slave_dat_w[23:16];
            if (slave_sel[3]) backing[slave_adr][31:24] <= slave_dat_w[31:24];
            write_addr[write_count] = slave_adr;
            write_data[write_count] = slave_dat_w;
            write_sel[write_count]  = slave_sel;
            write_count = write_count + 1;
        end else begin
            slave_dat_r <= backing[slave_adr];
            read_count = read_count + 1;
        end
    end
    if (err_now) begin
        err_addr <= slave_adr;
        err_we   <= slave_we;
        err_count = err_count + 1;
    end
end

task automatic arm(input integer after);
begin
    err_after_acks <= after[7:0];
    arm_err <= 1'b1;
    @(posedge sys_clk);
    arm_err <= 1'b0;
end
endtask

task automatic master_cycle(
    input  [11:0]  address,
    input          do_write,
    input  [127:0] write_data_i,
    input  [15:0]  select,
    input          drop_cyc,
    output         got_err,
    output [127:0] read_data,
    output integer cycles
);
integer timeout;
begin
    master_cyc   <= 1'b1;
    master_stb   <= 1'b1;
    master_adr   <= address;
    master_we    <= do_write;
    master_dat_w <= write_data_i;
    master_sel   <= select;
    master_cti   <= 3'd0;
    got_err       = 1'bx;
    cycles        = 0;
    for (timeout = 0; timeout < 8000; timeout = timeout + 1) begin
        @(posedge sys_clk);
        cycles = cycles + 1;
        if (master_ack || master_err) begin
            got_err   = master_err;
            read_data = master_dat_r;
            timeout   = 8000;
        end
    end
    if (got_err === 1'bx) begin
        $display("FAIL: master transaction timed out");
        $fatal(1);
    end
    master_stb <= 1'b0;
    master_we  <= 1'b0;
    if (drop_cyc)
        master_cyc <= 1'b0;
    @(posedge sys_clk);
    if (master_ack || master_err) begin
        $display("FAIL: response leaked past beat end");
        $fatal(1);
    end
    if (!drop_cyc) begin
        @(posedge sys_clk);
        if (master_ack || master_err) begin
            $display("FAIL: response leaked with STB low");
            $fatal(1);
        end
    end
end
endtask

reg         got_err;
reg [127:0] read_data;
integer     cycles;
integer     hit_cycles;
integer     saved_write_count;
integer     saved_read_count;
reg [127:0] expected_line;

// A and C share a cache index; B and D are unrelated clean lines.
localparam integer LINE_A = 4;
localparam integer LINE_B = 9;
localparam integer LINE_C = LINE_A + 16;
localparam integer LINE_D = 33;

initial begin
    $dumpfile("cache_err.vcd");
    $dumpvars(0, tb_cache_err);

    repeat (3) @(posedge sys_clk);
    sys_rst <= 1'b0;
    repeat (2) @(posedge sys_clk);

    // Seed line A and measure its normal hit latency.
    master_cycle(LINE_A, 1'b0, 128'd0, 16'hffff, 1'b1, got_err, read_data, cycles);
    if (got_err) begin $display("FAIL: initial read errored"); $fatal(1); end
    if (read_data !== line_pattern(LINE_A)) begin
        $display("FAIL: initial line A data");
        $fatal(1);
    end
    master_cycle(LINE_A, 1'b0, 128'd0, 16'hffff, 1'b1, got_err, read_data, hit_cycles);
    if (got_err || read_data !== line_pattern(LINE_A)) begin
        $display("FAIL: baseline hit");
        $fatal(1);
    end

    // Modify word 0 and word 2, then verify the hit still has normal latency.
    expected_line = line_pattern(LINE_A);
    master_cycle(LINE_A, 1'b1,
        128'h00000000deadbeef00000000aabbccdd, 16'h0f0f,
        1'b1, got_err, read_data, cycles);
    if (got_err) begin $display("FAIL: write hit errored"); $fatal(1); end
    expected_line[31:0]  = 32'haabbccdd;
    expected_line[95:64] = 32'hdeadbeef;
    master_cycle(LINE_A, 1'b0, 128'd0, 16'hffff, 1'b1, got_err, read_data, hit_cycles);
    if (got_err || read_data !== expected_line) begin
        $display("FAIL: protected hit before writeback");
        $fatal(1);
    end

    // First writeback beat ACKs, second beat ERRs.
    arm(1);
    master_cycle(LINE_C, 1'b0, 128'd0, 16'hffff, 1'b1, got_err, read_data, cycles);
    if (!got_err) begin $display("FAIL: eviction ERR not reported"); $fatal(1); end
    if (write_count !== 1) begin
        $display("FAIL: accepted write beats %0d", write_count);
        $fatal(1);
    end
    if (err_count !== 1) begin
        $display("FAIL: slave error beats %0d", err_count);
        $fatal(1);
    end
    if (write_addr[0] !== LINE_WORDS*LINE_A) begin
        $display("FAIL: first write address %0d", write_addr[0]);
        $fatal(1);
    end
    if (write_data[0] !== 32'haabbccdd || write_sel[0] !== 4'hf) begin
        $display("FAIL: first write data/sel %h/%b", write_data[0], write_sel[0]);
        $fatal(1);
    end
    if (err_addr !== LINE_WORDS*LINE_A + 1 || err_we !== 1'b1) begin
        $display("FAIL: error beat %0d/%b", err_addr, err_we);
        $fatal(1);
    end
    if (backing[LINE_WORDS*LINE_A] !== 32'haabbccdd) begin
        $display("FAIL: accepted word not stored");
        $fatal(1);
    end
    if (backing[LINE_WORDS*LINE_A + 2] !== init_word(LINE_WORDS*LINE_A + 2)) begin
        $display("FAIL: undelivered word leaked to backing memory");
        $fatal(1);
    end

    // A clean unrelated line still works without a writeback.
    saved_write_count = write_count;
    master_cycle(LINE_B, 1'b0, 128'd0, 16'hffff, 1'b1, got_err, read_data, cycles);
    if (got_err || read_data !== line_pattern(LINE_B)) begin
        $display("FAIL: clean line B");
        $fatal(1);
    end
    if (write_count !== saved_write_count) begin
        $display("FAIL: clean line B caused a writeback");
        $fatal(1);
    end

    // The failed victim still hits with every protected byte and original latency.
    master_cycle(LINE_A, 1'b0, 128'd0, 16'hffff, 1'b1, got_err, read_data, cycles);
    if (got_err || read_data !== expected_line || cycles !== hit_cycles) begin
        $display("FAIL: protected hit data/latency");
        $fatal(1);
    end
    if (write_count !== saved_write_count) begin
        $display("FAIL: protected hit touched the external bus");
        $fatal(1);
    end

    // A second byte group on the same line is merged with the undelivered
    // word-2 modification.
    master_cycle(LINE_A, 1'b1, 128'h00000000000000000000000055000066, 16'h0009,
        1'b1, got_err, read_data, cycles);
    if (got_err) begin $display("FAIL: second byte group errored"); $fatal(1); end
    expected_line[7:0]   = 8'h66;
    expected_line[31:24] = 8'h55;
    master_cycle(LINE_A, 1'b0, 128'd0, 16'hffff, 1'b1, got_err, read_data, cycles);
    if (got_err || read_data !== expected_line) begin
        $display("FAIL: second byte group not merged");
        $fatal(1);
    end

    // Retry the conflict: four complete writeback beats with the original mask,
    // followed by the replacement line refill.
    saved_write_count = write_count;
    master_cycle(LINE_C, 1'b0, 128'd0, 16'hffff, 1'b1, got_err, read_data, cycles);
    if (got_err || read_data !== line_pattern(LINE_C)) begin
        $display("FAIL: writeback retry/replacement");
        $fatal(1);
    end
    if (write_count !== saved_write_count + LINE_WORDS) begin
        $display("FAIL: retry write beat count %0d", write_count - saved_write_count);
        $fatal(1);
    end
    for (i = 0; i < LINE_WORDS; i = i + 1) begin
        if (write_addr[saved_write_count + i] !== LINE_WORDS*LINE_A + i ||
            write_sel[saved_write_count + i] !== 4'hf ||
            write_data[saved_write_count + i] !== expected_line[32*i +: 32]) begin
            $display("FAIL: retry beat %0d addr/sel/data", i);
            $fatal(1);
        end
    end
    for (i = 0; i < LINE_WORDS; i = i + 1) begin
        if (backing[LINE_WORDS*LINE_A + i] !== expected_line[32*i +: 32]) begin
            $display("FAIL: backing line A word %0d", i);
            $fatal(1);
        end
    end

    // Refill A again, modify word 1, and exercise a very slow writeback.
    master_cycle(LINE_A, 1'b0, 128'd0, 16'hffff, 1'b1, got_err, read_data, cycles);
    if (got_err || read_data !== expected_line) begin
        $display("FAIL: A refill after retry");
        $fatal(1);
    end
    master_cycle(LINE_A, 1'b1,
        128'h00000000000000001357246800000000, 16'h00f0,
        1'b1, got_err, read_data, cycles);
    if (got_err) begin $display("FAIL: slow write hit"); $fatal(1); end
    expected_line[63:32] = 32'h13572468;

    latency <= 8'd6;
    master_cycle(LINE_C, 1'b0, 128'd0, 16'hffff, 1'b1, got_err, read_data, cycles);
    latency <= 8'd1;
    if (got_err || read_data !== line_pattern(LINE_C)) begin
        $display("FAIL: late-ACK writeback/refill");
        $fatal(1);
    end
    if (cycles <= 6*LINE_WORDS) begin
        $display("FAIL: late ACK was not really delayed (%0d cycles)", cycles);
        $fatal(1);
    end
    for (i = 0; i < LINE_WORDS; i = i + 1) begin
        if (backing[LINE_WORDS*LINE_A + i] !== expected_line[32*i +: 32]) begin
            $display("FAIL: late writeback line A word %0d", i);
            $fatal(1);
        end
    end

    // A refill that errors midway must not later hit; the retry reads all beats.
    saved_read_count = read_count;
    arm(2);
    master_cycle(LINE_D, 1'b0, 128'd0, 16'hffff, 1'b1, got_err, read_data, cycles);
    if (!got_err) begin $display("FAIL: refill ERR not reported"); $fatal(1); end
    if (read_count !== saved_read_count + 2) begin
        $display("FAIL: partial refill accepted %0d beats", read_count - saved_read_count);
        $fatal(1);
    end
    if (err_addr !== LINE_WORDS*LINE_D + 2 || err_we !== 1'b0) begin
        $display("FAIL: refill error beat %0d/%b", err_addr, err_we);
        $fatal(1);
    end
    saved_read_count = read_count;
    master_cycle(LINE_D, 1'b0, 128'd0, 16'hffff, 1'b1, got_err, read_data, cycles);
    if (got_err || read_data !== line_pattern(LINE_D)) begin
        $display("FAIL: partial line was served as a hit");
        $fatal(1);
    end
    if (read_count !== saved_read_count + LINE_WORDS) begin
        $display("FAIL: refill retry did not read the complete line");
        $fatal(1);
    end

    $display("ALL VERILOG CHECKS PASSED");
    $finish;
end

initial begin
    #550000;
    $display("FAIL: global timeout");
    $fatal(1);
end

endmodule
