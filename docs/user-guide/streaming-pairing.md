# Streaming Pairing

LeanInteract includes a small, dependency-free module for reconciling two
measurement streams that arrive in **successive batches**. It is useful whenever
you run a sequence of Lean commands where two sides (for example, goals and
proofs, or inputs and expected outputs) are produced by different sources and
can arrive out of step with each other.

The pairing itself lives in Python and is exposed as
[`StreamPairer`](../api/pairing.md#lean_interact.pairing.StreamPairer). The
matching rules are also stated and proved once in
`src/lean_interact/lean/Streaming.lean`, so a later Lean declaration can depend
on the general statement instead of re-deriving it for one concrete pair of
lists.

## Why per-batch zipping is wrong

Items are paired **by arrival position**: the `k`-th left item pairs with the
`k`-th right item. When one side runs out first, the items left on the other
side stay *waiting* and must be consumed by a later batch that supplies the
missing side.

If instead you zip each batch on its own and concatenate the results, a right
item that arrives in the next batch is consumed by a **fresh** left item from
that batch, not by the left item that has been waiting. The total number of
pairs can look exactly right while the actual correspondence is wrong:

```python
from lean_interact import StreamPairer, pair_all

# Batch 1: two left items, one right item.
# Batch 2 (later): one more left item and one more right item.
naive = pair_all([1, 2], [7]).pairs + pair_all([9], [8]).pairs
print([(p.left, p.right) for p in naive])
# [(1, 7), (9, 8)]  <- 8 was matched with the new 9, not the waiting 2

pairer = StreamPairer()
pairer.add_batch([1, 2], [7])
pairer.add_batch([9], [8])
print([(p.left, p.right) for p in pairer.report.pairs])
# [(1, 7), (2, 8)]  <- 8 completes the waiting 2
```

## Knowing which side remains, and where

A count of leftover items is not enough to describe the remaining work. The
report always tells you **which side** is short, **how many** items wait there,
and **where** they sit in the original stream:

```python
pairer = StreamPairer()
pairer.add_batch([1, 2], [7])
report = pairer.report

print(report.remaining_side)      # 'left'
print(report.remaining_count)     # 1
print(report.left.items)          # (2,)
print(report.left.start_index)    # 1   <- original position of the first waiting item
```

[`StreamResidual`](../api/pairing.md#lean_interact.pairing.StreamResidual)
also exposes `end_index` and `positional()`, which pairs each waiting item with
its original position. Because the waiting items are always a contiguous suffix
of the arrivals on their side, a single `start_index` locates the whole range.

## Boundary cases

Each of these has its own conclusion and is covered by tests:

| Situation | Result |
| --- | --- |
| One side empty on the first batch | No pairs form; every item on the other side waits, from position `0`. |
| Both sides equal length | No residual on either side. |
| Right tail arrives later | The later right items complete the waiting left items, in order. |
| Left tail arrives later | Symmetric. |
| Duplicate values at different positions | Kept distinct through their original indices. |

```python
pair_all([], [7, 8]).right        # StreamResidual('right', (7, 8), 0)
pair_all([1, 2], [7, 8]).remaining is None   # True
pair_all(["x", "x", "x"], ["x", "x"]).left   # StreamResidual('left', ('x',), 2)
```

## Any number of batches

`run_batches` reconciles a sequence of `(left_batch, right_batch)` pairs. For
**any** number of batches and **any** way of splitting the streams, the
confirmed pairs and both residuals are identical to reconciling the whole
arrival order at once:

```python
from lean_interact import pair_all, run_batches

left, right = [1, 2, 3, 4], [7, 8, 9]
whole = pair_all(left, right)
split = run_batches([(left[:2], right[:1]), (left[2:], right[1:])])

assert whole.pairs == split.pairs
assert whole.left == split.left
assert whole.right == split.right
```

## Re-querying and failure isolation

Reading `report` never changes the retained state, so re-querying an
already-closed batch returns the same pairs and residual. The pairer only ever
looks at what has actually arrived; a failed or incomplete reconciliation does
not discard pairs or waiting items that were already confirmed.

## Lean counterpart

`src/lean_interact/lean/Streaming.lean` contains the same rules as reusable
theorems, proved for arbitrary — possibly unequal — lengths. The key
declarations are:

- `pairAll_residual_left` / `pairAll_residual_right`: which side remains, and
  that it is exactly the suffix past the other side's length.
- `pairAll_append` / `runBatches_spec`: composition across any batch boundary.
- `residuals_nil_of_length_eq`, `empty_left`, `empty_right`,
  `residual_left_advance`: the boundary cases above.
- `per_batch_zip_differs`: a machine-checked proof that the naive per-batch zip
  gives a different answer.

A downstream declaration can use these directly, without the two concrete lists
having to share a length:

```lean
open LeanInteract.Pairing
theorem downstream (L R : List Nat) :
    (pairAll (idxFrom 0 L) (idxFrom 0 R)).snd.fst
      = (idxFrom 0 L).drop (idxFrom 0 R).length :=
  pairAll_residual_left _ _
```
