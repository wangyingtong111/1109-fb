# Mirror-tree reads

A binary tree stores sample values at its leaves; a route is a list of
left/right directions followed from the root. Mirroring the tree swaps every
node, so reading the mirrored tree along route `p` is exactly reading the
original tree along the direction-reversed route.

The classic mistake is to return a bare value from reads: a route that falls
off the tree is then reported as `0`, which is indistinguishable from a real
leaf holding `0`, and a naive equality check accepts the wrong branch. Both
the Coq model and the Python replay use an option-shaped result instead:

* a legal read of a zero sample is `Some 0` — a sample that exists;
* a route that stops at a node or continues past a leaf is `None`.

## Layout

* `coq/MirrorRead.v` — definitions, the general theorem, and exercises.
  Compile with `coqc MirrorRead.v`.
* `mirror_tree/` — Python package with the same semantics plus lazy replay,
  candidate checks, and divergence diagnosis.
* `tests/test_mirror_tree.py` — 14 `unittest` cases.
* `demo.py` — runnable walkthrough.

## Coq contents

`mirror_read` is proved for *every* finite tree and *every* route:

```coq
Theorem mirror_read :
  forall A (t : tree A) (p : route),
    lookup (mirror t) p = lookup t (reverse_route p).
```

Because the statement is not restricted to valid routes, `None` on one side
must correspond to `None` on the other; a fabricated zero cannot satisfy it.
Supporting results:

* `mirror_involutive`, `mirror_read_back` — symmetry of the correspondence;
* `lookup_some_iff_reachable` — `Some v` iff a leaf actually holds `v`;
* `diagnose_lookup` — the divergence locator agrees with `lookup`;
* four `exercise_*` lemmas (left as `Admitted`, with hints) isolate the empty
  route, stopping exactly at a leaf, continuing past a leaf, and the
  one-leaf tree.

## Python replay

`replay(tree, route, target=...)` is a generator that yields one `Step` per
edge actually visited, recording the depth, current branch, subtree, and the
target it belongs to. Evidence therefore grows linearly with the visited
route: walking a deep route never expands reachable or unreachable sibling
routes. `replay_collected` bundles the steps with the final result, and
`render()` prints a branch/target trace.

`check_correspondence([Candidate(...)])` checks each observation against both
its expected read and its mirrored counterpart at the reversed route. It
returns one failure string per unclosed candidate, so a confirmed legal
target still passes while other candidates are never shown as passing.

`diagnose(tree, route)` reports the first divergence as `found`,
`past_leaf` (with the leaf value and depth), or `fell_off_node` (with depth),
covering routes that swap only some directions.

## Running

```sh
# Coq
(cd coq && coqc MirrorRead.v)

# Python
python tests/test_mirror_tree.py
python demo.py
```
