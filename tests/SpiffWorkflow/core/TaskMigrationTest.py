import unittest

from SpiffWorkflow import TaskState, TaskMigration, Workflow, MigrationStatus
from SpiffWorkflow.serializer.dict import DictionarySerializer
from SpiffWorkflow.serializer.json import JSONSerializer
from SpiffWorkflow.specs import Simple, WorkflowSpec


class TaskMigrationTest(unittest.TestCase):

    def _old_spec(self):
        spec = WorkflowSpec(name='materials_v1', addstart=True)
        collect = Simple(spec, 'collect', manual=True)
        review = Simple(spec, 'review', manual=True)
        end = Simple(spec, 'End')
        spec.start.connect(collect)
        collect.connect(review)
        review.connect(end)
        return spec

    def _new_spec(self):
        spec = WorkflowSpec(name='materials_v2', addstart=True)
        collect = Simple(spec, 'collect', manual=True)
        inspect = Simple(spec, 'inspect', manual=True)
        confirm = Simple(spec, 'confirm', manual=True)
        end = Simple(spec, 'End')
        spec.start.connect(collect)
        collect.connect(inspect)
        inspect.connect(confirm)
        confirm.connect(end)
        return spec

    def _workflow_at_review(self):
        """Run collect to completion, leaving the review todo ready."""
        workflow = Workflow(self._old_spec())
        workflow.run_all()
        collect = workflow.get_next_task(spec_name='collect')
        collect.set_data(returned_credential='cred-123')
        workflow.run_task_from_id(collect.id)
        review = workflow.get_next_task(spec_name='review')
        self.assertEqual(review.state, TaskState.READY)
        return workflow, review

    def test_reading_saved_instance_without_migration_unchanged(self):
        workflow, review = self._workflow_at_review()

        self.assertIsNone(workflow.migration)
        self.assertEqual(workflow.migration_journal, [])
        self.assertEqual(workflow.task_spec_aliases, {})
        self.assertEqual(review.task_spec.name, 'review')

        # The instance continues to follow its original definition.
        workflow.run_task_from_id(review.id)
        self.assertEqual(
            [task.task_spec.name for task in workflow.get_tasks(state=TaskState.READY)],
            ['End'],
        )

    def test_dry_run_reports_plan_without_mutating(self):
        workflow, review = self._workflow_at_review()
        migration = TaskMigration(self._new_spec(), mapping={'review': 'inspect'})

        result = migration.migrate(workflow, dry_run=True)

        self.assertEqual(result.status, MigrationStatus.COMPLETE)
        self.assertTrue(result.applied)
        self.assertFalse(workflow.migration_journal)
        self.assertEqual(workflow.spec.name, 'materials_v1')
        self.assertEqual(review.task_spec.name, 'review')

    def test_migration_keeps_task_identity_and_enters_inspect(self):
        workflow, review = self._workflow_at_review()
        review_id = review.id
        migration = TaskMigration(self._new_spec(), mapping={'review': 'inspect'})

        result = migration.migrate(workflow)

        self.assertEqual(result.status, MigrationStatus.COMPLETE)
        self.assertTrue(result.applied)
        self.assertEqual(workflow.spec.name, 'materials_v2')

        # The old todo identity still reaches the migrated task.
        inspect_task = workflow.get_task_from_id(review_id)
        self.assertEqual(inspect_task.task_spec.name, 'inspect')
        self.assertEqual(inspect_task.state, TaskState.READY)
        # Business data collected before migration is preserved.
        self.assertEqual(inspect_task.get_data('returned_credential'), 'cred-123')

        open_names = [
            task.task_spec.name
            for task in workflow.get_tasks(state=TaskState.NOT_FINISHED_MASK)
        ]
        self.assertNotIn('collect', open_names)
        self.assertIn('inspect', open_names)
        self.assertIn('confirm', open_names)

    def test_old_client_can_still_submit_renamed_todo(self):
        workflow, review = self._workflow_at_review()
        review_id = review.id
        TaskMigration(self._new_spec(), mapping={'review': 'inspect'}).migrate(workflow)

        # The client still asks for 'review' and submits by its saved task id.
        old_lookup = workflow.get_tasks_by_spec_name('review')
        self.assertEqual(len(old_lookup), 1)
        self.assertEqual(old_lookup[0].id, review_id)
        self.assertEqual(old_lookup[0].task_spec.name, 'inspect')

        # Submitting via the original task id runs inspect.
        workflow.run_task_from_id(review_id)

        # Only the new confirm step becomes available after inspect.
        ready = [task.task_spec.name for task in workflow.get_tasks(state=TaskState.READY)]
        self.assertEqual(ready, ['confirm'])

    def test_completed_history_and_data_remain_queryable(self):
        workflow, review = self._workflow_at_review()
        TaskMigration(self._new_spec(), mapping={'review': 'inspect'}).migrate(workflow)

        collect_tasks = workflow.get_tasks(spec_name='collect')
        self.assertTrue(collect_tasks)
        self.assertTrue(all(task.state == TaskState.COMPLETED for task in collect_tasks))
        self.assertEqual(collect_tasks[0].get_data('returned_credential'), 'cred-123')

    def test_ambiguous_match_is_not_migrated(self):
        ambiguous_spec = WorkflowSpec(name='ambiguous', addstart=True)
        collect = Simple(ambiguous_spec, 'collect', manual=True)
        inspect = Simple(ambiguous_spec, 'inspect', manual=True)
        audit = Simple(ambiguous_spec, 'audit', manual=True)
        end = Simple(ambiguous_spec, 'End')
        ambiguous_spec.start.connect(collect)
        collect.connect(inspect)
        collect.connect(audit)
        inspect.connect(end)
        audit.connect(end)

        workflow, review = self._workflow_at_review()
        result = TaskMigration(ambiguous_spec).migrate(workflow)

        self.assertEqual(result.status, MigrationStatus.AMBIGUOUS)
        self.assertFalse(result.applied)
        self.assertEqual(workflow.spec.name, 'materials_v1')
        self.assertEqual(review.task_spec.name, 'review')
        self.assertEqual(
            sorted(result.task_results[0].candidates),
            ['audit', 'inspect'],
        )

        # An explicit mapping resolves the ambiguity and migrates.
        workflow2, _ = self._workflow_at_review()
        resolved = TaskMigration(
            ambiguous_spec, mapping={'review': 'inspect', 'End': 'End'}
        ).migrate(workflow2)
        self.assertEqual(resolved.status, MigrationStatus.COMPLETE)
        self.assertTrue(resolved.applied)
        self.assertEqual(
            workflow2.get_next_task(spec_name='inspect').task_spec.name,
            'inspect',
        )

    def test_no_successor_is_not_migrated(self):
        dead_end_spec = WorkflowSpec(name='dead_end', addstart=True)
        collect = Simple(dead_end_spec, 'collect', manual=True)
        end = Simple(dead_end_spec, 'End')
        dead_end_spec.start.connect(collect)
        collect.connect(end)

        workflow, review = self._workflow_at_review()
        result = TaskMigration(dead_end_spec).migrate(workflow)

        self.assertEqual(result.status, MigrationStatus.NO_SUCCESSOR)
        self.assertFalse(result.applied)
        self.assertEqual(workflow.spec.name, 'materials_v1')
        # Original flow is untouched: review can still be completed.
        self.assertEqual(review.task_spec.name, 'review')
        workflow.run_task_from_id(review.id)
        self.assertEqual(workflow.last_task.task_spec.name, 'review')

    def test_explicit_mapping_to_unknown_spec_raises(self):
        from SpiffWorkflow.exceptions import WorkflowException

        with self.assertRaises(WorkflowException):
            TaskMigration(self._new_spec(), mapping={'review': 'does_not_exist'})

    def test_explain_state_reports_position_and_migration(self):
        workflow, review = self._workflow_at_review()
        review_id = review.id

        before = workflow.explain_task(review_id)
        self.assertEqual(before['task_spec'], 'review')
        self.assertEqual(before['state'], 'READY')
        self.assertEqual(before['parent_spec'], 'collect')
        self.assertIsNone(before['migration'])

        TaskMigration(self._new_spec(), mapping={'review': 'inspect'}).migrate(workflow)

        after = workflow.explain_task(review_id)
        self.assertEqual(after['task_spec'], 'inspect')
        self.assertEqual(after['state'], 'READY')
        self.assertEqual(after['migration']['old_spec_name'], 'review')
        self.assertEqual(after['migration']['new_spec_name'], 'inspect')

        status = workflow.get_migration_status()
        self.assertEqual(status['current_spec'], 'materials_v2')
        self.assertEqual(status['aliases'], {'review': 'inspect'})
        self.assertEqual(status['journal'][0]['mapping']['review'], 'inspect')

    def test_migration_survives_serialization_roundtrip(self):
        for serializer_cls in (DictionarySerializer, JSONSerializer):
            with self.subTest(serializer=serializer_cls.__name__):
                workflow, review = self._workflow_at_review()
                review_id = review.id
                TaskMigration(self._new_spec(), mapping={'review': 'inspect'}).migrate(workflow)

                serializer = serializer_cls()
                blob = workflow.serialize(serializer)
                restored = Workflow.deserialize(serializer_cls(), blob)

                self.assertEqual(restored.spec.name, 'materials_v2')
                migrated_task = restored.get_task_from_id(review_id)
                self.assertEqual(migrated_task.task_spec.name, 'inspect')
                self.assertEqual(
                    migrated_task._get_internal_data('migration')['old_spec_name'],
                    'review',
                )
                self.assertEqual(
                    restored.get_tasks_by_spec_name('review')[0].task_spec.name,
                    'inspect',
                )
                self.assertEqual(
                    restored.migration_journal[0]['mapping']['review'],
                    'inspect',
                )


if __name__ == '__main__':
    unittest.main()
