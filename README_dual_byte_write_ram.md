# Dual byte-write RAM with deterministic same-cycle collisions

A synthesizable memory with **two byte-enabled write ports** and **two read
ports** that allows both writers to target the same row on the same clock edge
without any external locking or mutual exclusion.

## Files

- `dual_byte_write_ram.py` — the Amaranth component (`DualByteWriteRAM`).
- `test_dual_byte_write_ram.py` — pytest / Amaranth simulator acceptance tests.
- `export_verilog.py` — emits Verilog for an odd depth and a power-of-two depth.
- `tb_dual_byte_write_ram.v`, `run_iverilog.py` — Icarus Verilog self-check of
  the exported Verilog, plus a waveform.
- `make_waveform.py` — Python simulator waveform (`build/*.vcd`).
- `synth_check.ys` — Yosys latch / single-storage assertions.
- `build/` — generated Verilog, VCDs, and synthesis log.

## Interface and semantics

Write ports `w_a_*` and `w_b_*` each carry an address, per-byte write enables
(`granularity=8`), and data. Read ports `r_old_*` and `r_new_*` share the same
storage array but differ in transparency:

- `r_old_data` is **non-transparent** (read-before-write): on `r_old_en` it
  returns the row content immediately before the active edge.
- `r_new_data` is **transparent** (write-first): on `r_new_en` a same-cycle
  write to the addressed row is forwarded, so it returns the post-write value.

### Collision rule (deterministic)

- A byte lane driven by only one writer takes that writer's byte.
- A byte lane enabled by **both** writers on the same row is resolved with a
  fixed priority: **port `b` wins**, port `a`'s enable for that lane is masked.
- Lanes enabled by neither writer retain their previous data.
- Writes to different rows (including adjacent addresses) are independent and
  are never merged; both update in the same cycle.

The arbitration is pure combinational masking
(`w_a_en & ~(same_row & w_b_en)` per lane), so there are no latches and the
winning write is identifiable in the waveform. Tests set the overlapping byte's
initial value, writer-a value, and writer-b value to three distinct constants
so the accepted logical write is unambiguous.

### Retention

Both read ports are synchronous and hold their last output while their `en`
is low, matching the standard synchronous RAM hold rule; changing the address
or writing the row while disabled does not disturb the held value.

### No storage duplication

A single `amaranth.lib.memory.Memory` backs all ports. Yosys reports exactly
one `$mem_v2` cell and the same small set of read registers regardless of
depth (verified at depths 7, 64, and 257); adding read ports does not copy the
storage array.

## Reproduce

```sh
# Python model + acceptance tests (depths 7 odd and 8 power-of-two)
python -m pytest test_dual_byte_write_ram.py -q

# Waveform from the Python simulator
python make_waveform.py

# Generate Verilog for both depths
python export_verilog.py

# Synthesize and assert zero latches / single memory cell
yosys -s synth_check.ys

# Co-simulate the exported Verilog with Icarus and dump a VCD
python run_iverilog.py
```

The default, no-argument construction `DualByteWriteRAM()` elaborates and
simulates unchanged (covered by `test_default_simple_construction`).
