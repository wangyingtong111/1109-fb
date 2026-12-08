# Data Extraction: Declarations, Tactics, and InfoTrees

LeanInteract makes it easy to extract rich data from elaboration, including declarations, tactics, and detailed InfoTrees.

## Declarations

Set [`declarations`](../api/interface.md#lean_interact.interface.Command.declarations) to `True` to retrieve a list of [`DeclarationInfo`](../api/interface.md#lean_interact.interface.DeclarationInfo) for each declaration introduced in the Lean code.

```python exec="on" source="above" session="extraction" result="python"
from lean_interact import LeanServer, LeanREPLConfig, Command
from lean_interact.interface import CommandResponse

code = """
theorem ex (n : Nat) : n = 5 → n = 5 := by
  intro h; exact h
"""

server = LeanServer(LeanREPLConfig())
res = server.run(Command(cmd=code, declarations=True))
assert isinstance(res, CommandResponse)
for d in res.declarations:
    print(f"Full name: `{d.full_name}`")
    print(f"Kind: `{d.kind}`")
    print(f"Signature: `{d.signature}`")
    print(f"Value: `{d.value}`")
    print(f"Binders: `{d.binders}`")
```

For files:

```python
from lean_interact import FileCommand
res = server.run(FileCommand(path="myfile.lean", declarations=True))
```

Tip: See [`examples/extract_mathlib_decls.py`](https://github.com/augustepoiroux/LeanInteract/blob/main/examples/extract_mathlib_decls.py) for a scalable, per-file parallel extractor over Mathlib.

## Tactics

Use [`all_tactics`](../api/interface.md#lean_interact.interface.Command.all_tactics) to collect tactic applications with their goals and used constants.

```python exec="on" source="above" session="extraction" result="python"
resp = server.run(Command(cmd=code, all_tactics=True))
for t in resp.tactics:
    print(t.tactic, "::: used:", t.used_constants)
```

## InfoTrees

Request [`infotree`](../api/interface.md#lean_interact.interface.Command.infotree) to obtain structured elaboration information. Accepted values include `"full"`, `"tactics"`, `"original"`, and `"substantive"`. See [`InfoTreeOptions`](../api/interface.md#lean_interact.interface.InfoTreeOptions) for details.

```python exec="on" source="above" session="extraction" result="python"
from lean_interact.interface import InfoTree, InfoTreeOptions

res = server.run(Command(cmd=code, infotree=InfoTreeOptions.full))
trees: list[InfoTree] = res.infotree or []

# Example: iterate over all command-level nodes and print their kind
for tree in trees:
    for cmd_node in tree.commands():
        print(cmd_node.kind, cmd_node.node.stx)
```

## Root goals and messages

Set `root_goals=True` to retrieve initial goals for declarations (even if already proved).

```python exec="on" source="above" session="extraction" result="python"
print(server.run(Command(cmd=code, root_goals=True)))
```

## Gap localization

When a proof contains `sorry`, the REPL reports one entry per remaining proof obligation together with its source position. A position is not always unique: a combinator such as `<;>` or a macro expansion can open several goals at the same spot, and macro-generated goals may have no independently editable range of their own.

[`CommandResponse.locate_gap`](../api/interface.md#lean_interact.interface.CommandResponse.locate_gap) maps a gap position back to the declaration that actually owns it using the declaration ranges (request `declarations=True`). It returns one [`GapLocation`](../api/interface.md#lean_interact.interface.GapLocation) per obligation at that position, or an empty list for positions that do not produce an obligation (for example a comment). Non-unique positions return several locations flagged with `ambiguous=True` and distinguishable through their `goal` / `proof_state`.

```python
from lean_interact.interface import Pos

res = server.run(Command(cmd=code, declarations=True))
locations = res.locate_gap(Pos(line=2, column=4))
for loc in locations:
    print(loc.declaration, loc.ambiguous, loc.synthetic, loc.goal)
```

Pass `infotree="full"` to additionally mark macro-generated goals with `synthetic=True`. Use [`CommandResponse.gaps`](../api/interface.md#lean_interact.interface.CommandResponse.gaps) with a `region` to localize only the goals intersecting one range, which keeps region queries on large files cheaper than walking the whole info tree. The full message list (`get_warnings`, `get_errors`) is always retained unchanged.
