// Pulse-width decoder with a software-updatable calibration boundary.
//
// Each received bit is encoded by the duration (in CLK cycles) of one
// high-level pulse on `din`.  Software supplies the active calibration via
// `threshold` and the comparison polarity `train_n_data`.  Two valid
// calibrations may therefore map the same physical pulse width to different
// bits.
//
// Timing rule: every high pulse is classified with the calibration that was
// valid when the pulse STARTED (the synchronized rising edge of `din`).  A
// change of `threshold` / `train_n_data` while a pulse is in progress,
// including a change in the same clock edge that finishes the pulse, never
// reinterprets the running sample.  A new calibration only takes effect on
// the next rising edge.

module pulse_width_decoder
  #(
    parameter integer WIDTH = 8,          // counter / threshold width
    parameter integer FIFO_DEPTH = 2      // completed-sample holding FIFO
    )
   (
    input  wire             CLK,
    input  wire             RST,          // active-high synchronous reset

    input  wire             din,          // sensor line, sampled on CLK
    input  wire [WIDTH-1:0] threshold,    // software calibration boundary
    input  wire             train_n_data, // 1 = training polarity, 0 = data
    input  wire             rd_en,        // pop one completed sample

    output wire [WIDTH-1:0] rd_count,     // width of the FIFO head sample
    output wire [1:0]       rd_status,    // status of the FIFO head sample
    output wire             rd_bit,       // decoded bit of the head sample
    output wire             valid,        // a completed sample is readable
    output wire             empty,
    output wire             overflow      // a completed sample was dropped
    );

   // Distinct, deterministic read states.
   localparam [1:0] STAT_INVALID     = 2'b00; // duration out of legal range
   localparam [1:0] STAT_EQUAL       = 2'b01; // duration == active threshold
   localparam [1:0] STAT_VALID_TRAIN = 2'b10; // legal sample, training rule
   localparam [1:0] STAT_VALID_DATA  = 2'b11; // legal sample, data rule

   localparam integer AW = (FIFO_DEPTH <= 1) ? 1 : $clog2(FIFO_DEPTH);
   // verilator lint_off WIDTHTRUNC
   localparam [AW:0] DEPTH = FIFO_DEPTH;
   // verilator lint_on WIDTHTRUNC

   // ------------------------------------------------------------------
   // Input synchronizer.  All storage is clocked flip-flops (no latches).
   // ------------------------------------------------------------------
   reg din_meta;
   reg din_sync;
   reg din_d;

   always @(posedge CLK) begin
      if (RST) begin
         din_meta <= 1'b0;
         din_sync <= 1'b0;
         din_d    <= 1'b0;
      end else begin
         din_meta <= din;
         din_sync <= din_meta;
         din_d    <= din_sync;
      end
   end

   wire rise = din_sync & ~din_d;
   wire fall = ~din_sync & din_d;

   // ------------------------------------------------------------------
   // High-level counter and calibration snapshot.
   //
   // The counter increments on every clock the synchronized input is high
   // and holds while low.  It saturates at all-ones so an arbitrarily long
   // level can never wrap into a small legal-looking count.  The calibration
   // is captured on the rising edge and frozen for the whole pulse.
   // ------------------------------------------------------------------
   reg [WIDTH-1:0] count;
   reg [WIDTH-1:0] cap_threshold;
   reg             cap_train;

   always @(posedge CLK) begin
      if (RST) begin
         count         <= {WIDTH{1'b0}};
         cap_threshold <= {WIDTH{1'b0}};
         cap_train     <= 1'b0;
      end else if (rise) begin
         count         <= {{(WIDTH-1){1'b0}}, 1'b1};
         cap_threshold <= threshold;
         cap_train     <= train_n_data;
      end else if (din_sync) begin
         if (~&count)
           count <= count + 1'b1;
         // saturated: hold all ones, never wrap
      end
      // While low without a rising edge, count keeps its last value.
   end

   // ------------------------------------------------------------------
   // Classification of the completed pulse, using only the rising-edge
   // snapshot; live software inputs never reach this comparison.
   // ------------------------------------------------------------------
   wire eq        = (count == cap_threshold);
   wire above     = (count >  cap_threshold);
   wire saturated = &count;

   reg [1:0] cls_status;
   reg       cls_bit;

   always @(*) begin
      cls_bit    = 1'b0;
      cls_status = STAT_INVALID;
      if (!saturated) begin
         if (eq) begin
            // Exact boundary: its own deterministic state.
            cls_status = STAT_EQUAL;
            cls_bit    = 1'b0;
         end else begin
            cls_status = cap_train ? STAT_VALID_TRAIN : STAT_VALID_DATA;
            // Training: a short pulse is 1, a long pulse is 0.
            // Data:     a long pulse is 1, a short pulse is 0.
            cls_bit    = cap_train ? ~above : above;
         end
      end
   end

   // A sample completes exactly on the synchronized falling edge.
   wire sample_push = fall;

   // ------------------------------------------------------------------
   // Two-entry output FIFO.
   //
   //   cycle 0: synchronized falling edge (sample_push)
   //   cycle 1: the sample is stored in slot 0 (or slot 1 if occupied)
   //   cycle 2: at the latest it has reached the readable head
   //
   // Every completed pulse, valid or invalid, is readable within two clocks
   // of its end.  Back-to-back pulses need no fixed idle gap while a slot is
   // free.  A pulse completing with both slots occupied and no simultaneous
   // read is dropped and raises the sticky overflow flag.  Read order of
   // stored samples is preserved.
   // ------------------------------------------------------------------
   reg [WIDTH-1:0] fifo_count  [0:FIFO_DEPTH-1];
   reg [1:0]       fifo_status [0:FIFO_DEPTH-1];
   reg             fifo_bit    [0:FIFO_DEPTH-1];
   reg [AW:0]      fill;

   integer         idx;

   always @(posedge CLK) begin
      if (RST) begin
         for (idx = 0; idx < FIFO_DEPTH; idx = idx + 1) begin
            fifo_count[idx]  <= {WIDTH{1'b0}};
            fifo_status[idx] <= STAT_INVALID;
            fifo_bit[idx]    <= 1'b0;
         end
         fill <= {(AW+1){1'b0}};
      end else if (sample_push && rd_en && (fill != {(AW+1){1'b0}})) begin
         // Simultaneous push and pop: shift out the head, write the new
         // sample into the freed tail slot; fill stays constant.
         for (idx = 0; idx < FIFO_DEPTH-1; idx = idx + 1) begin
            fifo_count[idx]  <= fifo_count[idx+1];
            fifo_status[idx] <= fifo_status[idx+1];
            fifo_bit[idx]    <= fifo_bit[idx+1];
         end
         fifo_count[FIFO_DEPTH-1]  <= count;
         fifo_status[FIFO_DEPTH-1] <= cls_status;
         fifo_bit[FIFO_DEPTH-1]    <= cls_bit;
      end else if (sample_push && (fill < DEPTH)) begin
         fifo_count[fill[AW-1:0]]  <= count;
         fifo_status[fill[AW-1:0]] <= cls_status;
         fifo_bit[fill[AW-1:0]]    <= cls_bit;
         fill                     <= fill + 1'b1;
      end else if (rd_en && (fill != {(AW+1){1'b0}})) begin
         for (idx = 0; idx < FIFO_DEPTH-1; idx = idx + 1) begin
            fifo_count[idx]  <= fifo_count[idx+1];
            fifo_status[idx] <= fifo_status[idx+1];
            fifo_bit[idx]    <= fifo_bit[idx+1];
         end
         fill <= fill - 1'b1;
      end
   end

   // Sticky overflow: set on a dropped completion, cleared by a read in a
   // cycle without new loss.
   reg overflow_reg;
   wire push_lost = sample_push && (fill >= DEPTH) &&
                    !(rd_en && (fill != {(AW+1){1'b0}}));

   always @(posedge CLK) begin
      if (RST)
        overflow_reg <= 1'b0;
      else if (push_lost)
        overflow_reg <= 1'b1;
      else if (rd_en)
        overflow_reg <= 1'b0;
   end

   assign rd_count  = fifo_count[0];
   assign rd_status = (fill != {(AW+1){1'b0}}) ? fifo_status[0] :
                      STAT_INVALID;
   assign rd_bit    = fifo_bit[0];
   assign valid     = (fill != {(AW+1){1'b0}});
   assign empty     = (fill == {(AW+1){1'b0}});
   assign overflow  = overflow_reg;

endmodule
