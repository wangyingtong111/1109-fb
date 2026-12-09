# Runtime view overlap forensics

`pygdbmi.viewforensics` answers one read-only question about a running local
ELF: do its two runtime measurement views currently overlap in virtual address
space, and if only part intersects, exactly which byte interval is shared?

The relationship is established by the program while it runs. Static symbol
positions in the ELF cannot explain it, equal view names do not imply sharing,
and byte-identical content at disjoint addresses is an independent copy.

## Verdicts

| Verdict | Meaning |
| --- | --- |
| `identical_range` | Both views name exactly the same virtual address range. |
| `partial_overlap` | Both views exist and only the reported interval intersects. |
| `disjoint_copy` | The ranges never intersect; equal bytes are copies, not sharing. |
| `incomplete` | The round did not capture enough evidence for a conclusion. |

Every report carries the mapping fingerprint, the owning mapping of each
shared interval, per-view read summaries, the inaccessible ranges, the
verified byte intervals and the bounded-read metrics.

## Incomplete evidence is never a conclusion

If only one view could be sampled, the report is `incomplete` rather than a
definite "shared" or "not shared" claim. When a geometric overlap exists but a
sub-range cannot be read natively, the report keeps three things separate:

* the geometrically certain shared interval;
* the byte intervals that were actually verified;
* the ranges that remain inaccessible.

## Bounded, replayable bundles

Each observation is stored under `observations/<id>/`:

* `maps.txt` — the raw native mapping table;
* `reads.jsonl` — every bounded native read with its address, size, status and
  SHA-256, but never a copy of the whole address space;
* `manifest.json` — the deterministic report, metrics and hash-chain link.

A single sample's size grows with the measured views, not with the address
space span. Replay recomputes the report from the recorded native hashes and
verifies every checksum; any read outside the captured scope is rejected.
Consecutive manifests form a hash chain, so stopping and continuing at reused
addresses still distinguishes one observation from new data.

## Programmatic use

```python
from pygdbmi.viewforensics import (
    EvidenceBundle,
    GdbEvidenceSource,
    ViewSpec,
    capture_to_bundle,
)
from pygdbmi import GdbController

controller = GdbController()
# Attach/launch and stop the target first, for example with pygdbmi commands.
source = GdbEvidenceSource(controller)
bundle = EvidenceBundle("./forensics-bundle")
manifest = capture_to_bundle(
    bundle,
    source,
    observation_id="round-1",
    views=[
        ViewSpec("view_a", start=0x7F1000, size=4096),
        ViewSpec("view_b", start=0x7F2000, size=4096),
    ],
)
print(manifest["report"]["verdict"])
print(bundle.replay("round-1"))
```

On Linux, `ProcfsSource` reads `/proc/<pid>/maps` and `/proc/<pid>/mem`
directly without ptracing, and `InMemorySource` makes the whole pipeline
testable without a live process.

## Command line

```bash
python -m pygdbmi.viewforensics capture \
    --pid 4242 --observation-id round-1 --bundle ./bundle \
    --view view_a:0x7f1000:4096 --view view_b:0x7f2000:4096
python -m pygdbmi.viewforensics replay \
    --bundle ./bundle --observation-id round-1
python -m pygdbmi.viewforensics compare \
    --bundle ./bundle --first round-1 --second round-2
```

Use `--missing-view NAME` when a view could not be sampled; the resulting
round stays explicitly incomplete.

## Demo ELF

`tests/sample_c_app/viewforensics_demo.c` starts with both views at the same
range and moves the second view to a byte-identical independent copy after
`SIGUSR1`, reproducing the runtime relationship the package is designed to
adjudicate.
