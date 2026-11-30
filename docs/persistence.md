(persistence)=
# Persistence and snapshots

A state machine can be paused in one process and resumed in another — for example a worker
that is shut down mid-approval and restarted on a different host. The
{meth}`~statemachine.StateChart.snapshot` / {meth}`~statemachine.StateChart.restore` API stores
a **portable, JSON-safe** image of the running configuration together with the history needed
to re-enter compound states, without ever replaying an action that already happened.

## What a snapshot contains

A {class}`~statemachine.persistence.Snapshot` holds only plain data:

- ``configuration``: the value of every currently active (atomic) state, in document order.
- ``history``: the values remembered by every history pseudo-state, keyed by its ``id``.
- ``state_field`` and ``machine``: the model field name and the machine class, for diagnostics.

It deliberately contains **no runtime object** — no engine, event queue, lock, callback,
listener, or invocation — so ``json.dumps`` (or any other transport) can carry it across
processes.

## Save and resume without replaying actions

```py
>>> import json
>>> from statemachine import State, StateChart, HistoryState

>>> class Approval(StateChart):
...     triage = State(initial=True)
...     class review(State.Compound):
...         first_check = State(initial=True)
...         second_check = State()
...         h = HistoryState(type="deep")
...         advance = first_check.to(second_check)
...     submit = triage.to(review)
...     pause = review.to(triage)
...     resume = triage.to(review.h)

>>> sm = Approval()
>>> sm.send("submit")          # enter review at first_check
>>> sm.send("advance")         # move to second_check
>>> sm.send("pause")           # leave review; deep history remembers second_check
>>> payload = json.loads(json.dumps(sm.snapshot().to_dict()))
>>> payload["configuration"]
['triage']
>>> payload["history"]
{'h': ['second_check']}

```

A new process rebuilds the machine straight into the recorded configuration. No entry, exit or
transition callback runs while loading; the actions only run again for the events you send
afterwards.

```py
>>> restored = Approval.restore(payload)
>>> sorted(restored.configuration_values)
['triage']
>>> restored.send("resume")
>>> sorted(restored.configuration_values)
['review', 'second_check']

```

## Machines that never used history

A machine that never entered a history-bearing compound simply records an empty ``history``
mapping, and a freshly constructed machine still starts from its declared initial state. The
flat, history-free machines keep their ordinary scalar state value:

```py
>>> from statemachine import StateMachine

>>> class Flat(StateMachine):
...     draft = State(initial=True)
...     published = State(final=True)
...     publish = draft.to(published)

>>> flat = Flat()
>>> flat.snapshot().to_dict()["history"]
{}
>>> Flat().current_state_value
'draft'

```

## Upgrading the graph: unknown history paths

State values are stable identifiers. If you load a snapshot into a graph that no longer
defines a state the snapshot explicitly recorded, the library refuses to silently replace it
with the new graph's default. It raises {class}`~statemachine.exceptions.InvalidSnapshot`
naming the exact history pseudo-state and value that are missing:

```py
>>> class ApprovalV2(StateChart):
...     triage = State(initial=True)
...     class review(State.Compound):
...         first_check = State(initial=True)
...         second_check = State()
...         advance = first_check.to(second_check)
...     submit = triage.to(review)
...     pause = review.to(triage)
...     enter = triage.to(review)

>>> ApprovalV2.restore(payload)
Traceback (most recent call last):
...
statemachine.exceptions.InvalidSnapshot: Snapshot history references path(s) removed from ApprovalV2: h -> ['second_check']...

```

The original payload is left untouched. When the removal is intentional, opt in explicitly
with ``strict_history=False``; the still-valid active configuration is kept and only the stale
history is dropped:

```py
>>> migrated = ApprovalV2.restore(payload, strict_history=False)
>>> sorted(migrated.configuration_values)
['triage']
>>> migrated.history_values
{}

```

Unknown **active** state values are always rejected, even in compatibility mode — only
recorded history can be explicitly discarded.

## Parallel regions

Each region keeps its own history entry, and an in-flight parallel configuration round-trips
as an ordered list of atomic leaf values, so the two regions resume independently. On load the
compound and parallel ancestors are re-derived from those leaves, meaning the restored
machine's ``configuration`` is the same full set a running machine holds.

## Pickle and deepcopy still work

The legacy ``pickle`` and ``copy.deepcopy`` entry points (and the plain ``state`` value used by
history-free machines) continue to behave exactly as before; snapshots are an additional,
transport-oriented API rather than a replacement.
