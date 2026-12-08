`timescale 1ns/1ps
module tb_sort8_stable;

    reg clk;
    reg rst_n;
    reg [63:0] in_key;
    reg [63:0] in_tag;
    reg [7:0] in_valid;
    reg sort_dir;
    reg frame_valid;
    reg out_ready;
    wire frame_ready;
    wire out_frame_valid;
    wire [63:0] out_key;
    wire [63:0] out_tag;
    wire [7:0] out_lane_valid;
    wire [23:0] out_slot;
    wire [3:0] out_count;

    integer error_count;
    integer lane_check_count;

    sort8_stable #(.KEY_WIDTH(8), .TAG_WIDTH(8)) dut (
        .clk(clk), .rst_n(rst_n),
        .in_key(in_key), .in_tag(in_tag), .in_valid(in_valid),
        .sort_dir(sort_dir), .frame_valid(frame_valid), .frame_ready(frame_ready),
        .out_frame_valid(out_frame_valid), .out_ready(out_ready),
        .out_key(out_key), .out_tag(out_tag),
        .out_lane_valid(out_lane_valid), .out_slot(out_slot), .out_count(out_count)
    );

    always #5 clk = ~clk;

    task automatic drive_inputs;
        input [63:0] key_value;
        input [63:0] tag_value;
        input [7:0] valid_value;
        input direction_value;
        begin
            in_key = key_value;
            in_tag = tag_value;
            in_valid = valid_value;
            sort_dir = direction_value;
        end
    endtask

    task automatic check_outputs;
        input [63:0] exp_key;
        input [63:0] exp_tag;
        input [7:0] exp_valid;
        input [23:0] exp_slot;
        input [3:0] exp_count;
        input integer case_id;
        input verbose;
        integer lane;
        begin
            for (lane = 0; lane < 8; lane = lane + 1) begin
                lane_check_count = lane_check_count + 1;
                if (verbose) begin
                    $display("  CASE %0d LANE %0d valid=%b/%b key=0x%02h/0x%02h tag=0x%02h/0x%02h slot=%0d/%0d",
                        case_id, lane, out_lane_valid[lane], exp_valid[lane],
                        out_key[lane*8 +: 8], exp_key[lane*8 +: 8],
                        out_tag[lane*8 +: 8], exp_tag[lane*8 +: 8],
                        out_slot[lane*3 +: 3], exp_slot[lane*3 +: 3]);
                end
                if (out_lane_valid[lane] !== exp_valid[lane]) begin
                    error_count = error_count + 1;
                    $display("ERROR CASE %0d LANE %0d valid got %b expected %b",
                        case_id, lane, out_lane_valid[lane], exp_valid[lane]);
                end
                if (out_key[lane*8 +: 8] !== exp_key[lane*8 +: 8]) begin
                    error_count = error_count + 1;
                    $display("ERROR CASE %0d LANE %0d key got 0x%02h expected 0x%02h",
                        case_id, lane, out_key[lane*8 +: 8], exp_key[lane*8 +: 8]);
                end
                if (out_tag[lane*8 +: 8] !== exp_tag[lane*8 +: 8]) begin
                    error_count = error_count + 1;
                    $display("ERROR CASE %0d LANE %0d tag got 0x%02h expected 0x%02h",
                        case_id, lane, out_tag[lane*8 +: 8], exp_tag[lane*8 +: 8]);
                end
                if (out_slot[lane*3 +: 3] !== exp_slot[lane*3 +: 3]) begin
                    error_count = error_count + 1;
                    $display("ERROR CASE %0d LANE %0d slot got %0d expected %0d",
                        case_id, lane, out_slot[lane*3 +: 3], exp_slot[lane*3 +: 3]);
                end
            end
            if (out_frame_valid !== 1'b1) begin
                error_count = error_count + 1;
                $display("ERROR CASE %0d frame_valid got %b expected 1", case_id, out_frame_valid);
            end
            if (out_count !== exp_count) begin
                error_count = error_count + 1;
                $display("ERROR CASE %0d count got %0d expected %0d", case_id, out_count, exp_count);
            end
        end
    endtask

    task automatic run_directed;
        input [63:0] in_key_value;
        input [63:0] in_tag_value;
        input [7:0] in_valid_value;
        input direction_value;
        input [63:0] exp_key;
        input [63:0] exp_tag;
        input [7:0] exp_valid;
        input [23:0] exp_slot;
        input [3:0] exp_count;
        input integer case_id;
        begin
            @(negedge clk);
            drive_inputs(in_key_value, in_tag_value, in_valid_value, direction_value);
            frame_valid = 1'b1;
            out_ready = 1'b1;
            @(posedge clk);
            @(negedge clk);
            check_outputs(exp_key, exp_tag, exp_valid, exp_slot, exp_count, case_id, 1);
            frame_valid = 1'b0;
        end
    endtask

    initial begin
        clk = 1'b0;
        rst_n = 1'b0;
        frame_valid = 1'b0;
        out_ready = 1'b1;
        error_count = 0;
        lane_check_count = 0;
        #28 rst_n = 1'b1;
        @(negedge clk);
        $display("TB_START lanes=8 key_width=8 tag_width=8");

        $display("=== DIRECTED alternating_extrema direction=0 ===");
            run_directed(64'h03FA02FC01FE00FF, 64'hA7A6A5A4A3A2A1A0, 8'b11111111, 1'b0, 64'hFFFEFCFA03020100, 64'hA0A2A4A6A7A5A3A1, 8'b11111111, 24'h0A6F59, 4'd8, 0);
        $display("=== DIRECTED alternating_extrema direction=1 ===");
            run_directed(64'h03FA02FC01FE00FF, 64'hA7A6A5A4A3A2A1A0, 8'b11111111, 1'b1, 64'h00010203FAFCFEFF, 64'hA1A3A5A7A6A4A2A0, 8'b11111111, 24'h2EFD10, 4'd8, 1);
        $display("=== DIRECTED two_duplicate_groups direction=0 ===");
            run_directed(64'h8822FF6644882200, 64'hD7D6D5D4D3D2D1D0, 8'b11111111, 1'b0, 64'hFF88886644222200, 64'hD5D7D2D4D3D6D1D0, 8'b11111111, 24'hBD4788, 4'd8, 2);
        $display("=== DIRECTED two_duplicate_groups direction=1 ===");
            run_directed(64'h8822FF6644882200, 64'hD7D6D5D4D3D2D1D0, 8'b11111111, 1'b1, 64'h00222244668888FF, 64'hD0D6D1D3D4D7D2D5, 8'b11111111, 24'h18B9D5, 4'd8, 3);
        $display("=== DIRECTED sparse_far_duplicate direction=0 ===");
            run_directed(64'h5A00AA001100005A, 64'hB700B500B30000B0, 8'b10101001, 1'b0, 64'h00000000AA5A5A11, 64'h00000000B5B7B0B3, 8'b00001111, 24'hD11BC3, 4'd4, 4);
        $display("=== DIRECTED sparse_far_duplicate direction=1 ===");
            run_directed(64'h5A00AA001100005A, 64'hB700B500B30000B0, 8'b10101001, 1'b1, 64'h00000000115A5AAA, 64'h00000000B3B7B0B5, 8'b00001111, 24'hD117C5, 4'd4, 5);
        $display("=== DIRECTED all_empty direction=0 ===");
            run_directed(64'h0000000000000000, 64'h0000000000000000, 8'b00000000, 1'b0, 64'h0000000000000000, 64'h0000000000000000, 8'b00000000, 24'hFAC688, 4'd0, 6);
        $display("=== DIRECTED all_empty direction=1 ===");
            run_directed(64'h0000000000000000, 64'h0000000000000000, 8'b00000000, 1'b1, 64'h0000000000000000, 64'h0000000000000000, 8'b00000000, 24'hFAC688, 4'd0, 7);
        $display("=== DIRECTED group_seven direction=0 ===");
            run_directed(64'h006B6B6B6B6B6B6B, 64'h00C6C5C4C3C2C1C0, 8'b01111111, 1'b0, 64'h006B6B6B6B6B6B6B, 64'h00C6C5C4C3C2C1C0, 8'b01111111, 24'hFAC688, 4'd7, 8);
        $display("=== DIRECTED group_seven direction=1 ===");
            run_directed(64'h006B6B6B6B6B6B6B, 64'h00C6C5C4C3C2C1C0, 8'b01111111, 1'b1, 64'h006B6B6B6B6B6B6B, 64'h00C6C5C4C3C2C1C0, 8'b01111111, 24'hFAC688, 4'd7, 9);
        $display("=== DIRECTED group_one_survivor direction=0 ===");
            run_directed(64'h006B000000000000, 64'h00C6000000000000, 8'b01000000, 1'b0, 64'h000000000000006B, 64'h00000000000000C6, 8'b00000001, 24'hF63446, 4'd1, 10);
        $display("=== DIRECTED group_one_survivor direction=1 ===");
            run_directed(64'h006B000000000000, 64'h00C6000000000000, 8'b01000000, 1'b1, 64'h000000000000006B, 64'h00000000000000C6, 8'b00000001, 24'hF63446, 4'd1, 11);
        $display("=== DIRECTED random_00 direction=0 ===");
            run_directed(64'h0E0C53340980CAC5, 64'hD9A07A5937281037, 8'b01100111, 1'b0, 64'h000000CAC580530C, 64'h0000001037287AA0, 8'b00011111, 24'hF190AE, 4'd5, 12);
        $display("=== DIRECTED random_00 direction=1 ===");
            run_directed(64'h0E0C53340980CAC5, 64'hD9A07A5937281037, 8'b01100111, 1'b1, 64'h0000000C5380C5CA, 64'h000000A07A283710, 8'b00011111, 24'hF1EA81, 4'd5, 13);
        $display("=== DIRECTED random_01 direction=0 ===");
            run_directed(64'hD13C96AE3F70E38D, 64'h767ABD3AC52677AC, 8'b10110101, 1'b0, 64'h000000D1AE968D70, 64'h000000763ABDAC26, 8'b00011111, 24'hCCF942, 4'd5, 14);
        $display("=== DIRECTED random_01 direction=1 ===");
            run_directed(64'hD13C96AE3F70E38D, 64'h767ABD3AC52677AC, 8'b10110101, 1'b1, 64'h000000708D96AED1, 64'h00000026ACBD3A76, 8'b00011111, 24'hCCA167, 4'd5, 15);
        $display("=== DIRECTED random_02 direction=0 ===");
            run_directed(64'hF8AA90345EAEE532, 64'h16F529C1B402C337, 8'b00101101, 1'b0, 64'h00000000AE905E32, 64'h000000000229B437, 8'b00001111, 24'hFA1558, 4'd4, 16);
        $display("=== DIRECTED random_02 direction=1 ===");
            run_directed(64'hF8AA90345EAEE532, 64'h16F529C1B402C337, 8'b00101101, 1'b1, 64'h00000000325E90AE, 64'h0000000037B42902, 8'b00001111, 24'hFA10EA, 4'd4, 17);
        $display("=== DIRECTED random_03 direction=0 ===");
            run_directed(64'h12308D777F3ED2D9, 64'h59E3452767B358C2, 8'b11000011, 1'b0, 64'h00000000D9D23012, 64'h00000000C258E359, 8'b00001111, 24'hB1A077, 4'd4, 18);
        $display("=== DIRECTED random_03 direction=1 ===");
            run_directed(64'h12308D777F3ED2D9, 64'h59E3452767B358C2, 8'b11000011, 1'b1, 64'h000000001230D2D9, 64'h0000000059E358C2, 8'b00001111, 24'hB1AF88, 4'd4, 19);
        $display("=== DIRECTED random_04 direction=0 ===");
            run_directed(64'h30779A969509B5CF, 64'h1C52517E81C30C48, 8'b11001111, 1'b0, 64'h0000CFB595773009, 64'h0000480C81521CC3, 8'b00111111, 24'hB017BA, 4'd6, 20);
        $display("=== DIRECTED random_04 direction=1 ===");
            run_directed(64'h30779A969509B5CF, 64'h1C52517E81C30C48, 8'b11001111, 1'b1, 64'h000009307795B5CF, 64'h0000C31C52810C48, 8'b00111111, 24'hB17CC8, 4'd6, 21);
        $display("=== DIRECTED random_05 direction=0 ===");
            run_directed(64'h890F638E24C35B4C, 64'h7749469D55322F11, 8'b11100111, 1'b0, 64'h0000C389635B4C0F, 64'h00003277462F1149, 8'b00111111, 24'h8D7A46, 4'd6, 22);
        $display("=== DIRECTED random_05 direction=1 ===");
            run_directed(64'h890F638E24C35B4C, 64'h7749469D55322F11, 8'b11100111, 1'b1, 64'h00000F4C5B6389C3, 64'h000049112F467732, 8'b00111111, 24'h8F037A, 4'd6, 23);
        $display("=== DIRECTED random_06 direction=0 ===");
            run_directed(64'h76C1C52D7EB31D2C, 64'hF3809B1E381A8BB5, 8'b01011001, 1'b0, 64'h00000000C17E2D2C, 64'h0000000080381EB5, 8'b00001111, 24'hF51CE0, 4'd4, 24);
        $display("=== DIRECTED random_06 direction=1 ===");
            run_directed(64'h76C1C52D7EB31D2C, 64'hF3809B1E381A8BB5, 8'b01011001, 1'b1, 64'h000000002C2D7EC1, 64'h00000000B51E3880, 8'b00001111, 24'hF5111E, 4'd4, 25);
        $display("=== DIRECTED random_07 direction=0 ===");
            run_directed(64'h29D90069730A0302, 64'hA535E3CFB62F1B6D, 8'b00010001, 1'b0, 64'h0000000000006902, 64'h000000000000CF6D, 8'b00000011, 24'hFAB460, 4'd2, 26);
        $display("=== DIRECTED random_07 direction=1 ===");
            run_directed(64'h29D90069730A0302, 64'hA535E3CFB62F1B6D, 8'b00010001, 1'b1, 64'h0000000000000269, 64'h0000000000006DCF, 8'b00000011, 24'hFAB444, 4'd2, 27);
        $display("=== DIRECTED random_08 direction=0 ===");
            run_directed(64'h6FD2BEDC7D5F7880, 64'hCA419BDA7877E6B7, 8'b01010001, 1'b0, 64'h0000000000DCD280, 64'h0000000000DA41B7, 8'b00000111, 24'hF5A330, 4'd3, 28);
        $display("=== DIRECTED random_08 direction=1 ===");
            run_directed(64'h6FD2BEDC7D5F7880, 64'hCA419BDA7877E6B7, 8'b01010001, 1'b1, 64'h000000000080D2DC, 64'h0000000000B741DA, 8'b00000111, 24'hF5A234, 4'd3, 29);
        $display("=== DIRECTED random_09 direction=0 ===");
            run_directed(64'h08357AFEACAD8C3F, 64'hFF83D4F62375AEB5, 8'b01001110, 1'b0, 64'h00000000ADAC8C35, 64'h000000007523AE83, 8'b00001111, 24'hF604CE, 4'd4, 30);
        $display("=== DIRECTED random_09 direction=1 ===");
            run_directed(64'h08357AFEACAD8C3F, 64'hFF83D4F62375AEB5, 8'b01001110, 1'b1, 64'h00000000358CACAD, 64'h0000000083AE2375, 8'b00001111, 24'hF60C5A, 4'd4, 31);
        $display("=== DIRECTED random_10 direction=0 ===");
            run_directed(64'h5DEBCF93B3E9E394, 64'hA2AB6411F532ADE6, 8'b00010111, 1'b0, 64'h00000000E9E39493, 64'h0000000032ADE611, 8'b00001111, 24'hFAB444, 4'd4, 32);
        $display("=== DIRECTED random_10 direction=1 ===");
            run_directed(64'h5DEBCF93B3E9E394, 64'hA2AB6411F532ADE6, 8'b00010111, 1'b1, 64'h000000009394E3E9, 64'h0000000011E6AD32, 8'b00001111, 24'hFAB80A, 4'd4, 33);
        $display("=== DIRECTED random_11 direction=0 ===");
            run_directed(64'h90AC9B4649EC8009, 64'h65B5411A7EF822A9, 8'b01001101, 1'b0, 64'h00000000ECAC4909, 64'h00000000F8B57EA9, 8'b00001111, 24'hF61598, 4'd4, 34);
        $display("=== DIRECTED random_11 direction=1 ===");
            run_directed(64'h90AC9B4649EC8009, 64'h65B5411A7EF822A9, 8'b01001101, 1'b1, 64'h000000000949ACEC, 64'h00000000A97EB5F8, 8'b00001111, 24'hF610F2, 4'd4, 35);
        $display("=== DIRECTED random_12 direction=0 ===");
            run_directed(64'hA167FCC1A4F51C1F, 64'h1F47D9C13C5CE521, 8'b10010010, 1'b0, 64'h0000000000C1A11C, 64'h0000000000C11FE5, 8'b00000111, 24'hD5A139, 4'd3, 36);
        $display("=== DIRECTED random_12 direction=1 ===");
            run_directed(64'hA167FCC1A4F51C1F, 64'h1F47D9C13C5CE521, 8'b10010010, 1'b1, 64'h00000000001CA1C1, 64'h0000000000E51FC1, 8'b00000111, 24'hD5A07C, 4'd3, 37);
        $display("=== DIRECTED random_13 direction=0 ===");
            run_directed(64'h19726F9A65987FEE, 64'h3492DECBDAF8953B, 8'b10100111, 1'b0, 64'h000000EE987F6F19, 64'h0000003BF895DE34, 8'b00011111, 24'hD1846F, 4'd5, 38);
        $display("=== DIRECTED random_13 direction=1 ===");
            run_directed(64'h19726F9A65987FEE, 64'h3492DECBDAF8953B, 8'b10100111, 1'b1, 64'h000000196F7F98EE, 64'h00000034DE95F83B, 8'b00011111, 24'hD1FA50, 4'd5, 39);
        $display("=== DIRECTED random_14 direction=0 ===");
            run_directed(64'hDCBE2E5A496C299E, 64'hF8C8A08B28173ED5, 8'b01110110, 1'b0, 64'h000000BE6C5A2E29, 64'h000000C8178BA03E, 8'b00011111, 24'hEC6529, 4'd5, 40);
        $display("=== DIRECTED random_14 direction=1 ===");
            run_directed(64'hDCBE2E5A496C299E, 64'hF8C8A08B28173ED5, 8'b01110110, 1'b1, 64'h000000292E5A6CBE, 64'h0000003EA08B17C8, 8'b00011111, 24'hEC1B16, 4'd5, 41);
        $display("=== DIRECTED random_15 direction=0 ===");
            run_directed(64'h7BEF1DBA6C4A1B02, 64'h5DCD04D9676E6D0E, 8'b11001111, 1'b0, 64'h0000EF7B6C4A1B02, 64'h0000CD5D676E6D0E, 8'b00111111, 24'hB37688, 4'd6, 42);
        $display("=== DIRECTED random_15 direction=1 ===");
            run_directed(64'h7BEF1DBA6C4A1B02, 64'h5DCD04D9676E6D0E, 8'b11001111, 1'b1, 64'h0000021B4A6C7BEF, 64'h00000E6D6E675DCD, 8'b00111111, 24'hB014FE, 4'd6, 43);
        $display("=== STALL_PAUSE_AND_THROUGHPUT ===");
        begin : stall_sequence
            integer pause_cycle;
            @(negedge clk);
            drive_inputs(64'h03FA02FC01FE00FF, 64'hA7A6A5A4A3A2A1A0, 8'b11111111, 1'b0);
            frame_valid = 1'b1;
            out_ready = 1'b1;
            @(posedge clk);
            @(negedge clk);
            check_outputs(64'hFFFEFCFA03020100, 64'hA0A2A4A6A7A5A3A1, 8'b11111111, 24'h0A6F59, 4'd8, 1001, 1);
            out_ready = 1'b0;
            drive_inputs(64'h5A00AA001100005A, 64'hB700B500B30000B0, 8'b10101001, 1'b1);
            for (pause_cycle = 0; pause_cycle < 6; pause_cycle = pause_cycle + 1) begin
                @(negedge clk);
                check_outputs(64'hFFFEFCFA03020100, 64'hA0A2A4A6A7A5A3A1, 8'b11111111, 24'h0A6F59, 4'd8, 1100 + pause_cycle, 0);
                if (frame_ready !== 1'b0) begin
                    error_count = error_count + 1;
                    $display("ERROR pause frame_ready=%b while out_ready=0", frame_ready);
                end
                $display("PAUSE_HOLD cycle=%0d out_ready=%b frame_ready=%b held_tag0=0x%02h",
                    pause_cycle, out_ready, frame_ready, out_tag[7:0]);
            end
            out_ready = 1'b1;
            @(posedge clk);
            @(negedge clk);
            check_outputs(64'h00000000115A5AAA, 64'h00000000B3B7B0B5, 8'b00001111, 24'hD117C5, 4'd4, 1200, 1);
            $display("RESUME_ACCEPT_AT_NEXT_POSEDGE result_checked_one_cycle_later");
            drive_inputs(64'h8822FF6644882200, 64'hD7D6D5D4D3D2D1D0, 8'b11111111, 1'b0);
            @(posedge clk);
            @(negedge clk);
            check_outputs(64'hFF88886644222200, 64'hD5D7D2D4D3D6D1D0, 8'b11111111, 24'hBD4788, 4'd8, 1300, 1);
            drive_inputs(64'h006B6B6B6B6B6B6B, 64'h00C6C5C4C3C2C1C0, 8'b01111111, 1'b0);
            drive_inputs(64'h006B6B6B6B6B6B6B, 64'h00C6C5C4C3C2C1C0, 8'b01111111, 1'b0);
            @(posedge clk);
            @(negedge clk);
            check_outputs(64'h006B6B6B6B6B6B6B, 64'h00C6C5C4C3C2C1C0, 8'b01111111, 24'hFAC688, 4'd7, 1301, 1);
            drive_inputs(64'h006B000000000000, 64'h00C6000000000000, 8'b01000000, 1'b0);
            drive_inputs(64'h006B000000000000, 64'h00C6000000000000, 8'b01000000, 1'b0);
            @(posedge clk);
            @(negedge clk);
            check_outputs(64'h000000000000006B, 64'h00000000000000C6, 8'b00000001, 24'hF63446, 4'd1, 1302, 1);
            drive_inputs(64'h03FA02FC01FE00FF, 64'hA7A6A5A4A3A2A1A0, 8'b11111111, 1'b1);
            drive_inputs(64'h03FA02FC01FE00FF, 64'hA7A6A5A4A3A2A1A0, 8'b11111111, 1'b1);
            @(posedge clk);
            @(negedge clk);
            check_outputs(64'h00010203FAFCFEFF, 64'hA1A3A5A7A6A4A2A0, 8'b11111111, 24'h2EFD10, 4'd8, 1303, 1);
            frame_valid = 1'b0;
            $display("THROUGHPUT_BACK_TO_BACK_FRAMES=4_CYCLES=4");
        end
        $display("LANE_CHECKS=%0d expected=448", lane_check_count);
        if (lane_check_count != 448) begin
            error_count = error_count + 1;
            $display("ERROR lane check count mismatch");
        end
        if (error_count == 0) begin
            $display("SIMULATION_ALL_PASS");
        end else begin
            $display("SIMULATION_FAILED error_count=%0d", error_count);
        end
        $finish;
    end

    initial begin
        #100000 begin
            $display("WATCHDOG_TIMEOUT");
            $finish(1);
        end
    end
endmodule
