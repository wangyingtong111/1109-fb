from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn import BpmnWorkflow
from SpiffWorkflow.bpmn.specs import (
    CLEAR,
    DataInputMapping,
    DataOutputContract,
    DataOutputMapping,
)
from SpiffWorkflow.bpmn.specs.data_spec import TaskDataReference

from .BpmnWorkflowTestCase import BpmnWorkflowTestCase


class CallActivityDataMappingTest(BpmnWorkflowTestCase):

    def setUp(self):
        self.spec, self.subprocesses = self.load_workflow_spec('io_spec*.bpmn', 'parent')

    def configure_call(self, output_mappings=None, output_contract=None):
        self.workflow = BpmnWorkflow(self.spec, self.subprocesses)
        set_data = self.workflow.spec.task_specs['Activity_0haob58']
        set_data.script = (
            'in_1, in_2, unused, title, obsolete = '
            '1, "hello world", True, "old", "remove-me"'
        )
        call = self.workflow.spec.task_specs['Activity_1wdjypm']
        call.input_mappings = [
            DataInputMapping('in_1', 'in_1'),
            DataInputMapping('in_2', 'in_2'),
            DataInputMapping('title', 'title'),
            DataInputMapping('obsolete', 'obsolete'),
        ]
        if output_contract is not None:
            call.output_mappings = output_contract.mappings
            call.default_conflict_policy = output_contract.default_conflict_policy
        else:
            call.output_mappings = output_mappings
        transform = self.subprocesses['subprocess'].task_specs['Activity_04d94ee']
        transform.script = (
            'out_1, out_2, unused, own_status = '
            'in_1 * 2, in_2.upper(), False, "ready"'
        )
        started = self.workflow.get_tasks(state=TaskState.STARTED)
        while len(started) == 0:
            self.workflow.get_next_task(state=TaskState.READY).run()
            started = self.workflow.get_tasks(state=TaskState.STARTED)
        return self.workflow.get_next_task(spec_name='Activity_1wdjypm')

    def test_aliases_and_unsubmitted_child_values_keep_parent_changes(self):
        call = self.configure_call([
            DataOutputMapping(target='own_status', source='own_status'),
            DataOutputMapping(target='application_title', source='title'),
        ])
        self.assertEqual(call.state, TaskState.STARTED)
        self.assertEqual(call.data['title'], 'old')

        call.data['title'] = 'new'
        self.complete_subprocess()

        self.assertEqual(call.state, TaskState.READY)
        self.assertEqual(call.data['title'], 'new')
        self.assertEqual(call.data['application_title'], 'old')
        self.assertEqual(call.data['own_status'], 'ready')
        self.assertEqual(call.data['unused'], True)
        self.assertNotIn('out_1', call.data)

    def test_conflicting_shared_value_suspends_and_preserves_pending_outputs(self):
        call = self.configure_call([
            DataOutputMapping(target='own_status', source='own_status'),
            DataOutputMapping(target='title', source='title'),
        ])
        call.data['title'] = 'new'
        child = self.workflow.subprocesses[call.id].get_next_task(spec_name='Activity_04d94ee')
        child.task_spec.script = (
            'out_1, out_2, unused, own_status, title = '
            'in_1 * 2, in_2.upper(), False, "ready", "new-child"'
        )
        self.complete_subprocess()

        self.assertEqual(call.state, TaskState.WAITING)
        self.assertEqual(call.data['title'], 'new')
        self.assertNotIn('own_status', call.data)
        conflicts = call.task_spec.get_data_conflicts(call)
        self.assertEqual(call.get_data_conflicts(), conflicts)
        self.assertEqual(set(conflicts), {'title'})
        self.assertEqual(conflicts['title']['base']['value'], 'old')
        self.assertEqual(conflicts['title']['parent']['value'], 'new')
        self.assertEqual(conflicts['title']['child']['value'], 'new-child')
        self.assertEqual(conflicts['title']['source'], 'title')
        self.assertEqual(set(call.task_spec.get_pending_data(call)), {'own_status'})

        review = call.task_spec.get_data_review(call)
        self.assertEqual(review['input']['title'], 'old')
        self.assertEqual(review['input']['in_1'], 1)
        mapping = next(item for item in review['mappings'] if item['target'] == 'title')
        self.assertEqual(mapping['source'], 'title')
        self.assertEqual(mapping['action'], 'conflict')

        self.save_restore()
        call = self.workflow.get_next_task(spec_name='Activity_1wdjypm')
        self.assertEqual(call.state, TaskState.WAITING)
        self.assertEqual([m.target for m in call.task_spec.output_mappings], ['own_status', 'title'])
        self.assertEqual([m.source for m in call.task_spec.input_mappings][:2], ['in_1', 'in_2'])
        self.assertEqual(call.task_spec.replay_initial_data(call)['title'], 'old')

        child_task = self.workflow.subprocesses[call.id].get_next_task(spec_name='Activity_04d94ee')
        completed_at = child_task.last_state_change
        call.task_spec.resolve_data_conflicts(call, {'title': 'parent'})
        self.assertEqual(call.state, TaskState.READY)
        self.save_restore()
        call = self.workflow.get_next_task(spec_name='Activity_1wdjypm')
        child_task = self.workflow.subprocesses[call.id].get_next_task(spec_name='Activity_04d94ee')
        self.workflow.do_engine_steps()
        self.assertEqual(call.state, TaskState.COMPLETED)
        self.assertEqual(call.data['title'], 'new')
        self.assertEqual(call.data['own_status'], 'ready')
        self.assertEqual(child_task.state, TaskState.COMPLETED)
        self.assertEqual(child_task.last_state_change, completed_at)

    def test_explicit_clear_and_alias_review(self):
        call = self.configure_call([
            DataOutputMapping(target='own_status', source='own_status'),
            DataOutputMapping(target='obsolete', source='obsolete', clear_on_none=True),
            DataOutputMapping(target='temporary', source='temporary', clear=True),
        ])
        child_task = self.workflow.subprocesses[call.id].get_next_task(spec_name='Activity_04d94ee')
        child_task.task_spec.script = (
            'out_1, out_2, unused, own_status, obsolete = '
            'in_1 * 2, in_2.upper(), False, "ready", None'
        )
        self.complete_subprocess()

        self.assertEqual(call.state, TaskState.READY)
        self.assertNotIn('obsolete', call.data)
        self.assertNotIn('temporary', call.data)
        review = call.task_spec.get_data_review(call)
        self.assertEqual(set(review['removals']), {'obsolete', 'temporary'})
        obsolete = next(item for item in review['mappings'] if item['target'] == 'obsolete')
        self.assertEqual(obsolete['source'], 'obsolete')
        self.assertEqual(obsolete['action'], 'clear')

    def test_mapping_clear_sentinel_is_distinct_from_none(self):
        call = self.configure_call([
            DataOutputMapping(target='own_status', source='own_status'),
            DataOutputMapping(target='obsolete', source='obsolete'),
        ])
        child_task = self.workflow.subprocesses[call.id].get_next_task(spec_name='Activity_04d94ee')
        child_task.task_spec.script = (
            'out_1, out_2, unused, own_status, obsolete = '
            'in_1 * 2, in_2.upper(), False, "ready", None'
        )
        self.complete_subprocess()
        self.assertIsNone(call.data['obsolete'])

        call = self.configure_call([
            DataOutputMapping(target='own_status', source='own_status'),
            DataOutputMapping(target='obsolete', source='obsolete'),
        ])
        child_task = self.workflow.subprocesses[call.id].get_next_task(spec_name='Activity_04d94ee')
        child_task.task_spec.script = (
            'from SpiffWorkflow.bpmn.specs import CLEAR\n'
            'out_1, out_2, unused, own_status, obsolete = '
            'in_1 * 2, in_2.upper(), False, "ready", CLEAR'
        )
        self.complete_subprocess()
        self.save_restore()
        call = self.workflow.get_next_task(spec_name='Activity_1wdjypm')
        self.assertNotIn('obsolete', call.data)

    def test_contract_defaults_and_child_wins_policy(self):
        call = self.configure_call(output_contract=DataOutputContract(
            [
                DataOutputMapping(target='own_status', source='own_status'),
                DataOutputMapping(target='title', source='title', on_conflict='child'),
            ]
        ))
        call.data['title'] = 'new-parent'
        child = self.workflow.subprocesses[call.id].get_next_task(spec_name='Activity_04d94ee')
        child.task_spec.script = (
            'out_1, out_2, unused, own_status, title = '
            'in_1 * 2, in_2.upper(), False, "ready", "new-child"'
        )
        self.complete_subprocess()
        self.assertEqual(call.state, TaskState.READY)
        self.assertEqual(call.data['title'], 'new-child')

    def test_contract_default_policy_is_applied_to_fields(self):
        call = self.configure_call(output_contract=DataOutputContract(
            [
                DataOutputMapping(target='own_status', source='own_status'),
                DataOutputMapping(target='title', source='title'),
            ],
            default_conflict_policy='parent',
        ))
        call.data['title'] = 'new-parent'
        child = self.workflow.subprocesses[call.id].get_next_task(spec_name='Activity_04d94ee')
        child.task_spec.script = (
            'out_1, out_2, unused, own_status, title = '
            'in_1 * 2, in_2.upper(), False, "ready", "new-child"'
        )
        self.complete_subprocess()
        self.assertEqual(call.state, TaskState.READY)
        self.assertEqual(call.data['title'], 'new-parent')
        self.assertEqual(call.data['own_status'], 'ready')

    def test_declared_bpmn_outputs_use_the_same_safe_merge(self):
        call = self.configure_call()
        child_spec = self.subprocesses['subprocess']
        child_spec.io_specification.data_outputs.extend([
            TaskDataReference('title'),
            TaskDataReference('own_status'),
        ])
        call.data['title'] = 'new'
        self.complete_subprocess()

        self.assertEqual(call.state, TaskState.READY)
        self.assertEqual(call.data['title'], 'new')
        self.assertEqual(call.data['own_status'], 'ready')
        self.assertEqual(call.data['out_1'], 2)
        mappings = call.get_data_review()['mappings']
        self.assertEqual(
            next(item for item in mappings if item['target'] == 'title')['reason'],
            'unchanged-by-child',
        )

    def complete_subprocess(self):
        call = self.workflow.get_next_task(spec_name='Activity_1wdjypm')
        subprocess = self.workflow.subprocesses[call.id]
        ready = subprocess.get_tasks(state=TaskState.READY)
        while len(ready) > 0:
            ready[0].run()
            ready = subprocess.get_tasks(state=TaskState.READY)
