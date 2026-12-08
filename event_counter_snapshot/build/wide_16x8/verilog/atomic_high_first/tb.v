`timescale 1ns/1ps

module tb_event_counter;
    localparam integer W = 16;
    localparam integer RW = 8;
    localparam integer R = 4;
    localparam integer ROWS = 1082;

    reg clk = 1'b0;
    reg rst = 1'b0;
    reg event_in = 1'b0;
    reg clear = 1'b0;
    reg snapshot_req = 1'b0;
    reg read_en = 1'b0;
    reg [1-1:0] read_addr = {1{1'b0}};

    wire clear_event;
    wire [W-1:0] count;
    wire [R-1:0] round;
    wire snapshot_ack;
    wire snapshot_valid;
    wire [W-1:0] snapshot_count;
    wire [R-1:0] snapshot_round;
    wire [RW-1:0] read_data;
    wire read_valid;
    wire read_ack;

    event_counter dut (
        .clk(clk),
        .rst(rst),
        .event_i(event_in),
        .clear(clear),
        .clear_event(clear_event),
        .count(count),
        .round(round),
        .snapshot_req(snapshot_req),
        .snapshot_ack(snapshot_ack),
        .snapshot_valid(snapshot_valid),
        .snapshot_count(snapshot_count),
        .snapshot_round(snapshot_round),
        .read_addr(read_addr),
        .read_en(read_en),
        .read_data(read_data),
        .read_valid(read_valid),
        .read_ack(read_ack)
    );

    always #5 clk = ~clk;

    initial begin
        $dumpfile("wave.vcd");
        $dumpvars(0, tb_event_counter);
    end

    integer vector_fd;
    integer trace_fd;
    integer accepted_fd;
    integer cycle;
    integer scanned;
    integer f_rst;
    integer f_event;
    integer f_clear;
    integer f_snapshot_req;
    integer f_read_en;
    integer f_addr;

    initial begin
        vector_fd = $fopen("vectors.txt", "r");
        trace_fd = $fopen("trace.txt", "w");
        accepted_fd = $fopen("accepted.txt", "w");
        if (vector_fd == 0 || trace_fd == 0 || accepted_fd == 0) begin
            $display("failed to open verification files");
            $finish(2);
        end

        for (cycle = 0; cycle < ROWS; cycle = cycle + 1) begin
            scanned = $fscanf(vector_fd, "%d %d %d %d %d %d\n",
                f_rst, f_event, f_clear, f_snapshot_req, f_read_en, f_addr);
            if (scanned != 6) begin
                $display("bad vector at cycle %0d, scanned=%0d", cycle, scanned);
                $finish(3);
            end

            rst = f_rst[0];
            event_in = f_event[0];
            clear = f_clear[0];
            snapshot_req = f_snapshot_req[0];
            read_en = f_read_en[0];
            read_addr = f_addr[1-1:0];

            @(posedge clk);
            #1;
            $fdisplay(trace_fd,
                "%0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d %0d",
                cycle, rst, event_in, clear, snapshot_req, read_en, read_addr,
                count, round, snapshot_count, snapshot_round, snapshot_valid,
                snapshot_ack, read_data, read_valid, read_ack, clear_event);
            if (read_ack) begin
                $fdisplay(accepted_fd, "%0d %0d %0d", cycle, read_addr, read_data);
            end

            if (cycle != ROWS - 1) begin
                @(negedge clk);
            end
        end

        #10;
        $fclose(vector_fd);
        $fclose(trace_fd);
        $fclose(accepted_fd);
        $finish(0);
    end
endmodule
