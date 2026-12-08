# Async FIFO Reset Boundary

This directory contains a dual-clock FIFO whose acquisition side may reset at
any time while the display side is allowed to stop its clock.  The generated
Verilog is `async_fifo_boundary.v`.

## Interface

| Signal | Direction | Description |
| --- | --- | --- |
| `w_clk` | input | Acquisition/write clock. |
| `w_rst` | input | Acquisition reset, may assert asynchronously to `w_clk`. |
| `w_data`, `w_en`, `w_rdy` | write interface | A write occurs on `w_en && w_rdy`. |
| `r_clk` | input | Display/read clock, may be stopped. |
| `r_data`, `r_en`, `r_rdy` | read interface | A read occurs on `r_en && r_rdy`. |
| `r_boundary` | output | Read-side epoch boundary. |

`r_boundary` is asserted asynchronously when `w_rst` rises and remains high for
the configured number of read-clock edges after `w_rst` falls.  While it is
high, `r_rdy` is forced low, even if `r_clk` is stopped.  The display side
should treat `r_boundary` as "discard the previous display epoch" and use only
the `r_rdy && r_en` handshake for subsequent data.

## Reset Semantics

Both Gray pointers are reset to the same zero boundary.  The read pointer is
held at zero while `r_boundary` is active rather than loaded with the live
write pointer.  This gives the required behavior:

- old unread words outside the new write range are never exposed;
- the first word written after reset is preserved, not swallowed;
- new writes made while the read clock is still stopped are delivered after
  the read clock resumes;
- `r_rdy` cannot assert until the boundary has been released and the read data
  register has been aligned to the new epoch.

The write-domain copy of the read pointer is reset with the write side as well,
so full detection cannot use a stale pre-reset read pointer.

## Verification

`tb_async_fifo_boundary.v` covers the three required timing cases in one small
waveform, dumping `async_fifo_boundary.vcd`:

1. **Write side full**: eight accepted writes fill the 8-entry FIFO; `w_rdy`
   drops while the reader is holding `r_en` low.
2. **Unconsumed read data**: the first word is held stable across many read
   clocks, then two old words are consumed and six old words remain unread.
3. **Read clock pause/resume**: `r_clk` stops, `w_rst` is asserted, the new
   batch is written while `r_clk` is still stopped, then `r_clk` resumes with a
   different rate and phase.

Clock rates and phases exercised by the waveform:

- before reset: `w_clk = 100 MHz`, `r_clk = 62.5 MHz`;
- after resume: `w_clk = 100 MHz`, `r_clk = 125 MHz`, restarted with a 3 ns
  phase offset relative to `w_clk`.

The first new word becomes visible two resumed `r_clk` edges after the
synchronized boundary release.  Its visibility is checked before it is
consumed, so visibility timing and the actual `r_rdy && r_en` transaction are
accepted separately.  The test then releases read backpressure while the
writer immediately starts refilling, and checks every read against the
handshake-tracked expected sequence.

## Synthesis Results

Yosys generic synthesis (`synth -top`) reports no `$dlatch` or `$_DLATCH_`
cells for either depth:

| Configuration | Total cells | Storage flops | Control flops | Latches |
| --- | ---: | ---: | ---: | ---: |
| depth 8 | 352 | 128 | 51 | 0 |
| depth 16 | 653 | 256 | 59 | 0 |

Doubling depth doubles the storage exactly (128 to 256 flops for 16-bit data)
and adds only eight control flops for the wider pointers/synchronizers.  The
memory array itself is `depth x width`; it is not replicated as control logic.

## Regenerating

Run from this directory:

```sh
python async_fifo_boundary.py --depth 8 --name async_fifo_boundary --output async_fifo_boundary.v
python run_verification.py
```

`run_verification.py` regenerates both depth variants, runs Icarus Verilog,
checks the waveform test for `PASS`, runs Yosys synthesis, rejects unexpected
latches, and writes `verification_report.txt`.
