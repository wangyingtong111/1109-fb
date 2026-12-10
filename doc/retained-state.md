# Soft-reboot retained-state diagnostics

`scripts/retained_state.py` combines a static ELF with a bounded runtime
observation trace.  It answers three separate questions:

1. Which ranges changed during the run, and when?
2. Which observed ranges survived a reboot without being initialized again?
3. Which conclusions have runtime evidence, and which ranges were never
   observed?

The existing `ELFFile`, `Section.data()`, and `scripts/readelf.py` interfaces
are unchanged.  Static section headers, symbols, and file-backed bytes must
still be inspected through those APIs.

## Invocation

```text
python scripts/retained_state.py firmware.elf observations.json
python scripts/retained_state.py firmware.elf observations.jsonl --format json
```

Useful options:

- `--retained-section NAME` declares an ELF section that is explicitly
  required to survive reboot.
- `--max-record-size` lowers the per-record capture limit.  It cannot raise it
  above 1 MiB.
- `--low-address-bits` controls collision reporting for ranges whose full
  addresses differ but whose low bits coincide.
- `--allow-over-budget` prints a report whose declared observation overhead
  exceeds the baseline runtime instead of returning status 2.

## Static ELF evidence

`SHT_NOBITS` sections such as `.bss` or a board-specific `.noinit` have no
file-backed initial bytes.  `SHT_PROGBITS` and similar sections do.  The report
uses that distinction directly:

- a wholly unobserved file-backed region is listed under `file-only` evidence;
- a wholly unobserved `SHT_NOBITS` region is listed under `unobserved` with
  `evidence=no-static-initial-value`;
- partially observed regions report only their unobserved gaps.

Section names containing `noinit`, `no_init`, `retained`, `persistent`,
`persist`, or `uninit` are treated as retention declarations.  A trace can
declare additional ranges explicitly.

## Trace format

A JSON object is preferred:

```json
{
  "baseline_seconds": 4.0,
  "observed_seconds": 6.2,
  "retained": [
    {"address": "0x20001020", "size": 16, "label": "boot-counter"}
  ],
  "events": [
    {"type": "boot", "seq": 0, "time_ns": 0, "boot": "cold"},
    {"type": "sample", "seq": 1, "time_ns": 10,
     "address": "0x20001020", "data": "deadbeef"},
    {"type": "reset", "seq": 2, "time_ns": 20, "boot": "warm",
     "order": ["noinit", "bss"]},
    {"type": "sample", "seq": 3, "time_ns": 30,
     "address": "0x20001020", "data": "deadbeef"},
    {"type": "init", "seq": 4, "time_ns": 40,
     "address": "0x20001030", "size": 4, "reason": "normal"}
  ]
}
```

JSONL is also accepted, with one event per line.  Event sequence numbers must
be strictly increasing.  If omitted, they are assigned in input order.

Event types:

- `boot` starts the first phase.
- `reset` starts a new phase and records its parent.  It may include a
  `reinitialized` list of `{address, size}` ranges and a `retained` list.
- `sample` (aliases: `read`, `observe`) is an observed byte range.
- `write` is an observed state change.
- `init` (alias: `reinit`) is a normal or explicit reinitialization.  Use
  `reason` to distinguish policy.
- `retain`/`retained` declares an expected-retained range.

Addresses accept integers or strings with `0x`.  `data` accepts hex, a byte
list, or base64 when `"encoding": "base64"` is present.  If both `size` and
`data` are given, they must agree.  An `init` or `write` may carry only
`size`; that proves a declaration but cannot prove which value was written.

## Retained proof

The analyzer reports a range as retained only if all of these hold:

1. It was observed before a reset and after the immediately following reset.
2. The overlapping bytes are identical.
3. No overlapping `write` or `init` event occurred between the observations.
4. The range is covered by an explicit retention declaration.

One snapshot, or observations confined to one phase, cannot satisfy this.
When bytes match across a reset but no declaration exists, the observation is
reported as `prior-value-not-reinitialized`, not as retained state.

If an `init` occurs before a sample in the current phase, the sample is
`current-after-reinit` even when its bytes happen to equal the previous boot.
This distinction is required when two legal boot orders produce the same final
reading.

Every report uses complete addresses and event sequence numbers.  A
`cross-phase` switch and a `same-phase` repeat are separate report sections, so
two ranges that happen to share low address bits are not merged.

## Budget

The hard maximum for one local record is 1 MiB.  If
`baseline_seconds` and `observed_seconds` are present, their difference must
not exceed `baseline_seconds`; otherwise the CLI returns status 2 unless
`--allow-over-budget` is used.  Missing duration fields are reported as
`overhead=not-verified`, not as a passing measurement.

## Python API

```python
from elftools.elf.retained import analyze_retained_state

report = analyze_retained_state("firmware.elf", "observations.json")
print(report.format_text())
data = report.to_dict()
```

`analyze_retained_state` accepts an existing `ELFFile` as well as a path or
binary stream.  A caller-supplied stream remains owned by the caller.
