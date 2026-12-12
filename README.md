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

### Contributing

Execute unit tests with

```sh
uv run pytest
```

## Indexed Window Proof Ledger

`pantograph.window_ledger` adds bound records for nonnegative sum-zero windows,
signed cancellation windows, empty ranges, and missing observations. A verified
nonnegative window with total zero yields per-index zero facts while retaining
duplicate values at their original positions. Signed windows retain their real
local sum and the earliest member conflicting with an all-zero conclusion.

The reusable Lean 4 theorems live in `pantograph/lean/WindowLedger.lean`.
Python records can render those theorems as indexed declarations and verify
them with a fresh Lean process or through `Server`:

```python
from pantograph.window_ledger import WindowInput, WindowLedger

ledger = WindowLedger()
report = ledger.add(WindowInput.from_values("samples", [0, 0]))

from pantograph.server import Server

with Server(imports=["Init"], timeout=30) as server:
    server.install_window_ledger_spec()
    server.check_window_ledger_reports([report], install_spec=False)
```

The 200-input budget check and focused tests are available with:

```sh
python -m pantograph.window_ledger --count 200
python -m pytest pantograph/test_window_ledger.py -q
```

Plain `sum` usage is unchanged; the ledger is an additional provenance layer
rather than a replacement for list summation.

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
