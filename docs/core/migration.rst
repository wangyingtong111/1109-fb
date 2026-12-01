Migrating Running Workflows
===========================

When a process definition changes, workflow instances that were started against
the old definition still need to make progress.  SpiffWorkflow provides an
opt-in migration entry point, :class:`SpiffWorkflow.TaskMigration`, that moves a
running instance onto a new :class:`~SpiffWorkflow.specs.WorkflowSpec` without
discarding its history, data or task identities.

Migration is never performed implicitly.  Simply reading or deserializing a
saved instance and continuing to run it follows its original definition exactly
as before.

A typical change
----------------

Suppose the old definition is ``collect`` followed by a manual ``review`` step,
and the new definition renames ``review`` to ``inspect`` and adds a ``confirm``
step after it.

.. code-block:: python

    from SpiffWorkflow import Workflow, TaskMigration, TaskState

    # A saved instance that has completed 'collect' and sits on 'review'.
    workflow = Workflow(old_spec)
    workflow.run_all()
    workflow.run_task_from_id(workflow.get_next_task(spec_name='collect').id)
    review = workflow.get_next_task(spec_name='review')
    review_id = review.id

    # review -> inspect; unchanged steps are matched automatically.
    migration = TaskMigration(new_spec, mapping={'review': 'inspect'})
    result = migration.migrate(workflow)
    result.status        # 'complete'

After the migration the same task id now drives the ``inspect`` spec.  The
already completed ``collect`` task is not offered again, and completing
``inspect`` makes only the new ``confirm`` step available.

How open tasks are matched
--------------------------

Each open (not yet finished) task is resolved to a task spec in the new
definition using, in order:

1. an explicit entry in the ``mapping`` (``{old_spec_name: new_spec_name}``),
2. a new spec that still carries the same task spec name, or
3. a structural inference from the outputs of the task's completed predecessor.

Two open tasks can never be silently collapsed onto the same new spec.

If any open task matches zero new specs, or matches more than one, the migration
is **not applied**.  The returned result reports ``no_successor`` or
``ambiguous`` together with the candidate specs and an explanatory reason, and
the workflow continues to run on its original definition.  Passing
``dry_run=True`` evaluates a migration without changing the instance.

Backwards compatible task links
--------------------------------

Task ids are preserved, so a client holding an old task link can still submit
work by that id.  Renamed specs are also reachable through their old name:

.. code-block:: python

    # An older client still asks for 'review'.
    tasks = workflow.get_tasks_by_spec_name('review')
    tasks[0].task_spec.name      # 'inspect'
    workflow.run_task_from_id(review_id)

History, data and explainability
--------------------------------

Finished tasks keep the spec object they actually executed, so completed
records and their business data remain queryable.  Every migration is recorded
in a journal and on the affected tasks' internal data, which allows read-back
calls to explain both why a task is at its current node and where it came from:

.. code-block:: python

    workflow.explain_task(review_id)
    # {'task_spec': 'inspect', 'state': 'READY',
    #  'reason': 'All predecessors have completed and the task may now be run',
    #  'migration': {'old_spec_name': 'review', 'new_spec_name': 'inspect', ...}}

    workflow.get_migration_status()
    # {'migration': ..., 'journal': [...], 'aliases': {'review': 'inspect'}, ...}

Migration metadata is included in the dictionary and JSON serializers, so it
survives saving and restoring an instance.
