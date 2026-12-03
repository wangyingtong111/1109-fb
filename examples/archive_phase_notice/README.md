# Archive phase notice — structured duplicate-header update

Offline verification for the approval-notification scenario: a local notice
carries two `X-Phase` markers (`intake` from phase one and `review` from phase
two); only the second marker is rewritten to `accepted`, while the first
marker, the original order and every other business header are preserved.

The check uses only local parsing and encoding — it never delivers mail or
opens a network connection.

## Run

From the repository root with the task Ruby environment:

```bash
ruby -Ilib examples/archive_phase_notice/verify_archive_phase.rb
```

The script exits `0` and prints `ALL_ARCHIVE_PHASE_CHECKS_PASSED` plus a
machine-readable `GSB_MAIL_11_ARCHIVE=` JSON receipt when every check passes.

## What it covers

- Updating the exact second `X-Phase` via `Mail::Header#references_for` and
  `Mail::Header::FieldReference#update`, with a Hash-like receipt reporting
  the original position (`1`), one-based occurrence (`2`) and final value
  (`accepted`).
- Re-encoding and reopening: two `X-Phase` fields remain in the original
  order as `intake`, `accepted`; `X-Other: stable` is unchanged.
- Reference stability when another same-name record is inserted before the
  selected field: the receipt keeps `position: 1` while `current_position`
  moves to `2`; the result is `intake, inserted, accepted`.
- Saving a `Mail::Header#dup` copy before the change and re-confirming the
  original source through the shared `source_token` and the receipt.
- Replacement of the selected record itself: the update returns a stale
  receipt with `error: "original candidate changed"` and `update!` raises
  `Mail::Header::OriginalCandidateChangedError`; the header is left untouched.
- Alternative entry points: exact `Mail::Field#update`, absolute
  `Header#update_field(index, value)`, selector Hashes,
  `Mail::Message#update_field(..., occurrence: 1)`,
  `Mail::Message#headers(field => value)`, `Field#value=` and
  `FieldList#[]=(index, string)`.
- Guards: a bare repeated name raises `AmbiguousFieldError`; an unknown
  position raises `UnknownPositionError` instead of updating the last item.
- Legacy behavior: singleton fields such as `Subject` still use the original
  replacement flow through `Header#[]=`; `To` addresses keep the normal
  address-list parsing; a parsed and re-folded duplicate field updates
  correctly.

The same scenarios are encoded as RSpec examples in
`spec/mail/header_field_reference_spec.rb`.
