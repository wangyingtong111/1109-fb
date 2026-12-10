# Runtime-only section data

An ELF file describes `SHT_NOBITS` sections (usually `.bss` and `.tbss`)
with a size and a virtual address, but it does not store their bytes.  The
usual `Section.data()` call therefore returns a zero-filled placeholder.
That placeholder is not an observation: it cannot tell an all-zero runtime
value apart from a range that was never captured.

`elftools.elf.runtime` keeps those two kinds of evidence separate.

## Static facts

Section headers, including `sh_addr`, `sh_size`, and `sh_offset`, are still
available through the normal API and through `readelf -S`:

```python
from elftools.elf.elffile import ELFFile

with ELFFile.load_from_path('firmware.elf') as elf:
    bss = elf.get_section_by_name('.bss')
    print(hex(bss['sh_addr']), bss['sh_size'])
    print(bss.has_file_data)   # False for SHT_NOBITS
    print(bss.file_data())     # b''
```

## Runtime evidence

Core dumps and raw debugger dumps are exposed as a lazy `RuntimeMemory`.
Only `p_filesz` bytes of a core `PT_LOAD` segment count as observed.  Bytes
that the core omitted remain unobserved even if `p_memsz` is larger.

```python
from elftools.elf.runtime import RuntimeMemory

with RuntimeMemory.from_core('run1.core', load_time=100.0) as memory:
    value = memory.read(0x20001000, 4)
    if value is None:
        print('not captured')
    else:
        print(value.hex())
```

Attach a memory source to the ELF and the effective section view overlays
runtime bytes without copying the whole ELF image:

```python
elf = ELFFile.load_from_path('firmware.elf', memory=memory)
bss = elf.get_section_by_name('.bss')
print(bss.data())              # None if any part of .bss was unobserved
print(bss.evidence().to_dict())
```

`Section.data(memory)` accepts a source explicitly as well.  For a
file-backed section, observed runtime bytes override the corresponding file
bytes and unobserved bytes keep their file value.  For `SHT_NOBITS`, any
hole makes the complete result `None`; the per-range evidence is still
available through `MemoryRead.observed` and `MemoryRead.unobserved`.

## Runs, probes, and first touch

`RuntimeRun` and `WatchWindow` group observations by cold boot.  A watch
point stores only the requested bytes, so eighty points remain far below the
one-megabyte report budget.  `first_touch` is recorded when a region is first
read, is clamped to the image load time, and does not change on later reads.

The command-line report accepts one or more runs:

```text
python scripts/runtime_report.py \
  --elf firmware.elf \
  --run run1=early.core \
  --run run2=late.core \
  --section .bss \
  --probe .bss:0:8@record \
  --probe .bss:0x1000:8@status \
  --pretty
```

Each record has `value: null` and `observed: false` when the range was not
captured.  A real all-zero value is reported as `observed: true` with a
hexadecimal value such as `"00000000"`.  Records stay inside their run, and
the original section size and address remain in `static_sections`.

For a quick single-run inspection, `readelf.py` also accepts a core dump for
hex or string dumps of runtime-only sections:

```text
python scripts/readelf.py --core run1.core -x .bss firmware.elf
```

Without `--core`, the same command keeps its original behavior and reports
that `SHT_NOBITS` has no file data to dump.

For a QEMU target with a gdb stub, capture a raw window with gdb and pass its
base address to the report:

```text
gdb -batch -ex 'target remote :1234' \
    -ex 'dump binary memory run1-early.bin 0x601020 0x601030'
python scripts/runtime_report.py --elf firmware.elf \
    --run run1=run1-early.bin@0x601020 --probe .bss:0:16@record
```

Capture the same window again later under the same run id to add a later
sample.  A second QEMU boot uses a different run id, so its early zeroes and
later values never get mixed with the first boot.
