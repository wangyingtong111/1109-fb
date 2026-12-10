# scanseg_rx — scanline segment receiver

Receives a compressed scanline stream, one command per clock, and
reports where each segment lands after clamping it to the valid
positions of the current line.

## Command interface (input)

| signal        | meaning                                             |
|---------------|-----------------------------------------------------|
| `cmd_valid`   | a command is present this clock                     |
| `cmd_len`     | run length in pixels (may be 0)                     |
| `cmd_newline` | newline marker (may ride on a zero-length command)  |
| `cmd_ready`   | always 1: one command is consumed every clock       |

## Report interface (output, same clock)

| signal      | meaning                                              |
|-------------|------------------------------------------------------|
| `out_valid` | a command was consumed this clock                    |
| `out_status`| `ST_NONE`/`ST_OK`/`ST_TRUNC`/`ST_EMPTY` (0/1/2/3)    |
| `out_line`  | line on which the segment starts                     |
| `out_col`   | column at which the segment starts                   |
| `out_len`   | pixels actually consumed (clamped to the line)       |
| `out_trunc` | requested run did not fit; tail was dropped          |
| `out_eol`   | this command ended the line (filled it or newline)   |

## Semantics

- Position advances by the **consumed** length only.  A truncated
  segment leaves the next position exactly past the confirmed pixels,
  so the successor starts at column 0 of the next line; the dropped
  tail is never charged to a successor.
- A line ends when it is exactly filled or when a newline marker is
  consumed; the next line may start on the very next clock (sustained
  one-command-per-clock throughput, no per-line pixel storage).
- A zero-length newline consumes no pixel but still advances the line;
  if the line had no pixels, the status is `ST_EMPTY` (empty line).
- `ST_TRUNC` marks a segment that ran out of available positions;
  `ST_NONE` marks a clock with no command.

Hardware: two counters (`col`, `line`) plus combinational clamping —
no latches, no line buffer.  See `scanseg_rx.v` for the generated
Verilog and `test_scanseg_rx.py` for the acceptance samples (exact
fill, line-boundary crossing, empty-line neighbour, idle/no-op,
conversion).
