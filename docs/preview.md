# Previewing transitions

Use `preview()` to explain what an event would do without sending it. The preview
reuses the machine's transition selection, conflict resolution, exit-set and entry-set
rules against a private copy of the active configuration. The real configuration,
history, event queues and model are left untouched.

Only guard outcomes are evaluated, and only from the values you supply. Callback
bodies, actions, invocations, persistence and external reads are never executed.

```py
>>> from statemachine import State, StateChart

>>> class Approval(StateChart):
...     materials = State("材料待看", initial=True)
...     review = State("复核")
...     completed = State("已完结", final=True)
...
...     submit = materials.to(review, cond="materials_ok")
...     review.to(completed, cond="all_ok")
...
...     def materials_ok(self):
...         return self.model.materials_ok
...
...     def all_ok(self):
...         return self.model.all_ok

>>> sm = Approval()

>>> plan = sm.preview(
...     "submit",
...     conditions={"materials_ok": True, "all_ok": True},
... )

>>> [step.event for step in plan.steps]
['submit', None]

>>> plan.entered
['review', 'completed']

>>> "materials" in sm.configuration_values
True

```

The second step has no event: it is the eventless transition that the engine would
take automatically after entering `review`.

If a guard value was not supplied, the preview stops where that judgement becomes
necessary and reports the name, transition and configuration it reached. The guard
callback is not called.

```py
>>> pending = sm.preview("submit", conditions={"materials_ok": True})

>>> pending.status
'pending'

>>> pending.pending[0].conditions
('all_ok',)

>>> pending.pending[0].would_continue_if
{'all_ok': True}

>>> pending.configuration_values
OrderedSet(['review'])

```

A condition such as `known_false and external_query` is resolved without asking for
`external_query`: the short-circuit is the same one the real guard would perform.

`preview_event()`, `simulate()`, `simulate_event()`, `dry_run()`, `explain()` and
`plan()` are aliases of `preview()`. They all take the same condition inputs and return
the same `PreviewResult`.
