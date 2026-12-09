# Dynamic Window Sum

`dynamic_window_sum.v` is a synthesizable, cycle-accurate variable-window
sample summer for instruments whose report window changes between short and
long configurations.

## Interface

| Port | Direction | Meaning |
| --- | --- | --- |
| `clk`, `rst` | input | Clock and synchronous active-high hard reset. |
| `sample_data`, `sample_valid` | input | Candidate sample and valid beat. |
| `sample_ready` | output | Accepted-beat handshake; high only when the bounded result queue can accept a result. |
| `window_len` | input | Effective requested window for the current beat, `1..MAX_WINDOW`; `0` clamps to one and larger values clamp to `MAX_WINDOW`. |
| `config_tag` | input | Configuration tag sampled with an accepted beat and carried by its result. |
| `round_reset` | input | One-cycle epoch boundary: clears sample history, advances `round_current`, but preserves queued results from the previous round. |
| `status_clear` | input | Clears the sticky arithmetic-overflow status. |
| `result_sum` | output | Window sum truncated to `SUM_WIDTH`. |
| `result_window`, `result_count` | output | Window used and number of actual accepted samples included. |
| `result_tag`, `result_round`, `result_overflow` | output | Metadata aligned with the head output. |
| `result_valid`, `result_ready` | input/output | Ordered result-stream handshake. |
| `overflow_sticky` | output | Sticky overflow for any accepted result. |
| `sample_count`, `active_window`, `output_count`, `round_current` | output | Visible bounded history, current config, queue occupancy, and epoch. |

## Semantics

- A sample is consumed only on `sample_valid && sample_ready`. Invalid cycles
  do not advance the ring pointer or sample count.
- The sample ring stores at most `MAX_WINDOW` actual accepted samples. Each
  result sums the newest `min(window_len, stored_count)` accepted samples at
  that acceptance beat.
- A window change on the same cycle as a valid sample uses the new
  `window_len` and `config_tag` for that sample's result. The result metadata
  travels through the output queue with the payload.
- Shortening immediately excludes samples outside the selected window from the
  sum. The bounded ring still retains entries within `MAX_WINDOW`, so a later
  expansion can include retained history that belongs to the new window.
- Results are pushed in acceptance order into a bounded FIFO. Backpressure on
  `result_ready` keeps the head result and its overflow metadata stable. The
  receiver may pause for several cycles while the queue has room; when the
  queue is full and no pop occurs, `sample_ready` deasserts and no accepted
  sample is lost.
- `round_reset` distinguishes a new acquisition epoch without discarding
  already queued old-round results. `rst` clears both history and output queue
  and returns the round identifier to one.
- `result_overflow` is the per-result overflow flag for `SUM_WIDTH`;
  `overflow_sticky` remains set until `status_clear` or hard reset.

## Verification

The pytest module builds a cycle-accurate Python golden model, generates a
Icarus Verilog testbench, compiles the RTL, and compares every cycle's status
and every output handshake. The directed narrative covers same-cycle window
shortening, empty beats, retained history after expansion, receiver stalls,
old pending outputs, `round_reset`, and hard reset. Random seeds cover mixed
window lengths, invalid beats, tags, overflow, and backpressure.

```bash
python -m pytest examples/dynamic_window_sum -q
```
