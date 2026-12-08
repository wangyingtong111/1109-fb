# CRC Wide-Frame Validation Report

Generated: `2026-12-09T03:47:17+08:00`

## Tools

- Python: `3.12.14`
- Icarus: `Icarus Verilog version 14.0 (devel) (s20260301-1427-g70e06496c-dirty) |  | Copyright (c) 2000-2026 Stephen Williams (steve@icarus.com)`
- Yosys: `Yosys 0.71+211 (git sha1 bc7e35f27, Release, GNU /usr/bin/x86_64-w64-mingw32-g++ 15.2.1)`

## Summary

- Total checks: `42`
- Passed: `42`
- Failed: `0`
- Synthesis no-latch: `True`

## CRC Configurations

| Config | Reference | VCD mismatch cycles | Results | Waveform | Review |
|---|---|---:|---:|---|---|
| `crc16_arc` | CRC-16/ARC (reflected) | 0 | 9 | [VCD](waves/crc16_arc.vcd) | [Review](reports/waveform_review_crc16_arc.md) |
| `crc16_ccitt_false` | CRC-16/IBM-3740 / CCITT-FALSE (non-reflected) | 0 | 9 | [VCD](waves/crc16_ccitt_false.vcd) | [Review](reports/waveform_review_crc16_ccitt_false.md) |

## Expected Result Sequence

### CRC-16/ARC (reflected)

| Frame | ID | Payload | CRC | Boundary cycle | Empty |
|---:|---:|---|---:|---:|:---:|
| F1 | 1 | 10B `00010203040506070809` | `4204` | 2 | no |
| F2 | 2 | 1B `a5` | `7BC0` | 9 | no |
| F3 | 3 | 4B `10203040` | `FA10` | 15 | no |
| F4 | 4 | 8B `8081828384858687` | `8FD9` | 19 | no |
| F5 | 5 | 0B `` | `0000` | 26 | yes |
| F6 | 6 | 6B `112233445566` | `6D0B` | 33 | no |
| F7 | 7 | 1B `c3` | `5140` | 34 | no |
| F8 | 8 | 7B `70717273747576` | `C5BE` | 37 | no |
| F9 | 9 | 0B `` | `0000` | 38 | yes |

### CRC-16/IBM-3740 / CCITT-FALSE (non-reflected)

| Frame | ID | Payload | CRC | Boundary cycle | Empty |
|---:|---:|---|---:|---:|:---:|
| F1 | 1 | 10B `00010203040506070809` | `C241` | 2 | no |
| F2 | 2 | 1B `a5` | `04BF` | 9 | no |
| F3 | 3 | 4B `10203040` | `54F0` | 15 | no |
| F4 | 4 | 8B `8081828384858687` | `DB77` | 19 | no |
| F5 | 5 | 0B `` | `FFFF` | 26 | yes |
| F6 | 6 | 6B `112233445566` | `9671` | 33 | no |
| F7 | 7 | 1B `c3` | `08DF` | 34 | no |
| F8 | 8 | 7B `70717273747576` | `180A` | 37 | no |
| F9 | 9 | 0B `` | `FFFF` | 38 | yes |

## Reproduce

```powershell
.\.venv\Scripts\python.exe crc_wide_frame\scripts\run_validation.py
```

Open a waveform with:

```powershell
gtkwave crc_wide_frame\build\waves\crc16_arc.vcd
gtkwave crc_wide_frame\build\waves\crc16_ccitt_false.vcd
```

## Synthesis

- `crc16_arc`: netlist [`synth/crc_wide_frame_crc16_arc_synth.v`](synth/crc_wide_frame_crc16_arc_synth.v), log [`synth/yosys_crc16_arc.log`](synth/yosys_crc16_arc.log); latch cells=`0`, latch warnings=`0`.
- `crc16_ccitt_false`: netlist [`synth/crc_wide_frame_crc16_ccitt_false_synth.v`](synth/crc_wide_frame_crc16_ccitt_false_synth.v), log [`synth/yosys_crc16_ccitt_false.log`](synth/yosys_crc16_ccitt_false.log); latch cells=`0`, latch warnings=`0`.
- Yosys `check` reports 0 problems; statistics show only synchronous enable flip-flops and combinational cells.
