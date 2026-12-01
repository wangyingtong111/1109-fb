import unittest
from pathlib import Path
from unittest.mock import patch

from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn import BpmnWorkflow
from SpiffWorkflow.bpmn.parser.BpmnParser import BpmnParser
from SpiffWorkflow.bpmn.serializer import BpmnWorkflowSerializer
from SpiffWorkflow.bpmn.specs import BpmnProcessSpec
from SpiffWorkflow.bpmn.specs.defaults import ScriptTask, UserTask


class StepExecutionTest(unittest.TestCase):

    def make_sequence(self):
        spec = BpmnProcessSpec('batch')
        previous = spec.start
        for name in ('A', 'B', 'C'):
            task = ScriptTask(spec, name, 'pass')
            previous.connect(task)
            previous = task
        previous.connect(spec.end)
        return BpmnWorkflow(spec)

    def test_normal_run_observes_actions_in_order(self):
        workflow = self.make_sequence()
        seen = []

        def will_complete(task):
            seen.append(('will', task.task_spec.name))

        def did_complete(task):
            if task.task_spec.name in 'ABC':
                seen.append(('did', task.task_spec.name))

        workflow.do_engine_steps(will_complete, did_complete, single_step=False)

        self.assertEqual(
            [entry for entry in seen if entry[0] == 'did'],
            [('did', 'A'), ('did', 'B'), ('did', 'C')],
        )
        self.assertTrue(workflow.completed)

    def test_checkpoint_after_action_pauses_without_exception(self):
        workflow = self.make_sequence()
        seen = []

        def did_complete(task):
            if task.task_spec.name in 'ABC':
                seen.append(task.task_spec.name)

        receipt = workflow.do_engine_steps(did_complete_task=did_complete)

        self.assertEqual(seen, ['A'])
        self.assertEqual(receipt, 'paused')
        self.assertEqual(receipt.task.task_spec.name, 'A')
        self.assertFalse(workflow.completed)
        self.assertEqual(workflow.last_task.task_spec.name, 'A')
        self.assertEqual(
            [task.task_spec.name for task in receipt.pending_tasks],
            ['B', 'C', 'batch.EndJoin', 'End'],
        )
        completed = [task.task_spec.name for task in workflow.get_tasks(state=TaskState.COMPLETED)]
        self.assertEqual(completed, ['Start', 'A'])

    def test_paused_state_roundtrip_does_not_repeat_completed_actions(self):
        workflow = self.make_sequence()
        seen = []

        def did_complete(task):
            if task.task_spec.name in 'ABC':
                seen.append(task.task_spec.name)

        workflow.do_engine_steps(did_complete_task=did_complete)
        serializer = BpmnWorkflowSerializer()
        workflow = serializer.deserialize_json(serializer.serialize_json(workflow))

        self.assertEqual(workflow.last_task.task_spec.name, 'A')
        workflow.do_engine_steps(did_complete_task=did_complete)
        workflow.do_engine_steps(did_complete_task=did_complete)
        workflow.do_engine_steps()

        self.assertEqual(seen, ['A', 'B', 'C'])
        self.assertTrue(workflow.completed)
        self.assertEqual(
            [task.task_spec.name for task in workflow.get_tasks(state=TaskState.COMPLETED)
             if task.task_spec.name in 'ABC'],
            ['A', 'B', 'C'],
        )

    def test_step_does_not_complete_manual_tasks(self):
        spec = BpmnProcessSpec('manual')
        review = UserTask(spec, 'review')
        spec.start.connect(review)
        review.connect(spec.end)
        workflow = BpmnWorkflow(spec)

        receipt = workflow.do_engine_steps(did_complete_task=lambda task: None)

        self.assertIsNone(receipt)
        self.assertFalse(workflow.completed)
        self.assertEqual(
            [task.task_spec.name for task in workflow.get_tasks(state=TaskState.READY, manual=True)],
            ['review'],
        )
        self.assertEqual(
            [task.task_spec.name for task in workflow.get_tasks(state=TaskState.READY, manual=False)],
            [],
        )

    def test_step_does_not_refresh_timers(self):
        workflow = self.make_sequence()

        with patch.object(workflow, 'refresh_timers') as refresh_timers:
            workflow.do_engine_steps(did_complete_task=lambda task: None)

        refresh_timers.assert_not_called()

    def test_subprocess_receipt_contains_full_instance_source(self):
        parser = BpmnParser()
        data_dir = Path(__file__).parent / 'data'
        for filename in ('call_activity_end_event.bpmn', 'call_activity_call_activity.bpmn'):
            parser.add_bpmn_file(str(data_dir / filename))
        spec = parser.get_spec('Process_8200379')
        subprocess_specs = parser.get_subprocess_specs('Process_8200379')
        workflow = BpmnWorkflow(spec, subprocess_specs)

        workflow.do_engine_steps(did_complete_task=lambda task: None)
        receipt = workflow.do_engine_steps(did_complete_task=lambda task: None)

        self.assertEqual(receipt.task.task_spec.name, 'Sub_Bpmn_Task')
        self.assertEqual(receipt.workflow.spec.name, 'Call_Activity_Get_Data')
        self.assertEqual(receipt.source['workflow_spec'], 'Call_Activity_Get_Data')
        self.assertEqual(
            [entry['workflow_spec'] for entry in receipt.source['instance_path']],
            ['Call_Activity_Get_Data', 'Process_8200379'],
        )
        self.assertIn('parent_task_id', receipt.source['instance_path'][0])

        serializer = BpmnWorkflowSerializer()
        restored = serializer.deserialize_json(serializer.serialize_json(workflow))
        self.assertEqual(restored.last_completed_task.task_spec.name, 'Sub_Bpmn_Task')
