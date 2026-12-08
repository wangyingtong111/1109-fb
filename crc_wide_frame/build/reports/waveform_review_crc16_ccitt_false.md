# Waveform Review — CRC-16/IBM-3740 / CCITT-FALSE (non-reflected)

## CRC Parameters

- Key: `crc16_ccitt_false`
- Width/poly/init/xor: `16`-bit, `0x1021`, init `0xFFFF`, xorout `0x0000`
- Reflect input/output: `False` / `False`
- Catalogue check for ASCII `123456789`: `0x29B1`

## Frame Results Aligned To Boundaries

| Seq | ID | Payload | Coverage | Boundary cycle | Time (ns) | Python CRC | Wave CRC | Empty | Hold/release |
|---:|---:|---|---|---:|---:|---:|---:|:---:|---|
| 1 | 1 | 10 B `00010203040506070809` | long,partial_tail_2,stop_wait | 2 | 55.000 | `C241` | `C241` | no | hold through 2..6, ack 7 |
| 2 | 2 | 1 B `a5` | last_one_byte,stop_wait | 9 | 125.000 | `04BF` | `04BF` | no | hold through 9..12, ack 13 |
| 3 | 3 | 4 B `10203040` | exact_full_word | 15 | 185.000 | `54F0` | `54F0` | no | ready/ack at 16 |
| 4 | 4 | 8 B `8081828384858687` | long,exact_full_words,stop_wait | 19 | 225.000 | `DB77` | `DB77` | no | hold through 19..23, ack 24 |
| 5 | 5 | 0 B `` | empty,after_long,stop_wait | 26 | 295.000 | `FFFF` | `FFFF` | yes | hold through 26..29, ack 30 |
| 6 | 6 | 6 B `112233445566` | long,partial_tail_2,adjacent_boundary | 33 | 365.000 | `9671` | `9671` | no | ready/ack at 34 |
| 7 | 7 | 1 B `c3` | last_one_byte,adjacent_boundary | 34 | 375.000 | `08DF` | `08DF` | no | ready/ack at 35 |
| 8 | 8 | 7 B `70717273747576` | long,partial_tail_3,adjacent_empty | 37 | 405.000 | `180A` | `180A` | no | ready/ack at 38 |
| 9 | 9 | 0 B `` | empty,adjacent_empty | 38 | 415.000 | `FFFF` | `FFFF` | yes | ready/ack at 39 |

## Waveform Artifacts

- VCD: [`../waves/crc16_ccitt_false.vcd`](../waves/crc16_ccitt_false.vcd)
- FST: [`../waves/crc16_ccitt_false.fst`](../waves/crc16_ccitt_false.fst)
- Cycle table: [`timeline_crc16_ccitt_false.csv`](timeline_crc16_ccitt_false.csv)
- Open with GTKWave:
  From `crc_wide_frame/`: `gtkwave build/waves/crc16_ccitt_false.vcd`
- Key signals: `clk`, `reset`, `s_valid`, `s_start`, `s_last`, `s_empty`, `s_frame_id`, `s_tail_bytes`, `s_data`, `s_ready`, `crc_state`, `m_result_valid`, `m_result_seq`, `m_result_id`, `m_crc`, `m_result_empty`, `m_result_held`, `m_result_ready`.

## Timing Relationships

- Cycle-accurate VCD comparison: **0 mismatches** across 256 command edges.
- F6->F7: completion cycles 33 and 34, gap 1 cycle / 10.000 ns; result sequence and frame ID change at the second boundary.
- F8->F9: completion cycles 37 and 38, gap 1 cycle / 10.000 ns; result sequence and frame ID change at the second boundary.
- Stop-and-wait frames keep `m_result_valid=1`, `m_result_seq/id/m_crc` stable and `m_result_held=1` until the cycle where `m_result_ready=1`.
- Empty frames assert `s_start=1`, `s_empty=1`, `s_valid=1` with no data beat; their result is still emitted and tagged with the frame ID.

