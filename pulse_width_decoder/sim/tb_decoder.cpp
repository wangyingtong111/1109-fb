// Directed + randomized testbench for pulse_width_decoder.
//
// An independent software reference model tracks the input level and, on the
// model's own rising edge, freezes the calibration that must govern the whole
// pulse.  The DUT and the reference are driven with identical cycle-accurate
// stimulus; every completed sample is compared.

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <vector>

#include "Vpulse_width_decoder.h"
#include "verilated.h"

static const int WIDTH = 8;
static const int DEPTH = 2;

enum Status {
   STAT_INVALID = 0,
   STAT_EQUAL = 1,
   STAT_VALID_TRAIN = 2,
   STAT_VALID_DATA = 3
};

struct Sample {
   uint32_t count;
   uint32_t status;
   uint32_t bit;
};

class RefModel {
public:
   RefModel() { reset(); }

   void reset() {
      sync_ = 0;
      prev_ = 0;
      count_ = 0;
      cap_threshold_ = 0;
      cap_train_ = 0;
      fifo_.clear();
      overflow_ = false;
   }

   // One synchronized clock step.  Returns true when a pulse completes.
   bool step(uint32_t din, uint32_t threshold, uint32_t train, bool rd_en) {
      sync_ = din & 1u;
      bool rise = (sync_ == 1u && prev_ == 0u);
      bool fall = (sync_ == 0u && prev_ == 1u);

      if (rise) {
         count_ = 1;
         cap_threshold_ = threshold & 0xffu;
         cap_train_ = train & 1u;
      } else if (sync_ == 1u) {
         if (count_ != 0xffu)
            count_++;
      }

      bool pushed = false;
      if (fall) {
         Sample s = classify();
         bool lost = false;
         if (rd_en && !fifo_.empty()) {
            fifo_.pop_front();
            fifo_.push_back(s);
         } else if (fifo_.size() < static_cast<size_t>(DEPTH)) {
            fifo_.push_back(s);
         } else {
            lost = true;
         }
         if (lost)
            overflow_ = true;
         else if (rd_en)
            overflow_ = false;
         pushed = true;
      } else if (rd_en) {
         if (!fifo_.empty())
            fifo_.pop_front();
         overflow_ = false;
      }

      prev_ = sync_;
      return pushed;
   }

   bool valid() const { return !fifo_.empty(); }
   Sample head() const { return fifo_.front(); }
   bool overflow() const { return overflow_; }

private:
   Sample classify() const {
      Sample s{count_, STAT_INVALID, 0};
      if (count_ == 0xffu)
         return s;
      if (count_ == cap_threshold_) {
         s.status = STAT_EQUAL;
         s.bit = 0;
         return s;
      }
      bool above = count_ > cap_threshold_;
      if (cap_train_) {
         s.status = STAT_VALID_TRAIN;
         s.bit = above ? 0u : 1u;
      } else {
         s.status = STAT_VALID_DATA;
         s.bit = above ? 1u : 0u;
      }
      return s;
   }

   uint32_t sync_, prev_;
   uint32_t count_;
   uint32_t cap_threshold_;
   uint32_t cap_train_;
   std::deque<Sample> fifo_;
   bool overflow_;
};

static vluint64_t main_time = 0;
static double sc_time_stamp() { return main_time; }

static unsigned failures = 0;

static void check_head(Vpulse_width_decoder *dut, const RefModel &ref,
                       const char *tag, vluint64_t t) {
   if (dut->valid != (ref.valid() ? 1 : 0)) {
      std::printf("[%s @%llu] valid mismatch dut=%u ref=%u\n", tag,
                  (unsigned long long)t, dut->valid, ref.valid() ? 1u : 0u);
      failures++;
      return;
   }
   if (dut->overflow != (ref.overflow() ? 1 : 0)) {
      std::printf("[%s @%llu] overflow mismatch dut=%u ref=%u\n", tag,
                  (unsigned long long)t, dut->overflow,
                  ref.overflow() ? 1u : 0u);
      failures++;
   }
   if (!ref.valid())
      return;
   Sample s = ref.head();
   if (dut->rd_count != s.count || dut->rd_status != s.status ||
       dut->rd_bit != s.bit) {
      std::printf(
         "[%s @%llu] head mismatch dut=(%u,%u,%u) ref=(%u,%u,%u)\n", tag,
         (unsigned long long)t, dut->rd_count, dut->rd_status, dut->rd_bit,
         s.count, s.status, s.bit);
      failures++;
   }
}

int main(int argc, char **argv) {
   Verilated::commandArgs(argc, argv);

   Vpulse_width_decoder *dut = new Vpulse_width_decoder;
   RefModel ref;

   uint64_t seed = 12345;
   if (argc > 1)
      seed = strtoull(argv[1], nullptr, 0);
   auto rnd = [&]() {
      seed = seed * 6364136223846793005ull + 1442695040888963407ull;
      return static_cast<uint32_t>(seed >> 33);
   };

   dut->CLK = 0;
   dut->RST = 1;
   dut->din = 0;
   dut->threshold = 10;
   dut->train_n_data = 1;
   dut->rd_en = 0;

   auto tick = [&](uint32_t din, uint32_t threshold, uint32_t train,
                   bool rd_en) {
      dut->din = din;
      dut->threshold = threshold;
      dut->train_n_data = train;
      dut->rd_en = rd_en ? 1 : 0;
      dut->CLK = 0;
      dut->eval();
      main_time += 5;
      dut->CLK = 1;
      dut->eval();
      main_time += 5;
      // Reference samples on the same rising edge.
      ref.step(din, threshold, train, rd_en);
      check_head(dut, ref, "tick", main_time);
   };

   // Hold reset for a few cycles with the synchronized input low.
   for (int i = 0; i < 5; i++)
      tick(0, 10, 1, false);
   dut->RST = 0;
   for (int i = 0; i < 4; i++)
      tick(0, 10, 1, false);

   // ---------------------------------------------------------------
   // Directed scenario 1: same width decoded differently by the two
   // calibrations, with the boundary changing exactly at pulse end.
   // ---------------------------------------------------------------
   // Training calibration, threshold 8: a width-12 pulse is long -> bit 0.
   tick(1, 8, 1, false); // rising edge, snapshot (8, train)
   for (int i = 0; i < 11; i++)
      tick(1, 8, 1, false);
   // On the final high cycle software changes the threshold; the falling edge
   // arrives next cycle with a completely different calibration.
   tick(1, 4, 0, false);
   tick(0, 4, 0, false); // falling edge: must still use (8, train)
   check_head(dut, ref, "snapshot-1", main_time);

   // Data calibration, threshold 16: the same width 12 is short -> bit 0.
   tick(1, 16, 0, false);
   for (int i = 0; i < 11; i++)
      tick(1, 16, 0, false);
   tick(0, 16, 0, false);
   check_head(dut, ref, "snapshot-2", main_time);

   // Drain both, checking order.
   tick(0, 16, 0, true);
   tick(0, 16, 0, true);
   tick(0, 16, 0, false);

   // ---------------------------------------------------------------
   // Directed scenario 2: exact boundary equality gets its own state.
   // ---------------------------------------------------------------
   tick(1, 7, 0, false);
   for (int i = 0; i < 6; i++)
      tick(1, 7, 0, false);
   tick(0, 7, 0, false); // width 7 == threshold 7
   check_head(dut, ref, "equal", main_time);
   if (dut->valid && dut->rd_status != STAT_EQUAL) {
      std::printf("equal scenario failed: status=%u\n", dut->rd_status);
      failures++;
   }
   tick(0, 7, 0, true);

   // ---------------------------------------------------------------
   // Directed scenario 3: no-wrap saturation.  WIDTH=8 -> 255 max.
   // ---------------------------------------------------------------
   tick(1, 200, 0, false);
   for (int i = 0; i < 260; i++)
      tick(1, 200, 0, false);
   tick(0, 200, 0, false);
   check_head(dut, ref, "saturate", main_time);
   if (dut->valid && dut->rd_status != STAT_INVALID) {
      std::printf("saturation failed: status=%u count=%u\n", dut->rd_status,
                  dut->rd_count);
      failures++;
   }
   tick(0, 200, 0, true);

   // ---------------------------------------------------------------
   // Directed scenario 4: back-to-back pulses with no idle gap, including
   // simultaneous read/write of the two-entry FIFO and overflow behavior.
   // ---------------------------------------------------------------
   auto pulse = [&](uint32_t width, uint32_t threshold, uint32_t train,
                    const std::vector<bool> &reads) {
      tick(1, threshold, train, reads.size() > 0 ? reads[0] : false);
      for (uint32_t i = 1; i < width; i++)
         tick(1, threshold, train, reads.size() > i ? reads[i] : false);
      tick(0, threshold, train,
           reads.size() > width ? reads[width] : false);
   };

   pulse(3, 5, 1, {});
   pulse(4, 5, 1, {});
   pulse(6, 5, 1, {}); // FIFO full -> overflow, sample dropped
   check_head(dut, ref, "overflow", main_time);
   // Drain everything the model still holds, one read per cycle.
   for (int i = 0; i < 6; i++)
      tick(0, 5, 1, true);
   tick(0, 5, 1, false);
   check_head(dut, ref, "post-drain", main_time);

   // ---------------------------------------------------------------
   // Randomized scenario: random levels, random live calibration changes and
   // random reads.  The reference model independently applies the snapshot
   // rule, so any end-of-pulse reinterpretation bug is caught here.
   // ---------------------------------------------------------------
   uint32_t level = 0;
   uint32_t threshold = 10 + (rnd() % 20);
   uint32_t train = rnd() & 1u;
   for (int i = 0; i < 20000; i++) {
      bool rd = (rnd() % 4u) == 0u;
      // Occasionally change calibration mid-flight, even on the last high
      // cycle before a falling edge.
      if ((rnd() % 7u) == 0u)
         threshold = 4 + (rnd() % 24);
      if ((rnd() % 11u) == 0u)
         train = rnd() & 1u;
      if (level == 0u) {
         level = (rnd() % 5u == 0u) ? 1u : 0u;
      } else if ((rnd() % 9u) == 0u) {
         level = 0u;
      }
      tick(level, threshold, train, rd);
   }
   // Flush.
   for (int i = 0; i < 20; i++)
      tick(0, threshold, train, true);
   check_head(dut, ref, "final", main_time);

   delete dut;

   if (failures == 0) {
      std::printf("PASS: all directed and randomized checks succeeded\n");
      return 0;
   }
   std::printf("FAIL: %u mismatch(es)\n", failures);
   return 1;
}
