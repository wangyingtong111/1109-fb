# SamplePath: pause-aware two-stage sample pipeline

`SamplePath` is a Migen data path with two pipeline stages, an external
pause, a flush that is allowed while paused, and an independent sticky alarm
accumulator.  It is built so that:

- A plain `pause` freezes both stages; deasserting it resumes the exact
  samples that were buffered before the pause.
- A `flush` is serviced even while `pause` is asserted.  It invalidates the
  valid bit of both stages, so the held data and tags can never be observed
  again; after resume the first output is a freshly accepted sample.
- The alarm counter is independent of the flush logic.  `alarm_event`
  accumulates (with saturation), `alarm` stays high until `alarm_ack`, and a
  flush never touches it.  A flush and an acknowledge on the same cycle both
  take effect.
- A new sample carrying the same tag as a flushed one is always treated as
  fresh: the design keeps no tag-based "already flushed" history, only the
  state the pipeline needs.

## Ports

| Direction | Name | Meaning |
| --- | --- | --- |
| in | `in_valid`, `in_data`, `in_tag` | input sample |
| in | `pause` | freezes both stages when high |
| in | `flush` | invalidates both stages (allowed during pause) |
| in | `alarm_event`, `alarm_ack` | alarm accumulator inputs |
| out | `out_valid`, `out_data`, `out_tag` | output stage |
| out | `alarm`, `alarm_count` | sticky, saturating alarm state |
| out | `stage1_valid`, `stage1_data`, `stage1_tag` | input-stage observation points |

All logic is synchronous on the default `sys` clock domain (`sys_clk`,
active-high `sys_rst`).  The pipeline uses one clock and no per-bit clocks or
latches; only the minimum pipeline state is retained.

## Files

- `samplepath.py` - the Migen module.
- `scenarios.py` - shared stimulus vectors, a cycle-accurate golden model,
  and the named checkpoints.
- `test_samplepath.py` - Migen simulator self-check against the golden model.
- `gen_verilog.py` - regenerates `samplepath.v` from the Migen source.
- `gen_verilog_tb.py` - emits the pure-RTL stimulus wrapper `samplepath_tb.v`.
- `vcd_trace.py` - small VCD parser for the replay checker.
- `run_verilog_replay.py` - runs the generated Verilog through the yosys
  built-in simulator and checks the waveform against the golden model.

## Running the checks

From the repository root:

```
python -m unittest samplepath.test_samplepath -v
python -m samplepath.gen_verilog
python -m samplepath.run_verilog_replay
```

The replay needs no C++ toolchain: it uses `yosys ... proc; sim -zinit
-clock sys_clk -vcd` and verifies the resulting waveform in Python.  The
headline `pause_flush_resume` scenario performs two pauses with one flush in
between and asserts that the stale buffered samples never reappear and that
the first post-resume output is the newly accepted sample.
