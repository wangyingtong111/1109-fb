# PyPantograph

[![arXiv](https://img.shields.io/badge/cs.LO-2410.16429-b31b1b?logo=arxiv&logoColor=red)](https://arxiv.org/abs/2410.16429)

A Machine-to-Machine Interaction System for Lean 4.

Features:
- Programmatically execute tactics (`goal_tactic`)
- Handling of metavariable coupling
- Whole file specification conformity check (`check_track`)
- Extraction of tactic invocation data
- Inspection of Lean constants

## Installation

1. Install `uv`
2. Install `elan`: See [Lean Manual](https://docs.lean-lang.org/lean4/doc/setup.html)

### Install as a project dependency

3. Add the package to your project:
```sh
uv add git+https://github.com/stanford-centaur/PyPantograph
uv sync
```

### Build wheels from source

3. Clone this repository with submodules:
```sh
git clone --recurse-submodules <repo-path>
```
4. Execute
```sh
cd <repo-path>
uv build
```
5. Built wheels can be found at `dist/*.whl`

## Documentation

Build the documentations by
```sh
uv run --group dev jupyter-book build doc
```
Then serve
```sh
python3 -m http.server -d doc/_build/html
```

### Examples

For API interaction examples, see `examples/README.md`.

## Independent proof delivery

`pantograph.delivery` exports a proof that was closed in an interactive
Pantograph session as a small JSON receipt.  The receipt contains the closed
proof term, the original statement, an explainable local context, and the
exact standalone Lean source checked in a **new** one-shot Pantograph process.
It never reuses goal-state ids or REPL history from the exporting session.

The public verdict is explicit:

* `ProofDelivery.independently_verifiable` is true only when the fresh process
  accepted the generated declaration.
* `ProofDelivery.reason` / `reject_reason` names the rejection cause, for
  example `open_goals`, `has_sorry`, `missing_premise`,
  `missing_dependency`, `output_too_large`, or `kernel_timeout`.

```python
from pantograph import Server

with Server() as server:
    origin = server.goal_start(
        "∀ (α : Type) (A B C : List α), A ⊆ B → B ⊆ C → A ⊆ C"
    )
    context = server.goal_tactic(origin, "intro α A B C hAB hBC")
    closed = server.goal_tactic(
        context, "exact fun ⦃x⦄ hx => hBC (hAB hx)"
    )
    delivery = server.export_delivery(
        "list_inclusion_transitivity",
        closed,
        origin_state=origin,
        context_state=context,
    )
    assert delivery.independently_verifiable
```

The original `pantograph.export` names are still available:
`server.export_proof(...)` returns a `ProofExport`, and
`server.verify_export(export, verifier, name_map=..., dropped_hypotheses=...)`
re-checks it.  Both APIs share the same fresh-process verifier.

Run the end-to-end acceptance scenario:

```powershell
.venv\Scripts\python.exe examples\independent_proof_delivery.py
```

Re-check the committed inclusion-transitivity receipt in a clean process:

```powershell
.venv\Scripts\python.exe -m pantograph.delivery examples\74942-inclusion-transitivity.json
```

The one-premise-missing control omits `hAB`; Lean reports
`Unknown identifier hAB` and the receipt is not independently consumable:

```powershell
.venv\Scripts\python.exe -m pantograph.delivery examples\74942-inclusion-transitivity.json --context --omit hAB
```

### Contributing

Execute unit tests with

```sh
uv run pytest
```

## Reference

[Paper Link](https://arxiv.org/abs/2410.16429)

```bib
@misc{pantograph,
      title={Pantograph: A Machine-to-Machine Interaction Interface for Advanced Theorem Proving, High Level Reasoning, and Data Extraction in Lean 4},
      author={Leni Aniva and Chuyue Sun and Brando Miranda and Clark Barrett and Sanmi Koyejo},
      year={2024},
      eprint={2410.16429},
      archivePrefix={arXiv},
      primaryClass={cs.LO},
      url={https://arxiv.org/abs/2410.16429},
}
```
