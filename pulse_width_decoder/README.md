# Pulse-width decoder with snapshot calibration

`pulse_width_decoder.v` decodes one bit per high-level pulse on `din`.
Software provides the active calibration boundary on `threshold` and selects
the comparison polarity with `train_n_data`.

## Snapshot rule (the prototype bug being fixed)

The prototype read the software boundary at the falling edge, so a calibration
change in the same cycle as the pulse tail reinterpreted the whole pulse under
the next rule.  This design instead captures `threshold` and `train_n_data`
on the synchronized rising edge into `cap_threshold` / `cap_train`.  The
classification logic uses only those frozen registers, so:

- a pulse is always decoded with the calibration valid when it **started**;
- an end-of-pulse software change cannot reinterpret the completed sample;
- a new calibration takes effect only on the next rising edge;
- an incomplete training pulse cannot classify the next legal pulse under a
  calibration that has not taken effect yet.

The same physical width can therefore decode to different bits under two
valid calibrations.

## Read status

`rd_status` uses four deterministic, distinct encodings:

| Value | Name             | Meaning                                    |
|-------|------------------|--------------------------------------------|
| `2'b00` | `STAT_INVALID`   | duration not decodable as a legal bit      |
| `2'b01` | `STAT_EQUAL`     | pulse width equals the active threshold    |
| `2'b10` | `STAT_VALID_TRAIN` | legal sample decoded with training rules |
| `2'b11` | `STAT_VALID_DATA`  | legal sample decoded with data rules     |

Training polarity (`train_n_data = 1`): short pulse is bit `1`, long pulse is
bit `0`.  Data polarity (`train_n_data = 0`): long pulse is bit `1`, short
pulse is bit `0`.  Exact threshold equality never resolves to either bit.

## Timing and storage

- The original input clock sampling beat is unchanged; `din` passes through a
  three-FF synchronizer before edge detection.
- The high-level counter increments while the synchronized input is high and
  saturates at all-ones.  An arbitrarily long level cannot wrap into a small
  legal-looking count.
- Completed samples enter a two-entry FIFO (`FIFO_DEPTH = 2`).  Every
  completion, valid or invalid, is readable within two clock edges of its
  falling edge.
- Back-to-back pulses need no fixed idle gap while a slot is free.  If both
  slots are occupied and no read occurs on the completion edge, that sample is
  dropped and the sticky `overflow` flag is raised.
- Simultaneous push + pop shifts the head out and appends the new sample
  without changing the fill level or raising overflow.
- All storage is clocked; yosys `check -assert` reports zero problems and no
  latches.

## Ports

| Port | Direction | Meaning |
|------|-----------|---------|
| `CLK`, `RST` | in | clock, active-high synchronous reset |
| `din` | in | sensor pulse line |
| `threshold[WIDTH-1:0]` | in | software calibration boundary |
| `train_n_data` | in | 1 = training polarity, 0 = data polarity |
| `rd_en` | in | pop the FIFO head |
| `rd_count` | out | width stored at the FIFO head |
| `rd_status[1:0]` | out | head sample status |
| `rd_bit` | out | decoded head bit |
| `valid`, `empty` | out | FIFO head occupancy |
| `overflow` | out | sticky dropped-completion flag |

## Verification

All commands assume the oss-cad-suite `bin` directory is on `PATH`.

Latch-free synthesis check:

```sh
yosys -s pulse_width_decoder/sim/synth_check.ys
```

Lint:

```sh
verilator_bin --lint-only --Wall -Wno-DECLFILENAME -Wno-TIMESCALEMOD \
  --top-module pulse_width_decoder pulse_width_decoder/pulse_width_decoder.v
```

Formal bounded model check (z3 via SymbiYosys, 25 steps, WIDTH=4, depth 2):

```sh
cd pulse_width_decoder/formal
sby -f pwd_bmc.sby
```

The formal wrapper `pwd_formal.v` proves snapshot stability, no-wrap
saturation, distinct status encodings, fill-level coherence, the two-cycle
read latency and the simultaneous push+pop contract.  Additional yosys
scripts cover `FIFO_DEPTH = 1` (`gen_smt2_d1.ys`) and the default depth with
`WIDTH = 4` (`gen_smt2_w4.ys`).

Python golden-model self tests (no HDL simulator required):

```sh
python pulse_width_decoder/sim/test_reference_model.py
```

A standard self-checking Verilog testbench is provided in
`sim/tb_pulse_width_decoder.v`, and a Verilator C++ harness with an
independent reference model in `sim/tb_decoder.cpp`.  The C++ harness needs a
working Verilator C++ toolchain (`make` plus `clang++`/`g++`); in the current
sandbox the bundled compiler is execute-blocked, so the runnable behavioral
cross-check is the Python golden model above.  The Verilog testbench is
Verilator-lint clean and runs under any standards-compliant simulator.
