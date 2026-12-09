`timescale 1ns/1ps

module tb_replay;
    localparam int ADDR_WIDTH = 16;
    localparam int DATA_WIDTH = 32;
    localparam int TAG_WIDTH = 2;
    localparam int GEN_WIDTH = 2;

    localparam logic [3:0] STATUS_NEW = 4'd0;
    localparam logic [3:0] STATUS_REPLAY = 4'd1;
    localparam logic [3:0] STATUS_CONFLICT = 4'd2;
    localparam logic [3:0] STATUS_WRAP = 4'd3;
    localparam logic [3:0] STATUS_NO_EFFECT = 4'd4;

    logic clk = 1'b0;
    logic rst = 1'b1;

    logic s_cpuif_req;
    logic s_cpuif_req_is_wr;
    logic [ADDR_WIDTH-1:0] s_cpuif_addr;
    logic [DATA_WIDTH-1:0] s_cpuif_wr_data;
    logic [DATA_WIDTH-1:0] s_cpuif_wr_biten;
    wire s_cpuif_req_stall_wr;
    wire s_cpuif_req_stall_rd;
    wire s_cpuif_rd_ack;
    wire s_cpuif_rd_err;
    wire [DATA_WIDTH-1:0] s_cpuif_rd_data;
    wire s_cpuif_wr_ack;
    wire s_cpuif_wr_err;

    logic [TAG_WIDTH-1:0] wr_replay_tag;
    logic wr_replay_release_valid;
    logic [TAG_WIDTH-1:0] wr_replay_release_tag;
    wire wr_replay_response_valid;
    wire [TAG_WIDTH-1:0] wr_replay_response_tag;
    wire [3:0] wr_replay_response_status;
    wire [GEN_WIDTH-1:0] wr_replay_generation;
    wire [DATA_WIDTH-1:0] wr_replay_response_mask;
    wire [TAG_WIDTH:0] wr_replay_occupied;

    integer errors = 0;

    always #5 clk = ~clk;

    replay_block dut (.*);

    initial begin
        #200000;
        $display("REPLAY_TIMEOUT");
        $fatal(1, "replay test timed out");
    end

    task automatic check_data(
        input [DATA_WIDTH-1:0] actual,
        input [DATA_WIDTH-1:0] expected,
        input string label
    );
        if (actual !== expected) begin
            $error("DATA mismatch %s: actual=0x%08h expected=0x%08h", label, actual, expected);
            errors++;
        end else begin
            $display("PASS data %s 0x%08h", label, actual);
        end
    endtask

    task automatic check_status(input [3:0] actual, input [3:0] expected, input string label);
        if (actual !== expected) begin
            $error("STATUS mismatch %s: actual=%0d expected=%0d", label, actual, expected);
            errors++;
        end else begin
            $display("PASS status %s=%0d", label, actual);
        end
    endtask

    task automatic check_count(input [TAG_WIDTH:0] actual, input [TAG_WIDTH:0] expected, input string label);
        if (actual !== expected) begin
            $error("OCCUPIED mismatch %s: actual=%0d expected=%0d", label, actual, expected);
            errors++;
        end else begin
            $display("PASS occupied %s=%0d", label, actual);
        end
    endtask

    task automatic apply_reset();
        rst = 1'b1;
        s_cpuif_req = 1'b0;
        s_cpuif_req_is_wr = 1'b0;
        s_cpuif_addr = '0;
        s_cpuif_wr_data = '0;
        s_cpuif_wr_biten = '0;
        wr_replay_tag = '0;
        wr_replay_release_valid = 1'b0;
        wr_replay_release_tag = '0;
        repeat (3) @(posedge clk);
        rst = 1'b0;
        repeat (2) @(posedge clk);
    endtask

    task automatic write_txn(
        input [ADDR_WIDTH-1:0] addr,
        input [DATA_WIDTH-1:0] data,
        input [DATA_WIDTH-1:0] mask,
        input [TAG_WIDTH-1:0] tag,
        output [3:0] status,
        output [TAG_WIDTH-1:0] response_tag,
        output [GEN_WIDTH-1:0] generation,
        output [DATA_WIDTH-1:0] response_mask,
        output [TAG_WIDTH:0] occupied,
        input logic do_release = 1'b0
    );
        @(negedge clk);
        s_cpuif_req = 1'b1;
        s_cpuif_req_is_wr = 1'b1;
        s_cpuif_addr = addr;
        s_cpuif_wr_data = data;
        s_cpuif_wr_biten = mask;
        wr_replay_tag = tag;
        wr_replay_release_valid = do_release;
        wr_replay_release_tag = do_release ? tag : '0;
        #1;
        status = wr_replay_response_status;
        response_tag = wr_replay_response_tag;
        generation = wr_replay_generation;
        response_mask = wr_replay_response_mask;
        $display(
            "SAMPLE write addr=0x%04h tag=%0d status=%0d gen=%0d mask=0x%08h occ=%0d ack=%b err=%b",
            addr, tag, status, generation, response_mask, wr_replay_occupied,
            s_cpuif_wr_ack, s_cpuif_wr_err
        );
        @(posedge clk);
        #1;
        if (s_cpuif_wr_ack !== 1'b1) begin
            $error("write ack missing for addr=0x%04h tag=%0d", addr, tag);
            errors++;
        end
        occupied = wr_replay_occupied;
        @(negedge clk);
        s_cpuif_req = 1'b0;
        s_cpuif_req_is_wr = 1'b0;
        s_cpuif_addr = '0;
        s_cpuif_wr_data = '0;
        s_cpuif_wr_biten = '0;
        wr_replay_tag = '0;
        wr_replay_release_valid = 1'b0;
        wr_replay_release_tag = '0;
    endtask

    task automatic read_txn(
        input [ADDR_WIDTH-1:0] addr,
        output [DATA_WIDTH-1:0] value
    );
        @(negedge clk);
        s_cpuif_req = 1'b1;
        s_cpuif_req_is_wr = 1'b0;
        s_cpuif_addr = addr;
        @(posedge clk);
        #1;
        if (s_cpuif_rd_ack !== 1'b1) begin
            $error("read ack missing for addr=0x%04h", addr);
            errors++;
        end
        value = s_cpuif_rd_data;
        $display("SAMPLE read addr=0x%04h data=0x%08h ack=%b err=%b", addr, value, s_cpuif_rd_ack, s_cpuif_rd_err);
        @(negedge clk);
        s_cpuif_req = 1'b0;
        s_cpuif_addr = '0;
    endtask

    task automatic release_tag(input [TAG_WIDTH-1:0] tag);
        @(negedge clk);
        wr_replay_release_valid = 1'b1;
        wr_replay_release_tag = tag;
        @(posedge clk);
        #1;
        @(negedge clk);
        wr_replay_release_valid = 1'b0;
        wr_replay_release_tag = '0;
    endtask

    logic [DATA_WIDTH-1:0] read_value;
    logic [3:0] status;
    logic [TAG_WIDTH-1:0] response_tag;
    logic [GEN_WIDTH-1:0] generation;
    logic [DATA_WIDTH-1:0] response_mask;
    logic [TAG_WIDTH:0] occupied;

    initial begin
        apply_reset();

        read_txn(16'h0000, read_value);
        check_data(read_value, 32'h0000_00F0, "initial control");

        // Canonical replay-toggle acceptance sequence.
        write_txn(16'h0000, 32'h0000_0100, 32'h0000_0F00, 2'd0,
                  status, response_tag, generation, response_mask, occupied);
        check_status(status, STATUS_NEW, "first tagged write");
        check_data(response_mask, 32'h0000_0F00, "first response mask");
        check_count(occupied, 3'd1, "first occupancy");
        read_txn(16'h0000, read_value);
        check_data(read_value, 32'h0000_01F0, "after first toggle");

        write_txn(16'h0000, 32'h0000_0100, 32'h0000_0F00, 2'd0,
                  status, response_tag, generation, response_mask, occupied);
        check_status(status, STATUS_REPLAY, "same tag retry");
        check_data(response_mask, 32'h0000_0F00, "retry original mask");
        check_count(occupied, 3'd1, "retry occupancy");
        read_txn(16'h0000, read_value);
        check_data(read_value, 32'h0000_01F0, "after retry");

        write_txn(16'h0000, 32'h0000_0100, 32'h0000_0F00, 2'd1,
                  status, response_tag, generation, response_mask, occupied);
        check_status(status, STATUS_NEW, "identical payload new tag");
        check_count(occupied, 3'd2, "new tag occupancy");
        read_txn(16'h0000, read_value);
        check_data(read_value, 32'h0000_00F0, "after distinct tag");

        write_txn(16'h0000, 32'h0000_0200, 32'h0000_0F00, 2'd0,
                  status, response_tag, generation, response_mask, occupied);
        check_status(status, STATUS_CONFLICT, "identity conflict");
        check_count(occupied, 3'd2, "conflict keeps occupancy");
        read_txn(16'h0000, read_value);
        check_data(read_value, 32'h0000_00F0, "conflict is suppressed");

        write_txn(16'h0000, 32'h0000_0100, 32'h0000_0000, 2'd2,
                  status, response_tag, generation, response_mask, occupied);
        check_status(status, STATUS_NO_EFFECT, "empty mask");
        check_data(response_mask, 32'h0000_0000, "empty response mask");
        check_count(occupied, 3'd2, "empty mask does not allocate");
        read_txn(16'h0000, read_value);
        check_data(read_value, 32'h0000_00F0, "empty mask leaves state");

        release_tag(2'd0);
        check_count(wr_replay_occupied, 3'd1, "after release tag 0");

        write_txn(16'h0000, 32'h0000_0200, 32'h0000_0F00, 2'd0,
                  status, response_tag, generation, response_mask, occupied);
        check_status(status, STATUS_WRAP, "legal tag reuse");
        check_status(generation, 2'd1, "reuse generation");
        check_count(occupied, 3'd2, "reuse reallocates tag");
        read_txn(16'h0000, read_value);
        check_data(read_value, 32'h0000_02F0, "reused write executes once");

        write_txn(16'h0000, 32'h0000_0100, 32'h0000_0F00, 2'd0,
                  status, response_tag, generation, response_mask, occupied);
        check_status(status, STATUS_CONFLICT, "late old copy conflicts");
        read_txn(16'h0000, read_value);
        check_data(read_value, 32'h0000_02F0, "late old copy suppressed");

        write_txn(16'h0000, 32'h0000_0200, 32'h0000_0F00, 2'd0,
                  status, response_tag, generation, response_mask, occupied);
        check_status(status, STATUS_REPLAY, "reused request retry");
        read_txn(16'h0000, read_value);
        check_data(read_value, 32'h0000_02F0, "reused request retry stable");

        release_tag(2'd0);
        release_tag(2'd1);
        check_count(wr_replay_occupied, 3'd0, "all history released");

        // A partial wide-register mask must be echoed and applied at bit
        // granularity, while a retry does not change the wide register again.
        apply_reset();
        read_txn(16'h0010, read_value);
        check_data(read_value, 32'h0000_FF00, "wide low reset");

        write_txn(16'h0010, 32'h0000_0001, 32'h0000_0001, 2'd0,
                  status, response_tag, generation, response_mask, occupied);
        check_status(status, STATUS_NEW, "wide partial first write");
        check_data(response_mask, 32'h0000_0001, "wide partial mask granularity");
        read_txn(16'h0010, read_value);
        check_data(read_value, 32'h0000_FF01, "wide partial toggle");

        write_txn(16'h0010, 32'h0000_0001, 32'h0000_0001, 2'd0,
                  status, response_tag, generation, response_mask, occupied);
        check_status(status, STATUS_REPLAY, "wide partial retry");
        check_data(response_mask, 32'h0000_0001, "wide retry original mask");
        read_txn(16'h0010, read_value);
        check_data(read_value, 32'h0000_FF01, "wide partial retry stable");

        // Release and same-cycle reuse must admit the new payload once.
        write_txn(16'h0000, 32'h0000_0100, 32'h0000_0F00, 2'd0,
                  status, response_tag, generation, response_mask, occupied, 1'b1);
        check_status(status, STATUS_WRAP, "release and same-cycle reuse");
        check_count(occupied, 3'd1, "same-cycle reuse occupation");
        read_txn(16'h0000, read_value);
        check_data(read_value, 32'h0000_01F0, "same-cycle reuse executes");

        // Requests with an invalid address must not allocate replay history.
        apply_reset();
        write_txn(16'h0020, 32'h0000_0100, 32'h0000_0F00, 2'd0,
                  status, response_tag, generation, response_mask, occupied);
        check_status(status, STATUS_NEW, "invalid address classification");
        check_count(occupied, 3'd0, "invalid address not tracked");
        read_txn(16'h0000, read_value);
        check_data(read_value, 32'h0000_00F0, "invalid address leaves fields");

        if (errors == 0) begin
            $display("REPLAY_TEST_PASS");
            $finish(0);
        end else begin
            $display("REPLAY_TEST_FAIL errors=%0d", errors);
            $fatal(1, "replay test failed with %0d errors", errors);
        end
    end
endmodule
