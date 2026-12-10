# Position-Aware Window Replay

This workspace adds a small, independently verifiable replay layer for list
window reads.  It addresses the failure mode where a short final prefix is
merged by length alone: a length-preserving concatenation can still omit a
later sample and reread an earlier adjacent duplicate.

## Core invariant

A request is a half-open range `[start, start + width)`.  The actual read is
the source slice after tail clamping:

```text
actual_count = min(width, max(0, list_length - start))
actual_stop  = start + actual_count
items        = source[start:start + width]
next_cursor  = actual_stop
```

Therefore adjacent continuation windows satisfy:

```text
next.actual_start == previous.actual_stop
previous.items ++ next.items
  == (source.drop previous.requested_start).take(
       previous.items.length + next.items.length)
```

The Lean theorem `WindowReplay.runWidths_chain_continuous` proves this for
arbitrary lists and arbitrary width sequences.  The later theorem
`WindowReplay.switch_to_smaller_window_continuous` reuses that general result
for a sequence containing a smaller window.  The corollary
`WindowReplay.runWidths_complete_eq` shows that a sequence whose actual counts
account for the whole source reconstructs the original list exactly.

## Stop states

| Reason | Condition |
| --- | --- |
| `zero_width` | Request width is zero. |
| `window_filled` | The full width was returned and the tail was not reached. |
| `exact_tail` | The actual endpoint equals the list length and the full width was returned. |
| `short_tail` | The remaining suffix was shorter than the requested width. |
| `at_tail` | A positive-width read starts exactly at `list.length`. |
| `beyond_tail` | A positive-width read starts after `list.length`. |

Negative starts or widths are rejected by `ReadRequest.validate()` before a
`WindowReader` cursor or history changes.

The canonical demo also records two consecutive empty windows after an exact
full-list read: the first has `at_tail`, and a following zero-width request
has `zero_width`.  Both return no samples, but their stop reasons and
coordinates remain separately queryable.

## Files

- `formal/WindowReplay.lean`: canonical Lean model, universal continuity
  theorems, four-sample `[1, 2, 2, 3]` demonstration, and the
  length-only overlap counterexample `[1, 2, 2, 2]`.
- `window_replay/model.py`: request/report/reason types aligned with Lean.
- `window_replay/reader.py`: stateful reader, arbitrary boundary queries, and
  isolated `ProgressSession` handles.
- `window_replay/verify.py`: positional, slice, order, duplicate-count, and
  no-reread checks.
- `window_replay/lean_bridge.py`: locates Lean and records a kernel receipt.
- `window_replay/evidence.py`: deterministic 10,000-replay JSONL generator and
  validator.
- `window_replay/cli.py`: command-line entry point.
- `tests/unit/test_window_replay.py`: focused regression and property tests.
- `artifacts/window_replay_demo.json`: small named demonstration including
  sample values.
- `artifacts/window_replay_10000.jsonl`: compact persistent replay evidence.
- `artifacts/window_replay_evidence_summary.json`: counts, checks, digest, and
  Lean receipt summary.
- `artifacts/lean-kernel-receipt.json`: Lean version, return code, theorem
  axioms, and confirmation marker.
- `artifacts/lean-WindowReplay.txt`: captured Lean demonstration/check output.

## Reproduce the Lean check

From the repository root, with Lean 4.33.1 available:

```powershell
lean formal/WindowReplay.lean
```

The module exits successfully and prints
`WINDOW_REPLAY_KERNEL_CONFIRMED`.  The three continuity declarations depend
only on the standard Lean axioms `propext`, `Classical.choice`, and
`Quot.sound`; the four checked declarations include
`runWidths_complete_eq`, and the output contains no `sorryAx`.

The Python bridge can run the same check and write a receipt:

```powershell
.\.venv\Scripts\python.exe -m window_replay.cli verify-kernel
```

## Use the Python client

```python
from window_replay import WindowReader, LeanKernelVerifier

source = [1, 2, 2, 3]
reader = WindowReader(source)

first = reader.read(3)       # [1, 2, 2], actual [0, 3), reason window_filled
second = reader.read(1)      # [3],       actual [3, 4), reason exact_tail
third = reader.read(2)       # [],        actual [4, 4), reason at_tail

print(first.evidence())      # requested range, actual stop, reason, flags
print(reader.cursor)         # 4
print(reader.verify_history().ok)

receipt = LeanKernelVerifier().verify()
print(receipt.confirmed)     # True after the Lean module compiles
```

An arbitrary boundary can be queried without moving the sequential cursor:

```python
report = reader.query_boundary(start=5, width=2)
print(report.reason)         # StopReason.BEYOND_TAIL
print(report.actual_stop)    # 5
```

Invalid requests do not mutate confirmed progress.  `ProgressSession` keeps
independent cursors for named readers over the same immutable source.

## Generate and validate persistent evidence

```powershell
.\.venv\Scripts\python.exe -m window_replay.cli replay --count 10000
.\.venv\Scripts\python.exe -m window_replay.cli check-evidence artifacts\window_replay_10000.jsonl
```

Each JSONL line is one deterministic replay.  It contains:

- requested and actual ranges for every sequential window;
- stop reasons;
- four independent edge queries per replay (`zero_width`, `exact_tail`,
  `at_tail`, and `beyond_tail`);
- positional/order/duplicate verification results;
- `kernel_confirmed` inherited from the Lean receipt.

The bulk evidence intentionally does **not** persist `items`, values, samples,
or per-read copies.  Only the small named demo JSON includes the four
canonical sample values.

The checked-in generated run has:

- 10,000 replay records;
- 89,946 window/query events;
- all continuity and duplicate checks passing;
- SHA-256 `d0eaac6e8f45475a2f1497828d147cdec981f2b56478f77c9422eca70e9aaf7d`
  for `artifacts/window_replay_10000.jsonl`.

## Run tests

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit/test_window_replay.py -q --override-ini="addopts="
```

The test module includes the canonical four-list trace, the length-only
counterexample, all edge states, 80 deterministic arbitrary-list/width
property cases, invalid-request isolation, evidence schema validation, and a
real Lean kernel compilation check when `lean` is discoverable.
