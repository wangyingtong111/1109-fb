# Weighted-Quorum Detector (PyMTL3)

`QuorumVoterRTL` decides, per sample, whether a weighted set of
measurement channels affirms a condition. It separates three outcomes
that naive majority counting conflates.

## Decision rule

Each channel only contributes when its `valid_in[i]` bit is high. Its
weight lands in exactly one bucket:

- `yes_w`  — valid channel voting yes
- `no_w`   — valid channel voting no
- `miss_w` — invalid channel, regardless of the stale `vote_in[i]` bit

The conclusion uses the configured `threshold`:

- `STATE_AGREE`   when `yes_w >= threshold`
- `STATE_REJECT`  when `yes_w + miss_w < threshold` (even every missing
  channel voting yes could not form a quorum)
- `STATE_UNKNOWN` otherwise — the missing ballots could still flip it

An observed no is therefore distinct from a channel that was never
sampled: a no is counted against the quorum, while a missing channel
only widens the unresolved interval.

## Interfaces

- Sample stream: `recv_val` / `recv_rdy` with per-channel
  `valid_in[]` and `vote_in[]` arrays.
- Configuration stream: `cfg_val` / `cfg_rdy`, per-channel
  `cfg_weight[]`, and `cfg_threshold`. Illegal updates pulse
  `cfg_err_val` with `CFG_ERR_WEIGHT_RANGE` (zero weight or weight wider
  than `weight_nbits`) or `CFG_ERR_THRESHOLD` (zero threshold or a
  threshold above the total configured weight); the previous
  configuration is retained.
- Report stream: `send_val` / `send_rdy` carrying a packed
  `{state, yes_w, no_w, miss_w}` message.

Reports are decided combinationally from the configuration active at the
moment of acceptance and then frozen in flip-flops. A configuration
update, a recovering channel, and a stalled consumer can therefore
happen simultaneously without changing an already accepted conclusion.

## Microarchitecture

- One shared accumulation chain of `nchannels` adders — no datapath per
  missing-pattern combination.
- A single output register plus a one-entry skid buffer absorb consumer
  stalls. Complete back-to-back samples still yield one report per
  cycle; all state is in explicit `always_ff` blocks (no latches).
- Accumulator width is derived from `nchannels * (2**weight_nbits - 1)`
  so the fixed legal weight range cannot overflow.

## Running

```
.venv/Scripts/python -m pytest quorum -o addopts=""
.venv/Scripts/python quorum/translate_quorum.py
```

The translation script writes SystemVerilog to `quorum/build`. This
environment has no verilator/yosys binaries, so co-simulation is not
available; the generated source is checked directly for the three-state
constants, valid-bit gating, and the absence of `always_latch`.
