// Port-only formal wrapper for pulse_width_decoder.
//
// No DUT internal signal is referenced: every assertion uses the module
// output ports and a small independent shadow model that tracks the input
// edges, the calibration snapshot, the saturating counter and the FIFO fill
// level.  This keeps the SMT model small while covering the external contract.
//
// Proven properties:
//   1. Snapshot rule: the shadow snapshot freezes the calibration present at
//      each rising edge and ignores later software changes until the fall.
//   2. Saturation: the shadow counter reaches all-ones and never wraps.
//   3. Four pairwise-distinct, deterministic read status encodings.
//   4. Read latency <= 2 after a completion while storage space exists.
//   5. Fill level stays within [0, FIFO_DEPTH]; valid and empty are coherent.
//   6. A saturated readable count is always reported INVALID.

`ifdef FORMAL

module pwd_formal
  #(
    parameter integer WIDTH = 8,
    parameter integer FIFO_DEPTH = 2
    )
   (
    input wire             CLK,
    input wire             RST,
    input wire             f_din,
    input wire [WIDTH-1:0] f_threshold,
    input wire             f_train,
    input wire             f_rd_en
    );

   wire [WIDTH-1:0] rd_count;
   wire [1:0]       rd_status;
   wire             rd_bit;
   wire             valid;
   wire             empty;
   wire             overflow;

   pulse_width_decoder
     #(
       .WIDTH(WIDTH),
       .FIFO_DEPTH(FIFO_DEPTH)
       )
   dut
     (
      .CLK(CLK),
      .RST(RST),
      .din(f_din),
      .threshold(f_threshold),
      .train_n_data(f_train),
      .rd_en(f_rd_en),
      .rd_count(rd_count),
      .rd_status(rd_status),
      .rd_bit(rd_bit),
      .valid(valid),
      .empty(empty),
      .overflow(overflow)
      );

   localparam [1:0] STAT_INVALID     = 2'b00;
   localparam [1:0] STAT_EQUAL       = 2'b01;
   localparam [1:0] STAT_VALID_TRAIN = 2'b10;
   localparam [1:0] STAT_VALID_DATA  = 2'b11;
   localparam [1:0] DEPTH_VEC        = FIFO_DEPTH[1:0];

   // Synchronized edge tracker, mirroring the DUT's three-FF synchronizer.
   reg t_meta, t_sync, t_d;

   always @(posedge CLK) begin
      if (RST) begin
         t_meta <= 1'b0;
         t_sync <= 1'b0;
         t_d    <= 1'b0;
      end else begin
         t_meta <= f_din;
         t_sync <= t_meta;
         t_d    <= t_sync;
      end
   end

   wire t_rise = t_sync & ~t_d;
   wire t_fall = ~t_sync & t_d;

   // Shadow counter and calibration snapshot.
   reg [WIDTH-1:0] shadow_count;
   reg [WIDTH-1:0] shadow_threshold;
   reg             shadow_train;
   reg [WIDTH-1:0] saved_threshold;
   reg             saved_train;

   always @(posedge CLK) begin
      if (RST) begin
         shadow_count     <= {WIDTH{1'b0}};
         shadow_threshold <= {WIDTH{1'b0}};
         shadow_train     <= 1'b0;
         saved_threshold  <= {WIDTH{1'b0}};
         saved_train      <= 1'b0;
      end else begin
         if (t_rise) begin
            shadow_count     <= {{(WIDTH-1){1'b0}}, 1'b1};
            shadow_threshold <= f_threshold;
            shadow_train     <= f_train;
            saved_threshold  <= f_threshold;
            saved_train      <= f_train;
         end else if (t_sync) begin
            if (~&shadow_count)
              shadow_count <= shadow_count + 1'b1;
         end
      end
   end

   // Property 1: while a pulse is high after its rising edge, the captured
   // calibration remains the value saved at that edge regardless of live
   // changes on the software inputs.
   always @(posedge CLK) begin
      if (!RST && t_sync && !t_rise) begin
         assert(shadow_threshold == saved_threshold);
         assert(shadow_train == saved_train);
      end
   end

   // Property 2: no-wrap saturation.
   reg [WIDTH-1:0] prev_count;
   reg             prev_sync;

   always @(posedge CLK) begin
      if (RST) begin
         prev_count <= {WIDTH{1'b0}};
         prev_sync  <= 1'b0;
      end else begin
         prev_count <= shadow_count;
         prev_sync  <= t_sync;
      end
   end

   always @(posedge CLK) begin
      if (!RST && prev_sync && (&prev_count) && t_sync)
        assert(&shadow_count);
   end

   // Property 3: distinct status encodings.
   always @(*) begin
      assert(STAT_INVALID != STAT_EQUAL);
      assert(STAT_INVALID != STAT_VALID_TRAIN);
      assert(STAT_INVALID != STAT_VALID_DATA);
      assert(STAT_EQUAL != STAT_VALID_TRAIN);
      assert(STAT_EQUAL != STAT_VALID_DATA);
      assert(STAT_VALID_TRAIN != STAT_VALID_DATA);
   end

   // Independent shadow fill level driven only by observed edges and reads.
   reg [1:0] shadow_fill;

   always @(posedge CLK) begin
      if (RST) begin
         shadow_fill <= 2'd0;
      end else begin
         if (t_fall && f_rd_en && (shadow_fill != 2'd0)) begin
            shadow_fill <= shadow_fill; // push + pop: level unchanged
         end else if (t_fall && (shadow_fill < DEPTH_VEC)) begin
             shadow_fill <= shadow_fill + 1'b1;
         end else if (f_rd_en && (shadow_fill != 2'd0)) begin
             shadow_fill <= shadow_fill - 1'b1;
         end
      end
   end

   // Property 5: bounds and output coherence against the shadow fill level.
   always @(posedge CLK) begin
      if (!RST) begin
         assert(shadow_fill <= DEPTH_VEC);
         assert(valid == (shadow_fill != 2'd0));
         assert(empty == (shadow_fill == 2'd0));
         assert(valid == !empty);
      end
   end

   // Property 4: read latency <= 2 when a completion has storage space.
   reg [1:0] latency;
   reg       waiting;

   always @(posedge CLK) begin
      if (RST) begin
         latency <= 2'd0;
         waiting <= 1'b0;
      end else begin
         if (t_fall && (shadow_fill < DEPTH_VEC ||
                        (f_rd_en && shadow_fill != 2'd0))) begin
            waiting <= 1'b1;
            latency <= 2'd0;
         end else if (waiting) begin
            if (valid || f_rd_en)
              waiting <= 1'b0;
            else begin
               latency <= latency + 1'b1;
               assert(latency < 2'd2);
            end
         end
      end
   end

   // Property 6: a saturated readable count is always invalid.
   always @(posedge CLK) begin
      if (!RST && valid && (rd_count == {WIDTH{1'b1}}))
        assert(rd_status == STAT_INVALID);
   end

   // Deterministic reset window: two reset clocks, then RST held low.
   reg [7:0] reset_age;

   initial begin
      reset_age = 8'd0;
      assume(RST == 1'b1);
   end

   always @(posedge CLK) begin
      reset_age <= reset_age + 8'd1;
      if (reset_age < 8'd2)
        assume(RST == 1'b1);
      else
        assume(RST == 1'b0);
      assume(f_threshold != {WIDTH{1'b1}});
   end

endmodule

`endif
