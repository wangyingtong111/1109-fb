# Frame Synchronizer

`frame_sync.py` is a synthesizable MyHDL frame synchronizer for a one-clock
start-of-frame pulse. It is aimed at links where a pulse can occasionally be
missing or where a spurious pulse can appear next to a valid one.

The frame position is reported continuously so downstream logic can still use
the old phase while observations are temporarily missing. The state output
tells downstream whether that position is backed by current evidence.

## Interface

| Port | Direction | Description |
| --- | --- | --- |
| `clk` | in | Clock |
| `reset_n` | in | Synchronous active-low reset |
| `start_pulse` | in | One-clock start-of-frame indication |
| `frame_pos` | out | Position in frame, `0 .. frame_len-1` |
| `sync_state` | out | `SEARCH`, `VERIFY`, `LOCKED` or `HOLDOVER` |
| `lock_event` | out | One-clock pulse on entry to `LOCKED` |
| `loss_event` | out | One-clock pulse when holdover expires |

`sync_state` encoding:

| Value | Name | Meaning for downstream |
| --- | --- | --- |
| 0 | `SEARCH` | Lost; no phase evidence |
| 1 | `VERIFY` | Candidate being qualified; do not treat as aligned |
| 2 | `LOCKED` | Aligned; frame position is usable |
| 3 | `HOLDOVER` | Temporarily missing observations; old phase retained |

Pulses are expected at the clock edge where `frame_pos == frame_len-1`.
A pulse may arrive up to `phase_window` clocks late. Only one pulse is consumed
per frame, so an extra pulse beside a valid one cannot advance qualification.

## Parameters

| Parameter | Default | Constraint | Description |
| --- | --- | --- | --- |
| `frame_len` | 8 | `>= 2` | Clocks per frame |
| `phase_window` | 1 | `0 .. frame_len-2` | Late arrival tolerance |
| `acquire_frames` | 2 | `>= 2` | Consecutive valid frames to lock |
| `holdover_frames` | 2 | `>= 1` | Missing frames retained before loss |

`acquire_frames` must be at least two: a single pulse or a single glitch cannot
complete acquisition. A missing frame moves `LOCKED` to `HOLDOVER`; after
`holdover_frames` missing frames the next miss returns the module to `SEARCH`
and asserts `loss_event`. The next pulse then starts a fresh candidate, so the
receiver can reattach to a different phase.

All phase, qualification and holdover counters are cleared by reset. A reset
therefore cannot preserve phase evidence from before the reset.

## Verification

The Python tests use directed scenarios and also compare every simulated cycle
against the converted Verilog:

- two extra pulses next to valid boundaries;
- one deliberately missing frame followed by relock;
- several consecutive wrong-phase pulses followed by loss and reacquisition;
- reset immediately after a valid frame, with no stale phase reuse;
- `frame_len=2` and the minimum two-frame acquire threshold;
- exact MyHDL/Verilog trace equality for all of the above;
- Yosys synthesis with no latch cells, and flip-flop growth checked from
  `frame_len=8` to `frame_len=64`.

Run from this directory:

```sh
python convert_frame_sync.py
python -m pytest -q test_frame_sync.py
```

The Verilog and synthesis tests require `iverilog`, `vvp` and `yosys` on
`PATH`. They are skipped when those tools are unavailable.

Only the frame position counter grows with `frame_len` (about
`ceil(log2(frame_len))` bits). Qualification and holdover counters grow with
their thresholds, and there is no frame-sized memory or register bank.
