# Column scanner

`column_scanner.v` implements a reusable bidirectional column scanner. It uses one
binary position register, one retained direction bit, and one one-hot output
decoder. Forward and reverse share the same scan chain rather than instantiating
two direction-specific chains.

## Interface

- `clk`, `rst_n`: clock and active-low synchronous reset.
- `enable`: scan enable. Low pauses movement for one or more beats.
- `fwd_cmd`, `rev_cmd`: direction/scan commands.
- `col_active`: one-hot column strobe, exactly one bit active for valid states.
- `col_index`: binary form of the selected column.
- `direction`: retained direction, `1` for forward and `0` for reverse.

`COL_COUNT` must be at least two. `INDEX_WIDTH` must be wide enough to encode
all legal column positions.

## Defined behavior

- Reset selects column 0 and the forward direction.
- When enabled, every clock advances one column with wrap-around; no column hold
  time is extended.
- When paused, the column does not move, but direction commands still update the
  retained direction for the first resumed legal beat.
- `enable=0` has priority over both direction commands.
- If `fwd_cmd` and `rev_cmd` are both asserted, forward is the defined winner.
- If both direction commands are deasserted together while paused, the retained
  direction remains unchanged.
- If an abnormal value outside `[0, COL_COUNT-1]` is injected, the decoder asserts
  no column during that beat and the next clock restores column 0. The recovery
  upper bound is therefore one enabled or stopped clock after the illegal state
  is present; reset also restores column 0 in one clock.

## Verification

Run from the repository root:

```sh
mkdir -Force scanner/build | Out-Null
iverilog -g2005 -Wall -o scanner/build/tb_column_scanner scanner/column_scanner.v scanner/tb_column_scanner.v
vvp scanner/build/tb_column_scanner
```

The self-checking testbench covers forward wrap, a one-beat pause followed by
reverse, reset release followed immediately by a scan, pause-direction changes,
simultaneous opposite commands, simultaneous command release, and forced illegal
state recovery. It also writes `scanner/build/column_scanner.vcd`.

Synthesis checks for latches and keeps the design independent of initial values:

```sh
yosys -s scanner/synth_column_scanner.ys
yosys -s scanner/synth_column_scanner_3col.ys
```
