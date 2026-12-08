# Multi-source open-drain pin

`myhdl/multi_source_pin.py` resolves several release/pull-low sources onto one
slow bidirectional pad. The electrical rule is wired-AND:

```text
effective[i] = requests[i] and not reset_mask[i]
controller_mask = effective
pin = 0 when controller_mask != 0, otherwise high-Z
logical pin with external pull-up = 0 when any source is active, else 1
```

Bit `i` is the stable label of source `i`. Releasing one source therefore does
not raise the pin while another source remains active. A per-source reset bit
removes that source from `controller_mask` without changing the labels of the
other sources.

## Usage

```python
from myhdl import Signal, TristateSignal, intbv
from myhdl.multi_source_pin import multi_source_open_drain_pin, PinPortConfig

source_count = 2
requests = Signal(intbv(0)[source_count:])
reset_mask = Signal(intbv(0)[source_count:])
pin = TristateSignal(True)
controller_mask = Signal(intbv(0)[source_count:])

dut = multi_source_open_drain_pin(
    requests, reset_mask, pin, controller_mask
)
dut.convert(hdl="Verilog", path="build/multi_source_pin", name="multi_source_pin")

config = PinPortConfig.open_drain(source_count)
```

The default configuration and `PinPortConfig.open_drain(n)` allow only
`release` and `pull_low`. `PinPortConfig.full_drive(n)` additionally permits
`pull_high` for legacy or diagnostic models; conflict diagnostics only name
states accepted by the supplied configuration.

The original one-driver `TristateSignal` plus `.driver()` pattern remains
available through `single_source_open_drain_pin(request, pin)` and directly
through MyHDL's existing tristate API.

## Required waveform

`required_two_source_trace()` returns the canonical 14-point sample. Bit 0 is
source A and bit 1 is source B:

- times 2–3: both sources overlap while pulling low;
- times 4–5: A releases first and B keeps the pin low, then both release;
- time 6: reset is asserted while the pin is already idle;
- time 9: reset cuts source A while B still holds the pin low;
- times 11–12: B releases while A begins driving during handoff.

`phase_swapped_trace()` exchanges the two bit positions. Both traces have the
same pin sequence and low runs `[(1, 5), (8, 13)]`, covering nine logical
tick intervals of low level.

## Verification

From the repository root, with the OSS CAD Suite binaries on `PATH` (the
focused tests also detect
`E:\GSB\lowlevel-formal-20261209\tools\cad\oss-cad-suite\bin`):

```powershell
.\.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider -q `
  myhdl/test/core/test_multi_source_pin.py `
  myhdl/test/conversion/toVerilog/test_multi_source_pin.py
```

The focused suite checks the Python model, exhaustive request/reset
combinations for N=1..4, every waveform observation, phase-order independence,
direct Python-to-Icarus trace equality for canonical and swapped waveforms,
Yosys `t:$dlatch` assertion, and `3*N + 1` port bits for N=1,2,4,8.
