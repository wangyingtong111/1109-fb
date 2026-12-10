# TemperatureAlarm

A synthesizable MyHDL block implementing a hysteretic, latching temperature
alarm light with validated runtime configuration and a single-entry event
mailbox.

## Interface

| Port | Direction | Meaning |
| --- | --- | --- |
| `clk`, `reset_n` | in | Clock and active-low asynchronous reset |
| `sample` | in | Unsigned temperature measurement (`WIDTH` bits) |
| `valid` | in | A legal report is available this cycle |
| `ready` | out | Handshake accept; tracks `valid` |
| `high_thresh`, `low_thresh` | in | Proposed upper/lower thresholds |
| `config_apply` | in | Commit the proposed threshold pair |
| `config_error` | out | Pulsed for one cycle when a pair is invalid |
| `alarm` | out | Alarm light state |
| `event_pending` | out | An unacknowledged notification is held |
| `event_strobe` | out | One-cycle pulse on a genuine alarm edge |
| `ack` | in | Read/acknowledge the held notification |

## Behavior

- **Hysteresis.** The alarm turns on when `sample > high_thresh` and turns off
  only when `sample < low_thresh`. Values inside the band (or exactly on a
  boundary) retain the state from the previous valid input, so jitter never
  causes repeated toggling and every input has a defined result.
- **Validated configuration.** Thresholds commit together only on
  `config_apply`. A pair with `low_thresh > high_thresh` is rejected, leaves the
  running thresholds untouched, and raises `config_error` for one cycle. The
  next legal pair or sample runs with the flag clear.
- **Sampling pause.** A sample is consumed only when `valid` and `ready` are
  both high. Deasserting `valid` freezes all internal state until the first
  legal report after the pause.
- **Event mailbox.** A real state change emits one `event_strobe` pulse and sets
  `event_pending`. Until `ack`, additional edges are coalesced instead of being
  recorded as duplicate entries. A new edge in the same cycle as an `ack` keeps
  the notification. Reconfiguration without a real crossing never fabricates an
  event.
- **Timing.** All outputs settle one clock after the triggering report, so a
  confirmed crossing is observable within two cycles.
- **Legacy mode.** Programming equal thresholds reproduces the original
  fixed-threshold comparator and its one-cycle response.

The design is fully synchronous with one small, completely assigned
combinational block, so it synthesizes without inferred latches.

## Tests

Run from the repository root:

```
.venv/Scripts/python.exe -m pytest tests/ -q
```

- `tests/test_temperature_alarm.py` covers hysteresis, boundary retention,
  sampling pause, configuration rejection, event coalescing, timing and legacy
  fixed-threshold behavior.
- `tests/test_temperature_alarm_conversion.py` checks MyHDL structural analysis
  and Verilog conversion (no external HDL toolchain required).
