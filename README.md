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

### Verified goal recovery

`pantograph/recovery.py` adds immutable named archives for Pantograph goal
states.  Each new record stores the native goal pickle plus a sidecar with the
original obligation, toolchain metadata, declaration-level dependency
fingerprints, and a shared source-file cache.  Restoration returns explicit
`verified`, `unverified`, `mismatch`, `not_found`, or `error` states; a raw
legacy `goal.save` file can still be opened in restricted mode and is reported
as `unverified`.

Run the ordered-list acceptance walkthrough and its regression tests with:

```sh
python examples/ordered_recovery_demo.py
python -m pytest -q pantograph/test_recovery.py
```

The walkthrough covers two archives under one name, an unrelated source
addition, a change to a participating `OrderedTable.Sorted` definition, legacy
record reading, and parallel recovery of two named goals in separate REPL
processes.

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
