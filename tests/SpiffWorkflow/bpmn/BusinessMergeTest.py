from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn import BpmnWorkflow
from SpiffWorkflow.util.business_merge import (
    BusinessMergeState,
    MergeConflictError,
    merge_business_items,
)
from .BpmnWorkflowTestCase import BpmnWorkflowTestCase


class BusinessMergeStateTest(BpmnWorkflowTestCase):

    def test_fields_are_combined_and_sourced_by_business_id(self):
        state = BusinessMergeState(
            [{'id': 'M', 'title': 'base'}],
            key='id',
            source_order=['review', 'second'],
        )
        state.submit('second', [{'id': 'M', 'due': 7}, {'id': 'Y', 'kind': 'second'}])
        state.submit('review', [{'id': 'M', 'title': 'base', 'note': 'a'}, {'id': 'X', 'kind': 'review'}])

        self.assertEqual(
            [
                {
                    'id': 'M',
                    'title': 'base',
                    'due': 7,
                    'note': 'a',
                    '_sources': {
                        'title': ['__base__'],
                        'due': ['second'],
                        'note': ['review'],
                    },
                },
                {'id': 'X', 'kind': 'review', '_sources': {'kind': ['review']}},
                {'id': 'Y', 'kind': 'second', '_sources': {'kind': ['second']}},
            ],
            state.result,
        )

    def test_same_field_conflict_keeps_parent_value_for_review(self):
        state = BusinessMergeState(
            [{'id': 'M', 'due': 5}],
            key='id',
            source_order=['review', 'second'],
        )
        state.submit('review', [{'id': 'M', 'due': 7, 'note': 'a'}])
        state.submit('second', [{'id': 'M', 'due': 9}])

        self.assertEqual(1, len(state.result))
        self.assertEqual(5, state.result[0]['due'])
        self.assertEqual(
            [{
                'item_id': 'M',
                'field': 'due',
                'base': 5,
                'submissions': [
                    {'source': 'review', 'value': 7},
                    {'source': 'second', 'value': 9},
                ],
            }],
            state.conflicts,
        )

    def test_repeated_branch_confirmation_replaces_contribution(self):
        state = BusinessMergeState([], key='id', source_order=['review', 'second'])
        state.submit('review', [{'id': 'M', 'note': 'a'}])
        state.submit('review', [{'id': 'M', 'note': 'b'}])
        state.submit('review', [{'id': 'M', 'note': 'b'}])
        self.assertEqual(['review'], state.provenance['M']['note'])

    def test_revoke_only_removes_that_branchs_fields(self):
        state = BusinessMergeState(
            [{'id': 'M', 'due': 5}],
            key='id',
            source_order=['review', 'second', 'archive'],
        )
        state.submit('review', [{'id': 'M', 'due': 7, 'note': 'a'}])
        state.submit('second', [{'id': 'M', 'kind': 'second'}])
        state.submit('archive', [{'id': 'A', 'kind': 'archive'}])

        state.revoke('review')

        self.assertNotIn('note', state.result[0])
        self.assertEqual(5, state.result[0]['due'])
        self.assertEqual('second', state.result[0]['kind'])
        self.assertEqual(['second'], state.provenance['M']['kind'])
        self.assertEqual('archive', state.result[1]['kind'])

    def test_error_mode_reports_conflict(self):
        with self.assertRaises(MergeConflictError) as caught:
            merge_business_items(
                [],
                [('review', [{'id': 'M', 'due': 7}]), ('second', [{'id': 'M', 'due': 9}])],
                conflict_mode='error',
            )
        self.assertEqual('M', caught.exception.conflicts[0]['item_id'])

    def test_mapping_collection_keeps_its_shape(self):
        state = BusinessMergeState({'M': {'title': 'base'}}, key='id', source_order=['review'])
        state.submit('review', {'M': {'title': 'base', 'note': 'a'}})
        self.assertEqual(
            {'M': {
                'id': 'M',
                'title': 'base',
                'note': 'a',
                '_sources': {'title': ['__base__'], 'note': ['review']},
            }},
            state.result,
        )


class BusinessMergeWorkflowTest(BpmnWorkflowTestCase):

    def start(self, gateway_strategy=True, legacy=False):
        spec, subprocesses = self.load_workflow_spec('business_merge.bpmn', 'business_merge')
        if legacy:
            spec.task_specs['join'].merge_strategy = None
            spec.merge_strategy = None
        elif not gateway_strategy:
            spec.task_specs['join'].merge_strategy = None
            spec.merge_strategy = {
                'strategy': 'business_id',
                'data': 'materials',
                'key': 'id',
            }
        self.workflow = BpmnWorkflow(spec, subprocesses)
        self.workflow.task_tree.data['materials'] = [{'id': 'M', 'title': 'base'}]
        self.workflow.do_engine_steps()

    def finish(self, responses):
        for source, materials in responses:
            task = self.workflow.get_next_task(spec_name=source, state=TaskState.READY)
            task.data['materials'] = materials
            task.run()
            self.workflow.do_engine_steps()
        self.assertTrue(self.workflow.completed)
        return self.workflow.last_task.data

    def test_parallel_materials_are_merged_in_business_order(self):
        self.start()
        data = self.finish([
            ('archive', [{'id': 'Z', 'kind': 'archive'}]),
            ('second', [{'id': 'M', 'due': 7}, {'id': 'Y', 'kind': 'second'}]),
            ('review', [{'id': 'M', 'title': 'base', 'note': 'a'}, {'id': 'X', 'kind': 'review'}]),
        ])

        materials = data['materials']
        self.assertEqual(['M', 'X', 'Y', 'Z'], [item['id'] for item in materials])
        self.assertEqual({'note': 'a', 'due': 7, 'title': 'base'}, {
            key: materials[0][key] for key in ('note', 'due', 'title')
        })
        self.assertEqual(['review'], materials[0]['_sources']['note'])
        self.assertEqual(['second'], materials[0]['_sources']['due'])
        self.assertEqual([], data['_merge_conflicts'])

    def test_conflict_keeps_parent_value_and_reports_both_branches(self):
        self.start()
        data = self.finish([
            ('second', [{'id': 'M', 'due': 9, 'note': 'a'}]),
            ('review', [{'id': 'M', 'due': 7}]),
            ('archive', []),
        ])

        self.assertEqual(1, len(data['materials']))
        self.assertEqual('base', data['materials'][0]['title'])
        self.assertEqual(
            [{'source': 'review', 'value': 7}, {'source': 'second', 'value': 9}],
            data['_merge_conflicts'][0]['submissions'],
        )

    def test_strategy_state_survives_serialization(self):
        self.start()
        archive = self.workflow.get_next_task(spec_name='archive', state=TaskState.READY)
        archive.data['materials'] = [{'id': 'Z', 'kind': 'archive'}]
        archive.run()
        self.workflow.do_engine_steps()
        self.save_restore()

        data = self.finish([
            ('second', [{'id': 'M', 'due': 7}]),
            ('review', [{'id': 'M', 'note': 'a'}]),
        ])
        self.assertEqual(['M', 'Z'], [item['id'] for item in data['materials']])
        self.assertEqual(['review'], data['materials'][0]['_sources']['note'])

    def test_resetting_one_branch_keeps_other_branch_results(self):
        self.start()
        first = self.finish([
            ('archive', [{'id': 'M', 'archived': True}]),
            ('second', [{'id': 'M', 'due': 7}]),
            ('review', [{'id': 'M', 'note': 'a'}]),
        ])
        self.assertEqual(True, first['materials'][0]['archived'])

        review = self.workflow.get_next_task(spec_name='review', state=TaskState.COMPLETED)
        self.workflow.reset_from_task_id(review.id)
        self.workflow.do_engine_steps()
        task = self.workflow.get_next_task(spec_name='review', state=TaskState.READY)
        task.data['materials'] = [{'id': 'M', 'note': 'b'}]
        task.run()
        self.workflow.do_engine_steps()

        materials = self.workflow.last_task.data['materials']
        self.assertEqual('b', materials[0]['note'])
        self.assertEqual(7, materials[0]['due'])
        self.assertEqual(True, materials[0]['archived'])

    def test_process_level_strategy_is_inherited_by_the_gateway(self):
        self.start(gateway_strategy=False)
        data = self.finish([
            ('archive', []),
            ('second', [{'id': 'M', 'due': 7}]),
            ('review', [{'id': 'M', 'note': 'a'}]),
        ])
        self.assertEqual({'note': 'a', 'due': 7}, {
            key: data['materials'][0][key] for key in ('note', 'due')
        })

    def test_gateway_without_strategy_keeps_legacy_deep_merge(self):
        self.start(legacy=True)
        data = self.finish([
            ('archive', []),
            ('second', [{'id': 'M', 'due': 7}]),
            ('review', [{'id': 'M', 'note': 'a'}]),
        ])
        self.assertNotIn('_sources', data['materials'][0])
        self.assertNotIn('_merge_conflicts', data)
