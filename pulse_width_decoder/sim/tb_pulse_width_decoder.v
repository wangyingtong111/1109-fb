// Self-checking Verilog testbench for pulse_width_decoder.
//
// Runs directed scenarios that exercise every specification point and prints
// PASS/FAIL.  A run is successful only when the final message is "ALL PASS".

`timescale 1ns/1ps

module tb_pulse_width_decoder;

   localparam integer WIDTH = 8;
   localparam integer FIFO_DEPTH = 2;

   localparam [1:0] STAT_INVALID     = 2'b00;
   localparam [1:0] STAT_EQUAL       = 2'b01;
   localparam [1:0] STAT_VALID_TRAIN = 2'b10;
   localparam [1:0] STAT_VALID_DATA  = 2'b11;

   reg             CLK = 0;
   reg             RST = 1;
   reg             din = 0;
   reg [WIDTH-1:0] threshold = 10;
   reg             train_n_data = 1;
   reg             rd_en = 0;

   wire [WIDTH-1:0] rd_count;
   wire [1:0]       rd_status;
   wire             rd_bit;
   wire             valid;
   wire             empty;
   wire             overflow;

   integer errors = 0;

   pulse_width_decoder
     #(
       .WIDTH(WIDTH),
       .FIFO_DEPTH(FIFO_DEPTH)
       )
   dut
     (
      .CLK(CLK),
      .RST(RST),
      .din(din),
      .threshold(threshold),
      .train_n_data(train_n_data),
      .rd_en(rd_en),
      .rd_count(rd_count),
      .rd_status(rd_status),
      .rd_bit(rd_bit),
      .valid(valid),
      .empty(empty),
      .overflow(overflow)
      );

   always #5 CLK = ~CLK;

   task automatic check_head;
      input [255:0] tag;
      input [WIDTH-1:0] exp_count;
      input [1:0]       exp_status;
      input             exp_bit;
      begin
         if (!valid || rd_count != exp_count || rd_status != exp_status ||
             rd_bit != exp_bit) begin
            $display("FAIL [%0s]: got (%0d,%0d,%0d) valid=%0d, want (%0d,%0d,%0d)",
                     tag, rd_count, rd_status, rd_bit, valid,
                     exp_count, exp_status, exp_bit);
            errors = errors + 1;
         end
      end
   endtask

   task automatic do_pulse;
      input integer     width_cycles;
      input [WIDTH-1:0] start_threshold;
      input             start_train;
      input [WIDTH-1:0] end_threshold;
      input             end_train;
      integer i;
      begin
         din = 1;
         threshold = start_threshold;
         train_n_data = start_train;
         @(posedge CLK);
         for (i = 1; i < width_cycles; i = i + 1) begin
            if (i == width_cycles - 1) begin
               // Change the calibration exactly at the pulse tail.
               threshold = end_threshold;
               train_n_data = end_train;
            end
            @(posedge CLK);
         end
         din = 0;
         @(posedge CLK);
      end
   endtask

   task automatic do_read;
      begin
         rd_en = 1;
         @(posedge CLK);
         rd_en = 0;
      end
   endtask

   initial begin
      // Reset.
      repeat (5) @(posedge CLK);
      RST = 0;
      repeat (3) @(posedge CLK);

      // Scenario 1: same width, two calibrations, tail change ignored.
      do_pulse(12, 8, 1, 4, 0);
      check_head("train-snapshot", 12, STAT_VALID_TRAIN, 1'b0);
      do_pulse(12, 16, 0, 20, 1);
      do_read();
      check_head("data-snapshot", 12, STAT_VALID_DATA, 1'b0);
      do_read();

      // Scenario 2: exact boundary equality.
      do_pulse(7, 7, 0, 9, 1);
      check_head("equal", 7, STAT_EQUAL, 1'b0);
      do_read();

      // Scenario 3: training short pulse decodes to 1.
      do_pulse(4, 8, 1, 8, 1);
      check_head("train-short", 4, STAT_VALID_TRAIN, 1'b1);
      do_read();

      // Scenario 4: data long pulse decodes to 1.
      do_pulse(12, 8, 0, 8, 0);
      check_head("data-long", 12, STAT_VALID_DATA, 1'b1);
      do_read();

      // Scenario 5: saturation, no wrap (WIDTH=8 -> 255).
      din = 1;
      threshold = 200;
      train_n_data = 0;
      @(posedge CLK);
      repeat (260) @(posedge CLK);
      din = 0;
      @(posedge CLK);
      check_head("saturated", 255, STAT_INVALID, 1'b0);
      do_read();

      // Scenario 6: overflow after two unread samples, order preserved.
      do_pulse(3, 5, 1, 5, 1);
      do_pulse(4, 5, 1, 5, 1);
      do_pulse(6, 5, 1, 5, 1);
      if (!overflow) begin
         $display("FAIL [overflow]: flag not raised");
         errors = errors + 1;
      end
      check_head("order-0", 3, STAT_VALID_TRAIN, 1'b1);
      do_read();
      check_head("order-1", 4, STAT_VALID_TRAIN, 1'b1);
      do_read();

      if (errors == 0)
        $display("ALL PASS: pulse_width_decoder directed testbench");
      else
        $display("FAILED: %0d error(s)", errors);
      $finish;
   end

endmodule
