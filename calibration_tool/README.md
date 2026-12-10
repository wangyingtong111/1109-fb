# Calibration diagnostics over a pyelftools + QEMU replay

This package solves a concrete ambiguity in an ELF that carries a small
calibration section:

- several records start with the **same printable marker** `CAL1`,
- a normal ELF browser only reports the file-level byte order
  (`EI_DATA`), while two board configurations interpret the same raw field
  with different endian and control-word rules, and
- a neighbouring 32-bit control word must stay separate from the measured
  value instead of being folded into it.

The diagnostic proves three things for every run: the **actual offset** that
was accessed, the **interpretation rule** that was applied, and the **raw
bytes** that were observed. A measurement is only reported when this run
actually read the expected record inside the observation window.

## Layout

`calibration_tool/firmware/`
- `calib_model.py` - 16-byte record layout, board table, CRC-16 and the
  board-specific value/control-bit interpretation.
- `thumb_asm.py` - dependency-free Thumb (ARMv7-M) assembler. The sandbox has
  no usable external compiler, so the firmware is assembled in Python.
- `elf_emitter.py` - emits the little-endian ET_EXEC ARM ELF with separate
  flash/RAM `PT_LOAD` segments, fully inspectable through pyelftools.
- `firmware_spec.py` - the bare-metal firmware: reads the board id from the
  semihosting command line, resolves an explicit board-table offset, copies
  exactly one 16-byte window, and emits one ASCII frame on the UART.
- `sample_data.py` - the two hex-checkable sample data sets.

`calibration_tool/tools/`
- `build_samples.py` - generates `elf/sample_alpha.elf` and
  `elf/sample_beta.elf`.
- `qemu_replay.py` - runs one QEMU configuration inside a bounded window and
  returns explainable statuses (`OK`, `BAD_BOARD`, `WINDOW_EXPIRED`,
  `TRUNCATED_FRAME`, `QEMU_ERROR`).
- `frame_codec.py` - strict frame parser; incomplete frames never become
  measurements.
- `calibration_diagnose.py` - the pyelftools entry point: static ELF facts +
  runtime frame + access proof + separated value/control-bit report.
- `run_replay.py` - replays both board configurations and writes a JSON
  report.

## The two samples

Both samples hold three records whose marker is always `CAL1`, so a
first-marker scan would always pick record 0. The board table is the only
selector:

- `sample_alpha.elf` - board A reads offset `0` little-endian; board B reads
  offset `16` big-endian. The same raw field `11223344` decodes to
  `11223344` (A) versus `44332211` (B).
- `sample_beta.elf` - the raw field is unchanged but the neighbouring control
  word changes, so the reported value stays `0100` for board A while the
  observed control bits differ.

## Reproduce from an independent terminal

All commands run from the repository root with the project virtualenv.

```sh
# 1. build the two firmware ELFs (pure Python, no external toolchain)
.venv/Scripts/python.exe calibration_tool/tools/build_samples.py

# 2. replay one ELF under both board configurations and print the report
.venv/Scripts/python.exe calibration_tool/tools/calibration_diagnose.py \
    calibration_tool/elf/sample_alpha.elf

# 3. write JSON reports for both samples
.venv/Scripts/python.exe calibration_tool/tools/run_replay.py \
    calibration_tool/elf/sample_alpha.elf
.venv/Scripts/python.exe calibration_tool/tools/run_replay.py \
    calibration_tool/elf/sample_beta.elf

# 4. run the tests (QEMU integration tests self-skip if QEMU is absent)
.venv/Scripts/python.exe -m unittest \
    calibration_tool.test.test_calibration \
    calibration_tool.test.test_diagnostic_logic
```

A single QEMU run is also directly checkable on the terminal, for example:

```sh
qemu-system-arm.exe -M lm3s6965evb -nographic \
    -semihosting-config enable=on,arg=A \
    -kernel calibration_tool/elf/sample_alpha.elf
```

## Observation window and refusal rules

The firmware copies exactly 16 bytes - it never scans or dumps the address
space. The host runner waits for a single frame within a fixed timeout. If
QEMU does not reach `SYS_EXIT` in time, or the frame is missing its header or
terminal `STATUS` line, the report says `NO_CONCLUSION` with an explanation
instead of inventing a value. When the runtime offset or bytes do not match
the board-selected static record, the diagnostic likewise refuses to interpret
the data, which is what prevents identical markers from collapsing onto the
first matching record.

The pre-existing static ELF byte-order report is preserved unchanged: each
diagnostic report still prints the file-level `EI_DATA`/little-endian fact
alongside the configuration-specific runtime interpretation.
