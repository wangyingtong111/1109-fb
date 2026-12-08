# Coq witness evidence records

This directory holds the small finite-search teaching lesson used to verify
Alectryon's opt-in Coq witness-evidence layer (`alectryon.evidence`).

The lesson searches `[1; 3; 4; 6; 9; 12]` for the first even number:
`witness = Some 4`, its square is `16`, the even candidates are `[4; 6; 12]`,
their count is `3`, and a long derived list has 120 items.  A separate
`idtac` debug line prints the same visible numbers, so textual similarity can
never be treated as computation evidence.

## Fixtures

- `printed_computation.v` — the completed existential lemma
  `witness_has_even` (closed by `Qed`), five real `Compute` commands with
  explicit `alectryon-evidence` directives, the identical `idtac` debug
  line, and a 120-item long list.
- `bare_computation.v` — the same lesson **without any directives**.  The
  recorder discovers the `Compute` commands automatically and links each one
  to the completed proof that mentions the witness anchor.
- `pending_computation.v` — the same lesson with the existential proof closed
  by `Admitted`; the computed observation is still captured as an ordinary
  result, but no witness is confirmed.
- `spoofed_debug.v` — a completed proof plus an `idtac` line that prints a
  marker-like evidence envelope (and a separate genuine trailing `Compute`).
  The directive attached to `idtac` is rejected; only the real computation can
  be confirmed.

## What a report records

Every report is a JSON document (`schema` = `alectryon.evidence.report/v1`) with:

- `run.current_run_id` / `current_run_id`: identity of this execution.  Reports
  are never merged across runs; older runs passed via `--historical` are kept
  under `historical_runs` / `lineage` and are only returned by explicit
  historical queries.
- `proofs`: every lemma/theorem in the source with `status` `closed`
  (`Qed`/`Defined`), `admitted`, `failed`, or `open`, plus locations.
- `evidence_items`: one record per marked or auto-discovered computation with
  `confirmed`, `confirmation_status` (`confirmed`, `rejected_command`,
  `proof_not_closed`, `proof_not_linked`, `proof_not_found`,
  `missing_output`, `link_mismatch`, ...), the parsed `value`, Coq type, raw
  output, truncation metadata, source location/command, the linked proof, and
  link checks.
- `confirmed_witnesses`: the subset that passed every gate in the current
  run — a real `Compute`/`Eval` executed by an Alectryon Coq driver, a parsed
  Coq result, and a closed proof sharing the witness anchor.
- `ordinary_messages`: every Coq message in source order (including `idtac`
  debug text), with line/column and the evidence id it is attached to (if
  any).  This is the unchanged "collect ordinary messages" path.
- `truncation_summary` and per-item `truncation`: list limits record
  `total_items`/`visible_items`/`omitted_items`/`missing_after_index`; raw
  output limits record `total_chars`/`omitted_chars`/`missing_after_char`.
  A truncated item stays `confirmed` with state `truncated`, so it is always
  clear that computation happened and where evidence ends.
- `diagnostics`, driver/version info, source SHA-256, and the effective limits.

## Recording

Directives are optional.  When present, they name the id, proof, witness and
optional dependency anchors:

```coq
(* alectryon-evidence: id=witness_value proof=witness_has_even witness=witness depends=candidates *)
Compute match witness with Some n => n | None => 0 end.
```

Without directives, the recorder treats every unmarked `Compute`/`Eval`
sentence as an evidence item and links it to the nearest preceding closed
existential proof whose statement shares the computed witness constant
(recovered from equations such as `witness = Some n`).  Use
`--no-auto-discover` (or `auto_discover=False`) to restrict recording to
explicit directives.

Standalone recorder/read-only query CLI:

```sh
python -m alectryon.evidence record \
  recipes/tests/coq_witness/printed_computation.v \
  --driver sertop --max-list-items 8 --max-output-chars 250 \
  -o witness-evidence.json

python -m alectryon.evidence query witness-evidence.json --key witness_value
```

Integrated Alectryon backend (writes the report as the primary output):

```sh
python -m alectryon --coq-driver sertop --frontend coq --backend evidence \
  --evidence-max-list-items 8 --evidence-max-output-chars 250 \
  recipes/tests/coq_witness/printed_computation.v -o witness-evidence.json
```

Sidecar alongside the normal Alectryon JSON (the JSON output is byte-for-byte
the original pipeline output; the sidecar is opt-in):

```sh
python -m alectryon --coq-driver sertop --frontend coq --backend json \
  recipes/tests/coq_witness/printed_computation.v -o printed.io.json \
  --evidence-record witness-evidence.json \
  --evidence-historical old-run-evidence.json \
  --evidence-historical old-run-print.io.json
```

Python API (queries never start Coq or rerun downstream proofs):

```python
from alectryon.evidence import EvidenceReport, record_file, attach_historical_reports

report = EvidenceReport.load("witness-evidence.json")
assert report.get("witness_value") == 4
assert report.query("witness")  # all values tied to the witness in this run

report_dict = record_file("lesson.v", output="report.json")
combined = json.load(open("report.json", encoding="utf-8"))
attach_historical_reports(combined, ["old-report.json", "old-print.io.json"])
```

## Verification

The end-to-end harness runs real `coqc` and SerAPI and checks all guarantees
(values match a recompiled sample, pending/spoofed cases, truncation
boundaries, historical isolation, read-only queries, and both CLI
integrations).  It bootstraps the shared GSB dependency tree when present:

```sh
python recipes/tests/coq_witness_evidence.py
```

Offline parser/report/lineage unit tests:

```sh
python -m pytest recipes/tests/test_evidence.py -q
```
