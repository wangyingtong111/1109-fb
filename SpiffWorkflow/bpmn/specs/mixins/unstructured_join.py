# Copyright (C) 2012 Matthew Hampton, 2023 Sartography
#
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
#
# You should have received a copy of the GNU Lesser General Public
# License along with this library; if not, write to the Free Software
# Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA
# 02110-1301  USA
from copy import deepcopy

from SpiffWorkflow.util.business_merge import (
    DEFAULT_BASE_SOURCE,
    DEFAULT_BUSINESS_KEY,
    DEFAULT_CONFLICTS_KEY,
    DEFAULT_SOURCES_KEY,
    BusinessIdMerge,
    BusinessMergeState,
)
from SpiffWorkflow.util.deep_merge import DeepMerge
from SpiffWorkflow.util.task import TaskState
from SpiffWorkflow.specs.Join import Join


class UnstructuredJoin(Join):
    """
    A helper subclass of Join that makes it work in a slightly friendlier way
    for the BPMN style threading
    """

    def __init__(
        self,
        wf_spec,
        name,
        *,
        merge_strategy=None,
        merge_key=None,
        merge_collection=None,
        merge_order=None,
        merge_sources_key=None,
        merge_conflicts_key=None,
        merge_conflict_mode=None,
        merge_base_source=None,
        **kwargs,
    ):
        super().__init__(wf_spec, name, **kwargs)
        self.merge_strategy = merge_strategy
        self.merge_key = merge_key
        self.merge_collection = merge_collection
        self.merge_order = merge_order
        self.merge_sources_key = merge_sources_key
        self.merge_conflicts_key = merge_conflicts_key
        self.merge_conflict_mode = merge_conflict_mode
        self.merge_base_source = merge_base_source

    def _business_merge_options(self):
        """Return normalized opt-in options, or None for the legacy merge."""

        def pop_option(options, *names):
            for name in names:
                if name in options and options[name] is not None:
                    return options.pop(name)
            for name in names:
                options.pop(name, None)
            return None

        strategy = self.merge_strategy or getattr(self._wf_spec, 'merge_strategy', None)
        if strategy is None or strategy is False:
            return None
        if isinstance(strategy, str) and strategy.lower() in ('', 'default', 'deep', 'legacy'):
            return None

        options = {}
        if isinstance(strategy, dict):
            options.update(strategy)
            strategy_type = (
                pop_option(options, 'strategy', 'type', 'mode')
                or 'business_id'
            )
            if isinstance(strategy_type, str) and strategy_type.lower() in ('default', 'deep', 'legacy'):
                return None
        elif isinstance(strategy, BusinessIdMerge):
            options.update(strategy.options)
            options.setdefault('key', strategy.key)
            strategy_type = 'business_id'
        elif isinstance(strategy, str):
            strategy_type = strategy
        elif isinstance(strategy, bool) and strategy:
            strategy_type = 'business_id'
        else:
            raise ValueError(f'Unsupported parallel merge strategy: {strategy!r}')

        normalized = ''.join(character for character in str(strategy_type).lower() if character.isalnum())
        if normalized not in ('business', 'businessid', 'businesskey', 'bybusinessid'):
            raise ValueError(f'Unsupported parallel merge strategy: {strategy_type!r}')

        options['key'] = (
            pop_option(options, 'key', 'business_key', 'businessKey', 'business_id', 'businessId', 'mergeKey')
            or self.merge_key
            or DEFAULT_BUSINESS_KEY
        )
        options['collection'] = (
            pop_option(options, 'collection', 'data', 'field', 'variable', 'mergeCollection', 'mergeData')
            or self.merge_collection
        )
        options['source_order'] = (
            pop_option(options, 'order', 'source_order', 'sourceOrder', 'branchOrder', 'mergeOrder')
            or self.merge_order
        )
        if isinstance(options['source_order'], str):
            options['source_order'] = [
                source.strip() for source in options['source_order'].split(',') if source.strip()
            ]
        options['sources_key'] = (
            pop_option(options, 'sources_key', 'sourcesKey', 'sources', 'mergeSourcesKey')
            or self.merge_sources_key
            or DEFAULT_SOURCES_KEY
        )
        options['base_source'] = (
            pop_option(options, 'base_source', 'baseSource')
            or self.merge_base_source
            or DEFAULT_BASE_SOURCE
        )
        options['conflict_mode'] = (
            pop_option(options, 'conflict_mode', 'conflictMode', 'conflict', 'mergeConflictMode')
            or self.merge_conflict_mode
            or 'record'
        )
        options['conflicts_key'] = (
            pop_option(options, 'conflicts_key', 'conflictsKey')
            or self.merge_conflicts_key
            or DEFAULT_CONFLICTS_KEY
        )
        return options

    def _business_merge_branches(self, my_task):
        """Return branch endpoints in business-defined order."""

        other_tasks = filter(
            lambda t: t.task_spec == self and t.has_state(TaskState.FINISHED_MASK)
            and not my_task.is_descendant_of(t),
            my_task.workflow.tasks.values(),
        )
        endpoints = []
        if my_task.parent is not None and my_task.parent.has_state(TaskState.COMPLETED):
            endpoints.append(my_task.parent)
        for task in other_tasks:
            if task.parent is None or not task.parent.has_state(TaskState.COMPLETED):
                continue
            if task.parent not in endpoints:
                endpoints.append(task.parent)

        common = self._common_ancestor(endpoints)
        output_order = {}
        if common is not None:
            for index, spec in enumerate(common.task_spec.outputs):
                output_order[spec.name] = index

        ordered = []
        for endpoint in endpoints:
            branch = endpoint
            while common is not None and branch.parent is not None and branch.parent != common:
                branch = branch.parent
            branch_spec = branch.task_spec
            source = getattr(branch_spec, 'bpmn_id', None) or branch_spec.name
            ordered.append({
                'source': source,
                'endpoint': endpoint,
                'branch': branch,
                'order': output_order.get(branch_spec.name, len(output_order)),
            })

        configured_order = self._business_merge_options()['source_order']
        if configured_order:
            configured_order = [str(source) for source in configured_order]
            ordered.sort(
                key=lambda entry: (
                    configured_order.index(entry['source'])
                    if entry['source'] in configured_order
                    else len(configured_order),
                    entry['order'],
                )
            )
        else:
            ordered.sort(key=lambda entry: entry['order'])
        return ordered, common

    @staticmethod
    def _common_ancestor(tasks):
        if not tasks:
            return None
        paths = []
        for task in tasks:
            path = []
            current = task
            while current is not None:
                path.append(current)
                current = current.parent
            paths.append(path)
        for candidate in paths[0]:
            if all(candidate in path for path in paths[1:]):
                return candidate
        return None

    def _business_merge_collections(self, base_data, branch_data):
        configured = self._business_merge_options()['collection']
        if configured:
            if isinstance(configured, str):
                return [configured]
            return list(configured)

        candidates = set()
        key = self._business_merge_options()['key']
        for data in [base_data] + branch_data:
            for name, value in data.items():
                if name == DEFAULT_CONFLICTS_KEY:
                    continue
                if (
                    isinstance(value, (list, tuple))
                    and any(isinstance(item, dict) for item in value)
                    and all(isinstance(item, dict) and key in item for item in value)
                ):
                    candidates.add(name)
        return sorted(candidates)

    @staticmethod
    def _branch_contribution_data(data, collections, conflicts_key):
        contribution = deepcopy(data)
        for name in collections:
            contribution.pop(name, None)
        contribution.pop(conflicts_key, None)
        return contribution

    def _run_business_merge(self, my_task):
        options = self._business_merge_options()
        entries, common = self._business_merge_branches(my_task)
        base_task = common or my_task.workflow.task_tree
        base_data = deepcopy(base_task.data)
        branch_data = [entry['endpoint'].data for entry in entries]
        collections = self._business_merge_collections(base_data, branch_data)
        conflicts_key = options['conflicts_key']

        sources = [entry['source'] for entry in entries]
        merged_data = deepcopy(base_data)
        for entry in entries:
            DeepMerge.merge(
                merged_data,
                self._branch_contribution_data(entry['endpoint'].data, collections, conflicts_key),
            )
        merged_data.pop(conflicts_key, None)

        states = {}
        conflicts = []
        for collection in collections:
            state = BusinessMergeState(
                base_data.get(collection),
                key=options['key'],
                source_order=sources,
                sources_key=options['sources_key'],
                base_source=options['base_source'],
                conflict_mode=options['conflict_mode'],
            )
            for entry in entries:
                state.submit(entry['source'], entry['endpoint'].data.get(collection))
            merged_data[collection] = state.result
            states[collection] = state.as_dict()
            for conflict in state.conflicts:
                conflict['collection'] = collection
                conflicts.append(conflict)

        merged_data[conflicts_key] = conflicts
        my_task.data = merged_data
        my_task.internal_data['business_merge'] = {
            'collections': states,
            'sources': sources,
            'branch_ids': [str(entry['endpoint'].id) for entry in entries],
        }
        return True

    def _update_hook(self, my_task):

        may_fire = self._check_threshold_unstructured(my_task)
        other_tasks = [t for t in my_task.workflow.tasks.values()
                if t.task_spec == self and t != my_task and t.state is TaskState.WAITING]
        for task in other_tasks:
            # By cancelling other waiting tasks immediately, we can prevent them from being updated repeeatedly and pointlessly
            task.cancel()
        if not may_fire:
            # Only the most recent instance of the spec needs to wait.
            my_task._set_state(TaskState.WAITING)
        else:
            # Only copy the data to the task that will proceed
            my_task._inherit_data()
        return may_fire

    def _run_hook(self, my_task):
        if self._business_merge_options() is not None:
            other_tasks = filter(
                lambda t: t.task_spec == self and t.has_state(TaskState.FINISHED_MASK) and not my_task.is_descendant_of(t),
                my_task.workflow.tasks.values()
            )
            result = self._run_business_merge(my_task)
            for task in other_tasks:
                if task.parent is not None and task.has_state(TaskState.COMPLETED):
                    task._drop_children(force=True)
            return result

        other_tasks = filter(
            lambda t: t.task_spec == self and t.has_state(TaskState.FINISHED_MASK) and not my_task.is_descendant_of(t),
            my_task.workflow.tasks.values()
        )
        for task in sorted(other_tasks, key=lambda t: t.last_state_change):
            if task.parent is None:
                # `_drop_children` below removes tasks from `workflow.tasks`, and `Task.parent` is a
                # lookup in that dict, so an earlier pass through this loop can detach an entry that
                # this snapshot still holds.  There is nothing left to inherit from it.
                continue

            # By inheriting directly from parent tasks, we can avoid copying previouly merged data

            DeepMerge.merge(my_task.data, task.parent.data)
            # This condition only applies when a workflow is reset inside a parallel branch.
            # If reset to a branch that was originally cancelled, all the descendants of the previously completed branch will still
            # appear in the tree, potentially corrupting the structure and data.
            if task.has_state(TaskState.COMPLETED):
                task._drop_children(force=True)

        # My task is not finished, so won't be included above.
        my_task._inherit_data()
        return True
