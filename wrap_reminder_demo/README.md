# Wrap-Safe PyRTL Reminder Demo

This directory contains the reproducible waveform and synthesis checks for the
wrap-around reminder controller implemented in
[`../pyrtl/rtllib/wrap_reminder.py`](../pyrtl/rtllib/wrap_reminder.py).

## Problem Mapping

- The board timestamp is an unsigned 8-bit counter that wraps `255 → 0`.
- “The third tick after timestamp 250” is absolute target `(250 + 3) mod 256 = 253`.
- A direct `timestamp == 250` style check answers the wrong tick, and a
  non-latched `timestamp >= target` comparison loses the event after rollover.
- The controller computes the local modular distance
  `(target - timestamp) mod 2**width`, accepts only `distance < 2**(width-1)`,
  and uses a three-state FSM to hold the notification until acknowledgement.
- Exact half-turn (`distance == 2**(width-1)`) and larger distances return
  distinct rejection statuses because forward and backward distance are
  indistinguishable without a wider counter or history.

## Hardware Interface

`build_wrap_reminder(width=8, event_id_width=4)` creates the PyRTL block and
returns a `WrapReminderPorts` object.

Inputs:

- `wrap_reminder_timestamp`: current local-width timestamp.
- `wrap_reminder_schedule`: one-cycle scheduling request.
- `wrap_reminder_schedule_target`: absolute local-width target timestamp.
- `wrap_reminder_ack`: one-cycle acknowledgement pulse for `NOTIFIED`.

Key outputs:

- `wrap_reminder_due`: one-cycle pulse in the exact target-match cycle.
- `wrap_reminder_notify`: held high from the due cycle until the ack clears the
  old item.
- `wrap_reminder_state_out`: `0=EMPTY`, `1=ARMED`, `2=NOTIFIED`.
- `wrap_reminder_schedule_status`: `0=NO_REQUEST`, `1=ACCEPTED_FUTURE`,
  `2=ACCEPTED_IMMEDIATE`, `3=REJECT_AT_HALF_TURN`,
  `4=REJECT_BEYOND_HALF_TURN`.
- `wrap_reminder_new_event_id` and `wrap_reminder_ack_event_id`: small tags
  that distinguish the newly produced item from the old item being acknowledged
  on a shared beat.

The due path is combinational (`timestamp == target` while `ARMED`), so an
ordinary forward reminder does not wait an extra cycle. The FSM register moves
to `NOTIFIED` at the next clock edge. If ack and a new immediate due occur on
the same beat, the due/new-item transition has priority; the ack output and
`ack_event_id` still identify the previous item.

## Reproduce

From the repository root:

```powershell
.venv\Scripts\python.exe -m pytest tests\test_wrap_reminder.py -q
.venv\Scripts\python.exe wrap_reminder_demo\generate_waveforms.py
.venv\Scripts\python.exe wrap_reminder_demo\check_synthesis.py
```

The waveform generator runs the same behavior for widths 4 and 8. Width 4 uses
`250 mod 16 = 10` and `253 mod 16 = 13`, giving a compact rollover and
half-turn view with identical beat offsets.

## Generated Evidence

- `artifacts/waveforms/waveform_report.md`: checked narrative report and key
  beat tables.
- `artifacts/waveforms/key_beats.csv`: critical beats across both widths.
- `artifacts/waveforms/<scenario>_cycles.csv`: complete beat-by-beat tables.
- `artifacts/waveforms/<scenario>.vcd`: VCD waveforms for GTKWave.
- `artifacts/waveforms/<scenario>_ascii.txt`: PyRTL ASCII waveforms.
- `artifacts/verilog/wrap_reminder_w4.v` and `wrap_reminder_w8.v`: exported
  Verilog.
- `artifacts/synthesis/synthesis_check.md` and `synthesis_summary.json`:
  Yosys resource/check results.

The demonstrated scenarios are:

- `board_wrap_w{4,8}`: schedule at the 250 residue, due at the third tick,
  cross rollover while unacked.
- `full_lap_w{4,8}`: reach the same target one full period later and verify
  there is no second event.
- `critical_accepted_w{4,8}`: largest accepted distance `half_turn - 1`.
- `critical_rejected_w{4,8}`: exact half-turn rejection and no stored event.
- `race_w{4,8}`: drives `ack` high on the first ARMED due beat to prove it does
  not clear the new item, then shows an old-item ack coinciding with an
  immediate new due and distinct IDs 1/2.
- `consecutive_ack_w{4,8}`: three reminders with consecutive acknowledgements.

## Latest Verification Result

- `tests/test_wrap_reminder.py`: 18 passed.
- Waveform generator: 12 scenarios and 92 scenario checks passed.
- Yosys `synth -flatten -noabc; check; stat`: W=4 has 10/10 register bits,
  W=8 has 14/14, both report 0 problems and no latch or division/modulo cells.

The Yosys run uses `-noabc` because the sandboxed OSS CAD Suite ABC helper
cannot create its temporary script in this execution environment. The RTL
frontend, generic synthesis, gate mapping, `check`, and resource statistics
still execute successfully.
