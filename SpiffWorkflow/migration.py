# This file is part of SpiffWorkflow.
#
# SpiffWorkflow is free software; you can redistribute it and/or
# modify it under the terms of the GNU Lesser General Public
# License as published by the Free Software Foundation; either
# version 3.0 of the License, or (at your option) any later version.
#
# SpiffWorkflow is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
# Lesser General Public License for more details.

import time
from dataclasses import dataclass, field

from .exceptions import WorkflowException
from .task import Task
from .util.task import TaskState


class MigrationStatus:
    """The outcome of attempting to map a running workflow onto a new spec.

    A migration is only applied when every open task can be matched to exactly
    one task spec in the new specification.  The non-migrated statuses are
    deliberately explicit so that a caller can explain to an operator why the
    instance was left on its original definition.
    """

    # Every open task was matched to exactly one new spec; the migration ran.
    COMPLETE = 'complete'
    # One or more open tasks matched more than one task spec in the new spec.
    AMBIGUOUS = 'ambiguous'
    # One or more open tasks had no plausible successor in the new spec.
    NO_SUCCESSOR = 'no_successor'
    # The migration was evaluated but not applied; the instance is unchanged.
    NOT_MIGRATED = 'not_migrated'


@dataclass
class TaskMigrationResult:
    """Describes how a single open task was (or was not) migrated.

    Attributes:
        task_id: the stable id of the open task (it is preserved by a migration)
        old_spec_name: the task spec the task referenced before migration
        new_spec_name: the uniquely matched task spec in the new definition,
            or None when the task could not be mapped
        candidates: every new task spec considered when the match was not unique
        status: one of the values in `MigrationStatus`
        reason: a human readable explanation of the result
    """

    task_id: object
    old_spec_name: str
    new_spec_name: object = None
    candidates: list = field(default_factory=list)
    status: str = MigrationStatus.NOT_MIGRATED
    reason: str = ''

    def as_dict(self) -> dict:
        return {
            'task_id': str(self.task_id),
            'old_spec_name': self.old_spec_name,
            'new_spec_name': self.new_spec_name,
            'candidates': list(self.candidates),
            'status': self.status,
            'reason': self.reason,
        }


@dataclass
class MigrationResult:
    """The overall result of a migration attempt.

    Attributes:
        status: one of the values in `MigrationStatus`
        applied: whether the workflow was actually moved onto the new spec
        task_results: a `TaskMigrationResult` for every open task
        reason: a human readable summary of the overall outcome
        mapping: the resolved mapping of old spec names to new spec names
    """

    status: str = MigrationStatus.NOT_MIGRATED
    applied: bool = False
    task_results: list = field(default_factory=list)
    reason: str = ''
    mapping: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            'status': self.status,
            'applied': self.applied,
            'reason': self.reason,
            'mapping': dict(self.mapping),
            'task_results': [result.as_dict() for result in self.task_results],
        }


class TaskMigration:
    """An opt-in mapping of a running workflow instance onto a new spec.

    A migration never guesses destructively.  Each open (not yet finished) task
    in the saved instance is matched to a task spec in the new definition using:

    1. an explicit entry in ``mapping`` (``{old_spec_name: new_spec_name}``),
    2. a task spec in the new definition that still carries the same name, or
    3. a structural heuristic - the outputs of the new version of each already
       completed predecessor.

    If a task matches zero or several new specs it is left untouched and the
    whole migration is reported as not applied, so the instance continues to run
    exactly as defined by its original spec.
    """

    def __init__(self, new_spec, mapping=None):
        """
        Args:
            new_spec (`WorkflowSpec`): the upgraded definition to move to
            mapping (dict(str, str)): explicit old spec name -> new spec name
        """
        self.new_spec = new_spec
        self.mapping = dict(mapping or {})
        for old_name, new_name in self.mapping.items():
            if new_spec.get_task_spec_from_name(new_name) is None:
                raise WorkflowException(
                    f"Migration target '{new_name}' (for '{old_name}') does not exist in the new spec"
                )

    def migrate(self, workflow, dry_run=False):
        """Move a running workflow onto the new spec when the mapping is unique.

        Args:
            workflow (`Workflow`): the saved, still running instance
            dry_run (bool): evaluate and report the migration without changing
                the workflow when True

        Returns:
            `MigrationResult`: an auditable, machine and human readable result
        """
        result = self._plan(workflow)
        if result.applied and not dry_run:
            self._apply(workflow, result)
        return result

    def _plan(self, workflow):
        result = MigrationResult()
        open_tasks = workflow.get_tasks(state=TaskState.NOT_FINISHED_MASK)
        resolved = {}
        # Spec names already claimed by an earlier resolution, so that two open
        # tasks cannot silently collapse onto the same new task spec.
        claimed = set()
        for task in open_tasks:
            task_result = self._resolve_task(task, claimed)
            result.task_results.append(task_result)
            if task_result.status != MigrationStatus.COMPLETE:
                result.status = task_result.status
                result.reason = task_result.reason
                return result
            resolved[task_result.old_spec_name] = task_result.new_spec_name
            claimed.add(task_result.new_spec_name)

        if not open_tasks:
            result.status = MigrationStatus.NO_SUCCESSOR
            result.reason = 'The workflow has no open tasks to migrate'
            return result

        result.mapping = resolved
        result.status = MigrationStatus.COMPLETE
        result.applied = True
        result.reason = 'All open tasks were matched to a unique new task spec'
        return result

    def _resolve_task(self, task, claimed):
        old_name = task.task_spec.name
        result = TaskMigrationResult(task_id=task.id, old_spec_name=old_name)

        if old_name in self.mapping:
            new_name = self.mapping[old_name]
            result.new_spec_name = new_name
            result.candidates = [new_name]
            result.status = MigrationStatus.COMPLETE
            result.reason = f"Explicitly mapped from '{old_name}' to '{new_name}'"
            return result

        # Heuristic matches may not claim a spec already reserved by another
        # open task (or by an explicit mapping processed earlier).
        candidates = [
            name for name in self._candidate_spec_names(task)
            if name not in claimed and name not in self.mapping.values()
        ]
        result.candidates = candidates
        if len(candidates) == 1:
            result.new_spec_name = candidates[0]
            result.status = MigrationStatus.COMPLETE
            if candidates[0] == old_name:
                result.reason = f"Matched new spec retaining the name '{old_name}'"
            else:
                result.reason = (
                    f"Uniquely inferred successor '{candidates[0]}' for '{old_name}' "
                    "from its completed predecessors"
                )
            return result

        if len(candidates) == 0:
            result.status = MigrationStatus.NO_SUCCESSOR
            result.reason = (
                f"No successor for '{old_name}' could be found in the new spec; "
                "provide an explicit mapping or leave the instance un-migrated"
            )
        else:
            result.status = MigrationStatus.AMBIGUOUS
            result.reason = (
                f"'{old_name}' matched more than one new task spec {candidates}; "
                "an explicit mapping is required to disambiguate it"
            )
        return result

    def _candidate_spec_names(self, task):
        """Return the distinct new spec names a task could plausibly become."""
        candidates = []

        # A spec that kept its name is the strongest non-explicit signal.
        if self.new_spec.get_task_spec_from_name(task.task_spec.name) is not None:
            candidates.append(task.task_spec.name)

        # Otherwise follow the task's immediate predecessor into the new
        # definition.  Only the direct predecessor defines this task's
        # position; walking every ancestor would pull in unrelated branches.
        parent = task.parent
        if parent is not None and parent.has_state(TaskState.FINISHED_MASK):
            parent_spec = self.new_spec.get_task_spec_from_name(parent.task_spec.name)
            if parent_spec is not None:
                for output in parent_spec.outputs:
                    if output.name not in candidates:
                        candidates.append(output.name)
        return candidates

    def _apply(self, workflow, result):
        open_tasks = workflow.get_tasks(state=TaskState.NOT_FINISHED_MASK)
        open_by_id = {task.id: task for task in open_tasks}
        task_by_id = {task.id: task for task in workflow.get_tasks()}

        # Repoint every open task at its new spec while keeping its id and data.
        for task_result in result.task_results:
            task = open_by_id[task_result.task_id]
            new_spec = self.new_spec.get_task_spec_from_name(task_result.new_spec_name)
            self._record_task_migration(task, task_result)
            task.task_spec = new_spec

        # Rebuild the predicted subtrees of the open "frontier" tasks - those
        # whose parent is already finished (or absent).  Their open descendants
        # were repointed above and are dropped here before re-prediction.
        frontiers = [
            task for task in open_tasks
            if task.parent is None or task.parent.has_state(TaskState.FINISHED_MASK)
        ]
        for frontier in frontiers:
            frontier._drop_children(force=True)
            frontier.task_spec._predict(frontier, mask=TaskState.NOT_FINISHED_MASK)

        self._swap_spec(workflow, task_by_id, result)

    def _swap_spec(self, workflow, task_by_id, result):
        old_spec = workflow.spec
        workflow.spec = self.new_spec

        # Finished tasks keep the spec object they actually ran so their
        # completion history and business data remain queryable.
        for task in task_by_id.values():
            if task.has_state(TaskState.FINISHED_MASK):
                task.task_spec = self._retain_old_spec(old_spec, task)

        # Let old clients look up renamed work by the name they still hold.
        for old_name, new_name in result.mapping.items():
            if old_name != new_name:
                workflow.task_spec_aliases[old_name] = new_name

        entry = {
            'timestamp': time.time(),
            'old_spec_name': old_spec.name,
            'new_spec_name': self.new_spec.name,
            'status': MigrationStatus.COMPLETE,
            'mapping': dict(result.mapping),
            'tasks': [task_result.as_dict() for task_result in result.task_results],
        }
        workflow.migration_journal.append(entry)
        workflow.migration = entry

    def _retain_old_spec(self, old_spec, task):
        retained = old_spec.get_task_spec_from_name(task.task_spec.name)
        return retained if retained is not None else task.task_spec

    def _record_task_migration(self, task, task_result):
        task._set_internal_data(
            migration={
                'old_spec_name': task_result.old_spec_name,
                'new_spec_name': task_result.new_spec_name,
                'reason': task_result.reason,
            }
        )
