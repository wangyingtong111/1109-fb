# Synthesis Resource Check

The module is exported with PyRTL's Verilog backend and checked with Yosys
using `synth -flatten -noabc; check; stat`.  ABC is omitted because the
restricted run environment's ABC temporary script fails; the RTL frontend,
generic synthesis, gate mapping, design check, and statistics still run.

| Width | Verilog | Yosys exit | Check problems | Register bits | Forbidden latch/div cells | Static `/` or `%` | Result |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 4 | `wrap_reminder_w4.v` | 0 | 0 | 10/10 | none | none | PASS |
| 8 | `wrap_reminder_w8.v` | 0 | 0 | 14/14 | none | none | PASS |

Expected register bits are `width` target bits + 2 FSM-state bits +
4 event-identifier bits.  The W=8 statistics contain only local
short-width arithmetic/comparison/mux logic mapped to gates and 14
one-bit flip-flops; no latch or division/modulo cell is present.

Detailed Yosys logs and parsed cell counts are in
`synthesis_summary.json` and `yosys_synth_w*.log`.
