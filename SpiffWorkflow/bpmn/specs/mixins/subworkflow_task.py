# Copyright (C) 2023 Sartography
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

from SpiffWorkflow.util.task import TaskState
from SpiffWorkflow.specs.base import TaskSpec
from SpiffWorkflow.bpmn.exceptions import WorkflowDataException, WorkflowTaskException
from SpiffWorkflow.bpmn.specs.data_mapping import (
    CLEAR,
    DELETE,
    DataInputMapping,
    DataOutputContract,
    DataOutputMapping,
    InputMapping,
    OutputContract,
    OutputMapping,
    apply_pending_outputs,
    evaluate_output_mappings,
    normalise_input_mappings,
    normalise_output_contract,
    serialise_audit,
)
from SpiffWorkflow.bpmn.specs.data_spec import TaskDataReference


class SubWorkflowTask(TaskSpec):

    """
    Task Spec for a bpmn node containing a subworkflow.
    """
    DATA_MAPPING_BASE = "data_mapping_base"
    DATA_MAPPING_INPUT = "data_mapping_input"
    DATA_MAPPING_REVIEW = "data_mapping_review"
    DATA_MAPPING_CONFLICTS = "data_mapping_conflicts"
    DATA_MAPPING_PENDING = "data_mapping_pending"

    def __init__(
        self,
        wf_spec,
        bpmn_id,
        subworkflow_spec,
        transaction=False,
        input_mappings=None,
        output_mappings=None,
        output_contract=None,
        data_input_mappings=None,
        data_output_mappings=None,
        input_map=None,
        output_map=None,
        default_conflict_policy="suspend",
        **kwargs,
    ):
        """
        Constructor.

        :param bpmn_wf_spec: the BpmnProcessSpec for the sub process.
        :param bpmn_wf_class: the BpmnWorkflow class to instantiate
        """
        super().__init__(wf_spec, bpmn_id, **kwargs)
        self.spec = subworkflow_spec
        self.transaction = transaction

        input_value = next(
            (value for value in (input_mappings, data_input_mappings, input_map) if value is not None),
            None,
        )
        self.input_mappings = None if input_value is None else normalise_input_mappings(input_value)

        output_value = next(
            (value for value in (output_contract, output_mappings, data_output_mappings, output_map) if value is not None),
            None,
        )
        if isinstance(output_value, DataOutputContract):
            self.output_mappings = output_value.mappings
            self.default_conflict_policy = output_value.default_conflict_policy
        else:
            mappings, policy = normalise_output_contract(output_value, default_conflict_policy)
            self.output_mappings = mappings
            self.default_conflict_policy = policy

    def _on_subworkflow_completed(self, subworkflow, my_task):
        has_conflicts = self.update_data(my_task, subworkflow)
        # I don't like manually moving back to ready, but don't want to run it
        # Ideally, update hook would create the subprocess and return True, _run would start the subprocess and 
        # return None (so that the state would transition to started), and the completed event for this task
        # could be used to run post-completed actions automatically.
        # However, until I align the events with state transitions, I don't want to encourage external use of
        # callback methods (though completed event is not going to change).
        if has_conflicts:
            my_task._set_state(TaskState.WAITING)
        else:
            my_task._set_state(TaskState.READY)

    def _update_hook(self, my_task):
        subprocess = my_task.workflow.top_workflow.subprocesses.get(my_task.id)
        if subprocess is None:
            super()._update_hook(my_task)
            self.start_workflow(my_task)
            my_task._set_state(TaskState.STARTED)
        else:
            if subprocess.completed and self.has_pending_conflicts(my_task):
                return False
            return subprocess.completed

    def _on_cancel(self, my_task):
        subworkflow = my_task.workflow.top_workflow.get_subprocess(my_task)
        if subworkflow is not None:
            subworkflow.cancel()

    def copy_data(self, my_task, subworkflow):
        start = subworkflow.get_next_task(spec_name='Start')
        start.set_data(**deepcopy(my_task.data))

    def update_data(self, my_task, subworkflow):
        if self.output_mappings is not None:
            return self._update_data_from_mappings(my_task, subworkflow)
        my_task.data = deepcopy(subworkflow.last_task.data)
        return False

    def get_missing_subworkflow_error(self, my_task):
        return f"The subprocess '{self.spec}' was not found."

    def start_workflow(self, my_task):
        if self.spec not in my_task.workflow.top_workflow.subprocess_specs:
            my_task.error()
            raise WorkflowTaskException(self.get_missing_subworkflow_error(my_task), task=my_task)
        base_data = deepcopy(my_task.data)
        subworkflow = my_task.workflow.top_workflow.create_subprocess(my_task, self.spec)
        subworkflow.completed_event.connect(self._on_subworkflow_completed, my_task)
        self.copy_data(my_task, subworkflow)
        start = subworkflow.get_next_task(spec_name='Start')
        start.run()
        # Keep what the subprocess started with: the tasks that follow share nested
        # values with the task they inherit from, and may change them in place.
        start.data = deepcopy(start.data)
        my_task._set_internal_data(**{
            self.DATA_MAPPING_BASE: base_data,
            self.DATA_MAPPING_INPUT: deepcopy(start.data),
        })

    def _get_subworkflow_output(self, subworkflow):
        end = subworkflow.get_next_task(subworkflow.task_tree, skip_subprocesses=True, spec_name='End')
        if end is not None:
            return deepcopy(end.data)
        return deepcopy(subworkflow.last_task.data)

    def _update_data_from_mappings(self, my_task, subworkflow, mappings=None, child_data=None):
        base_data = my_task._get_internal_data(self.DATA_MAPPING_BASE)
        if base_data is None:
            base_data = deepcopy(my_task.data)
        parent_data = deepcopy(my_task.data)
        if child_data is None:
            child_data = self._get_subworkflow_output(subworkflow)

        records, pending, conflicts = evaluate_output_mappings(
            self.output_mappings if mappings is None else mappings,
            base_data,
            parent_data,
            child_data,
            self.default_conflict_policy,
        )
        review = {
            "input": serialise_audit(my_task._get_internal_data(self.DATA_MAPPING_INPUT, {})),
            "base": serialise_audit(base_data),
            "parent": serialise_audit(parent_data),
            "output": serialise_audit(child_data),
            "mappings": serialise_audit(records),
            "pending": serialise_audit(pending),
            "conflicts": serialise_audit(conflicts),
            "removals": [],
            "null_removals": [],
        }
        review.update({
            "initial_input": review["input"],
            "parent_at_start": review["base"],
            "parent_at_completion": review["parent"],
            "child_output": review["output"],
            "mapped_sources": review["mappings"],
        })

        if conflicts:
            my_task._set_internal_data(**{
                self.DATA_MAPPING_REVIEW: review,
                self.DATA_MAPPING_CONFLICTS: serialise_audit(conflicts),
                self.DATA_MAPPING_PENDING: serialise_audit(pending),
            })
            return True

        removals = apply_pending_outputs(my_task.data, pending)
        review["removals"] = removals
        review["null_removals"] = removals
        review["result"] = serialise_audit(my_task.data)
        my_task._set_internal_data(**{
            self.DATA_MAPPING_REVIEW: review,
            self.DATA_MAPPING_CONFLICTS: {},
            self.DATA_MAPPING_PENDING: {},
        })
        return False

    def has_pending_conflicts(self, my_task):
        return bool(my_task._get_internal_data(self.DATA_MAPPING_CONFLICTS))

    def get_data_conflicts(self, my_task):
        """Return unresolved output conflicts, keyed by parent field."""

        return deepcopy(my_task._get_internal_data(self.DATA_MAPPING_CONFLICTS, {}))

    def get_pending_data(self, my_task):
        """Return outputs staged for the current call, including conflicts."""

        return deepcopy(my_task._get_internal_data(self.DATA_MAPPING_PENDING, {}))

    def get_data_review(self, my_task):
        """Return the input/output snapshots and mapping decisions for this call."""

        return deepcopy(my_task._get_internal_data(self.DATA_MAPPING_REVIEW, {}))

    get_output_conflicts = get_data_conflicts
    get_pending_outputs = get_pending_data
    get_output_review = get_data_review

    def get_mapped_input_data(self, my_task):
        """Return the data the called process saw when it started."""

        return deepcopy(my_task._get_internal_data(self.DATA_MAPPING_INPUT, {}))

    def replay_initial_data(self, my_task):
        """Return a copy of the called process's start data."""

        return self.get_mapped_input_data(my_task)

    get_subworkflow_input = get_mapped_input_data

    def resolve_data_conflicts(self, my_task, resolutions=None):
        """Resolve staged output conflicts and let the call activity complete.

        ``resolutions`` maps a parent field to one of ``parent``, ``child``,
        ``base``, ``clear``, or to an explicit replacement value.  When all
        conflicts have a decision, the already completed subprocess's staged
        outputs are applied; the subprocess is not run again.
        """

        conflicts = my_task._get_internal_data(self.DATA_MAPPING_CONFLICTS, {})
        if not conflicts:
            return {}
        pending = deepcopy(my_task._get_internal_data(self.DATA_MAPPING_PENDING, {}))
        review = deepcopy(my_task._get_internal_data(self.DATA_MAPPING_REVIEW, {}))

        if resolutions is None:
            resolutions = {}
        elif not isinstance(resolutions, dict):
            resolutions = {target: resolutions for target in conflicts}

        remaining = {}
        for target, conflict in conflicts.items():
            if target not in resolutions:
                remaining[target] = conflict
                continue
            choice = resolutions[target]
            record = self._resolve_record(conflict, choice)
            pending[target] = record
            for item in review.get("mappings", []):
                if item.get("target") == target:
                    item.update(record)
                    item["resolution"] = serialise_audit(choice)
                    break

        if remaining:
            review["conflicts"] = serialise_audit(remaining)
            review["pending"] = serialise_audit(pending)
            my_task._set_internal_data(**{
                self.DATA_MAPPING_CONFLICTS: serialise_audit(remaining),
                self.DATA_MAPPING_PENDING: serialise_audit(pending),
                self.DATA_MAPPING_REVIEW: review,
            })
            return deepcopy(remaining)

        removals = apply_pending_outputs(my_task.data, pending)
        review["removals"] = removals
        review["null_removals"] = removals
        review["result"] = serialise_audit(my_task.data)
        review["conflicts"] = {}
        review["pending"] = serialise_audit(pending)
        my_task._set_internal_data(**{
            self.DATA_MAPPING_CONFLICTS: {},
            self.DATA_MAPPING_PENDING: {},
            self.DATA_MAPPING_REVIEW: review,
        })
        my_task._set_state(TaskState.READY)
        return {}

    resolve_output_conflicts = resolve_data_conflicts

    def _resolve_record(self, conflict, choice):
        record = deepcopy(conflict)
        if choice is CLEAR:
            record.update({"action": "clear", "value": None, "reason": "resolved-clear"})
            return record
        if isinstance(choice, dict):
            if "clear" in choice:
                choice = "clear" if choice["clear"] else choice.get("value")
            elif "action" in choice:
                action = choice["action"]
                if action in ("set", "value") and "value" in choice:
                    choice = choice["value"]
                else:
                    choice = action
            elif "choice" in choice:
                choice = choice["choice"]
            elif "value" in choice:
                choice = choice["value"]
        if choice is CLEAR:
            record.update({"action": "clear", "value": None, "reason": "resolved-clear"})
            return record
        if isinstance(choice, str):
            action = choice.lower().replace("-", "_")
            if action in ("parent", "keep", "keep_parent"):
                record.update({"action": "keep-parent", "value": None, "reason": "resolved-parent"})
                return record
            if action in ("child", "child_wins"):
                child = conflict.get("child", {})
                return {**record, **self._action_from_child(child), "reason": "resolved-child"}
            if action in ("base", "base_wins"):
                base = conflict.get("base", {})
                record.update(self._action_from_snapshot(base))
                record["reason"] = "resolved-base"
                return record
            if action in ("clear", "delete", "remove"):
                record.update({"action": "clear", "value": None, "reason": "resolved-clear"})
                return record
        record.update({"action": "set", "value": deepcopy(choice), "reason": "resolved-value"})
        return record

    @staticmethod
    def _action_from_child(child):
        if child.get("is_set"):
            return {"action": "set", "value": deepcopy(child.get("value"))}
        return {"action": "clear", "value": None}

    @staticmethod
    def _action_from_snapshot(snapshot):
        if snapshot.get("present"):
            return {"action": "set", "value": deepcopy(snapshot.get("value"))}
        return {"action": "clear", "value": None}


class CallActivity(SubWorkflowTask):

    def __init__(self, wf_spec, bpmn_id, subworkflow_spec, **kwargs):
        super().__init__(wf_spec, bpmn_id, subworkflow_spec, False, **kwargs)

    def get_missing_subworkflow_error(self, my_task):
        return f"The called process '{self.spec}' was not found."

    def copy_data(self, my_task, subworkflow):

        start = subworkflow.get_next_task(subworkflow.task_tree, skip_subprocesses=True, spec_name='Start')
        if self.input_mappings is not None:
            for var in self.input_mappings:
                if var.source not in my_task.data:
                    if var.has_default:
                        start.data[var.target] = deepcopy(var.default)
                        continue
                    if not var.required:
                        continue
                    raise WorkflowDataException(
                        "You are missing a required Data Input for a call activity.",
                        task=my_task,
                        data_input=TaskDataReference(var.source),
                    )
                start.data[var.target] = deepcopy(my_task.data[var.source])
            return
        if subworkflow.spec.io_specification is None or len(subworkflow.spec.io_specification.data_inputs) == 0:
            # Copy all task data into start task if no inputs specified
            start.set_data(**my_task.data)
        else:
            # Otherwise copy only task data with the specified names
            for var in subworkflow.spec.io_specification.data_inputs:
                if not var.exists(my_task):
                    if var.bpmn_name is not None and var.bpmn_name in my_task.data:
                        start.data[var.bpmn_id] = deepcopy(my_task.data[var.bpmn_name])
                        continue
                    raise WorkflowDataException(
                        "You are missing a required Data Input for a call activity.",
                        task=my_task,
                        data_input=var,
                    )
                var.set(start, var.get(my_task))

    def update_data(self, my_task, subworkflow):

        if self.output_mappings is not None:
            return self._update_data_from_mappings(my_task, subworkflow)

        io_specification = subworkflow.spec.io_specification
        if io_specification is None or len(io_specification.data_outputs) == 0:
            # Copy all workflow data if no outputs are specified
            my_task.data = deepcopy(subworkflow.last_task.data)
        else:
            child_data = self._get_subworkflow_output(subworkflow)
            # Preserve the data validation that has always applied to declared outputs.
            mapped_outputs = []
            for var in io_specification.data_outputs:
                source = var.bpmn_id
                if source not in child_data and var.bpmn_name is not None and var.bpmn_name in child_data:
                    source = var.bpmn_name
                if source not in child_data:
                    raise WorkflowDataException(
                        "The Data Output was not available in the subprocess output.",
                        task=my_task,
                        data_output=var,
                    )
                mapped_outputs.append(DataOutputMapping(target=var.bpmn_id, source=source))
            mappings = mapped_outputs
            return self._update_data_from_mappings(my_task, subworkflow, mappings, child_data)
        return False


class TransactionSubprocess(SubWorkflowTask):

    def __init__(self, wf_spec, bpmn_id, subworkflow_spec, **kwargs):
        super().__init__(wf_spec, bpmn_id, subworkflow_spec, True, **kwargs)

class EventSubprocess(SubWorkflowTask):
    pass

class AdHocSubprocess(SubWorkflowTask):
    pass

