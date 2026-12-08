# locvalue: evidence-aware variable reconstruction

`locvalue` answers a narrow but tricky question when debugging optimized C
code: **at this exact stop, which bytes of this composite variable can I
actually prove, and where did each byte come from?**

A DWARF location expression can be decoded into an opcode list, but a static
list cannot tell whether the registers and stack slots it names were captured
at the current stop. `locvalue` evaluates the location description against a
concrete, sparse stop snapshot and keeps per-bit provenance, so the result is
auditable rather than a best-effort pretty print.

## The three ways a range can be missing

Optimized code routinely makes part of a variable unreadable. Conflating the
reasons makes reports misleading, so each byte slot carries one of four
states (`locvalue.model.ObservationStatus`):

- `OBSERVED` — backed by a register or memory read present in the snapshot;
- `OPTIMIZED_OUT` — the description assigns no storage here (an empty
  `DW_OP_piece`, `DW_OP_GNU_uninit`, or no location-list entry at the PC);
- `NOT_COLLECTED` — storage exists, but the required register or memory window
  was not included in this snapshot;
- `UNSUPPORTED_EXPR` — the description uses an opcode the evaluator does not
  implement.

A register that reads zero is still `OBSERVED`: presence is tracked by a
per-bit mask, never by "the value looks non-zero". Two stops that print the
same surviving integer therefore still report different proven bit counts when
the missing ranges differ.

## Bit-level precision

`DW_OP_piece` and `DW_OP_bit_piece` are both supported. A 12-bit piece marks
exactly 12 bits in the object's coverage map instead of rounding up to two
bytes. Each `MemberReport` exposes:

- `value_bytes` — observed bytes in target order, unobserved bits zero-filled;
- `observed_mask` — a bit per proven bit, so zero values stay distinguishable
  from absent data;
- `observed_bits` / `total_bits` — the provable precision for that member.

## Sparse, bounded snapshots

`locvalue.engine.Snapshot` only exposes register lookups and bounded byte
reads. `DictSnapshot` stores the registers and stack windows the caller
actually collected; it never reaches outside those segments, so inspecting a
handful of live variables never pulls a whole process image into Python.

Two bounds are configurable on `LocationEvaluator`:

- `max_object_size` — per-object byte cap; an oversize request raises
  `LimitExceeded` with the requested value and the configured limit;
- `max_memory_read` — cap on any single dereference / memory piece.

This keeps memory use linear in the referenced pieces, not the address space,
which matters when thousands of stops are analysed in a loop.

## Typical flow

```python
from elftools.elf.elffile import ELFFile
from locvalue.engine import DictSnapshot, LocationEvaluator
from locvalue.variables import VariableResolver

with open('program.o', 'rb') as stream:
    elf = ELFFile(stream)
    dwarfinfo = elf.get_dwarf_info()
    resolver = VariableResolver(dwarfinfo, elf.get_machine_arch())

    snapshot = DictSnapshot(
        registers={0: rax, 5: rdi, 3: rbx},
        memory_segments={frame_base - 24: stack_window},
        frame_base_value=frame_base,
    )
    report = resolver.reconstruct('local', program_counter, snapshot)
    print(report.provenance_summary())
    for member in report.members:
        print(member.name, member.observed_bits, '/', member.total_bits)
```

The original expression is always retained on the report: `raw_expression`
holds the untouched DWARF blob and `expression_text` its pyelftools-rendered
form, so the raw encoding stays readable independently of the evaluation.

## Supported expression subset

Register producers (`DW_OP_regN`, `DW_OP_regx`), frame/CFA and base-register
addressing (`DW_OP_fbreg`, `DW_OP_bregN`, `DW_OP_bregx`,
`DW_OP_call_frame_cfa`), constants and address arithmetic, `DW_OP_deref`,
`DW_OP_stack_value`, `DW_OP_implicit_value`, the common bitwise/integer ops,
and both piece separators are evaluated. Anything else is reported as
`UNSUPPORTED_EXPR` rather than guessed; `supports_expression()` lets callers
check capability up front.
