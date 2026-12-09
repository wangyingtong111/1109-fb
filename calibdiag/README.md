# calibdiag — calibration-table identity diagnostics

Diagnoses which calibration table a given QEMU run actually read when one ELF
embeds two tables that share a leading check value.

## The ambiguity

Both tables are present in the same image and begin with the same check
value. A symbol table or a log line that only captures the first sample
cannot tell them apart. Changing launch conditions changes which later
samples are read, yet both tables stay visible in the file.

## Two evidence states

The package never conflates "exists in the image" with "read by the run":

| State | Meaning | Source |
| --- | --- | --- |
| `static` | A candidate table addressable in the ELF. Says nothing about use. | symbols + sections |
| `runtime` | A table the run was observed reading. | concrete load addresses in the trace |

Attribution is decided **only** by a read address falling inside a
candidate's `[vaddr, vaddr + size)` range. A shared check value, a matching
name, or mere presence never marks a table as used. Each table gets a stable
`table_id` derived from the image SHA-256, symbol, address and size, so two
tables with identical data remain distinct objects, and two launch conditions
that hit different addresses are never merged.

## What a report contains

For each run, the report records:

* `used_table_id` — identity of the table actually read (`null` if none).
* `runtime.used_table.runtime_address` — its runtime address.
* `runtime.points` — samples obtained, in index order. Indices inside the
  observed window that were never read are emitted as
  `{"state": "unknown"}`; missing observations are never guessed.
* `static_candidates` — the full image-only object list, always available.
* `image` — file path plus SHA-256 and GNU build-id, so the report can be
  independently matched to the exact ELF and run.

## Bounds and isolation

* **Bounded window:** at most `MAX_OBSERVATION_POINTS` (80) distinct sample
  points are retained per run. Further points are dropped and counted in
  `dropped_points`; late or out-of-order arrivals never extend the window.
* **Size budget:** the serialized record of the 80 points stays under
  `TOTAL_BUDGET_BYTES` (1 MiB); the serializer raises `BudgetExceeded`
  rather than overflow.
* **Run isolation:** each report is built for one `run_id`; trace lines from
  other runs are ignored, so multi-run traces keep separate reports.
* **Low overhead:** per-access work is constant-time and only addresses
  inside a candidate are attributed. A 200k-event microbenchmark shows the
  resolve step costs ~0.24x of trace ingestion, well within the 2x
  local-diagnostic budget.

## Usage

```bash
python -m calibdiag.cli catalog demo.elf
python -m calibdiag.cli report  demo.elf --run run-7 --trace run7.log
```

Trace line format (reads matter; writes are counted but not attributed):

```text
<run_id> R <hex_address> <hex_value?>
run-7 R 0x4000a8 0xabcd
```

## Layout

* `elfbuild.py` — dependency-free synthetic ELF64-LE builder used by tests.
* `identity.py` — SHA-256 and GNU build-id fingerprints.
* `static.py` — static candidate catalog.
* `trace.py` — tolerant bounded trace parser.
* `resolve.py` — address-based attribution and the bounded window.
* `report.py` — report rendering and budget enforcement.
