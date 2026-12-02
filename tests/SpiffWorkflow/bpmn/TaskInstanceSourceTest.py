import unittest
from uuid import uuid4

from SpiffWorkflow.bpmn.workflow import BpmnWorkflow
from SpiffWorkflow.bpmn.specs.bpmn_process_spec import BpmnProcessSpec
from SpiffWorkflow.bpmn.specs.defaults import ParallelGateway, UserTask, SubWorkflowTask
from SpiffWorkflow.bpmn.serializer import BpmnWorkflowSerializer
from SpiffWorkflow.bpmn.serializer.config import DEFAULT_CONFIG
from SpiffWorkflow.util.task import TaskState
from SpiffWorkflow.exceptions import TaskNotFoundException


def make_review_process():
    """A sub-process whose only manual step is a user task named 'review'."""
    spec = BpmnProcessSpec(name='review_process')
    review = UserTask(spec, 'review')
    spec.start.connect(review)
    review.connect(spec.end)
    return spec


def make_top_process():
    """One parent process that starts two parallel sub-processes.

    Both sub-processes use the same spec, so each contains a manual task whose
    display name is 'review'.  The two parent tasks are review_a and review_b.
    """
    top = BpmnProcessSpec(name='top')
    split = ParallelGateway(top, 'split')
    join = ParallelGateway(top, 'join')
    review_a = SubWorkflowTask(top, 'review_a', 'review_process')
    review_b = SubWorkflowTask(top, 'review_b', 'review_process')
    top.start.connect(split)
    split.connect(review_a)
    split.connect(review_b)
    review_a.connect(join)
    review_b.connect(join)
    join.connect(top.end)
    return top


def make_nested_processes():
    """Two top-level sub-processes, each containing a further nested sub-process.

    The innermost manual task is named 'do' in every branch, exercising source
    scoping across more than one level of sub-process nesting.
    """
    inner = BpmnProcessSpec(name='inner')
    do = UserTask(inner, 'do')
    inner.start.connect(do)
    do.connect(inner.end)
    mid = BpmnProcessSpec(name='mid')
    nested = SubWorkflowTask(mid, 'nested', 'inner')
    mid.start.connect(nested)
    nested.connect(mid.end)
    top = BpmnProcessSpec(name='top')
    split = ParallelGateway(top, 'split')
    join = ParallelGateway(top, 'join')
    branch_a = SubWorkflowTask(top, 'a', 'mid')
    branch_b = SubWorkflowTask(top, 'b', 'mid')
    top.start.connect(split)
    split.connect(branch_a)
    split.connect(branch_b)
    branch_a.connect(join)
    branch_b.connect(join)
    join.connect(top.end)
    return top, {'mid': mid, 'inner': inner}


class TaskInstanceSourceTest(unittest.TestCase):

    def setUp(self):
        self.serializer = BpmnWorkflowSerializer(BpmnWorkflowSerializer.configure(DEFAULT_CONFIG))
        self.workflow = BpmnWorkflow(make_top_process(), {'review_process': make_review_process()})
        self.workflow.do_engine_steps()
        containers = {
            t.task_spec.name: t for t in self.workflow.get_tasks()
            if t.task_spec.name in ('review_a', 'review_b')
        }
        self.source_a = containers['review_a'].id
        self.source_b = containers['review_b'].id
        self.sub_a = self.workflow.get_subprocess(containers['review_a'])
        self.sub_b = self.workflow.get_subprocess(containers['review_b'])

    def reviews(self, source=None):
        kwargs = dict(state=TaskState.READY, manual=True, spec_name='review')
        if source is not None:
            kwargs['source_task_id'] = source
        return self.workflow.get_tasks(**kwargs)

    def roundtrip(self):
        state = self.serializer.to_dict(self.workflow)
        self.workflow = self.serializer.from_dict(state)

    def test_aggregate_view_lists_two_same_name_todos(self):
        # The summary entry sees both same-name todos, each independently submittable.
        ready = self.reviews()
        self.assertEqual(2, len(ready))
        self.assertEqual({'review'}, {t.task_spec.name for t in ready})
        self.assertEqual({self.source_a, self.source_b}, {t.source_task_id for t in ready})

    def test_scoped_view_only_lists_its_own_todo(self):
        # Filtering by B's source returns B's single todo, never A's.
        b_reviews = self.reviews(self.source_b)
        self.assertEqual(1, len(b_reviews))
        self.assertEqual(self.source_b, b_reviews[0].source_task_id)
        a_reviews = self.reviews(self.source_a)
        self.assertEqual(1, len(a_reviews))
        self.assertEqual(self.source_a, a_reviews[0].source_task_id)
        self.assertNotEqual(a_reviews[0].id, b_reviews[0].id)

    def test_each_todo_is_separately_submittable(self):
        a_task = self.reviews(self.source_a)[0]
        b_task = self.reviews(self.source_b)[0]
        a_task.set_data(receipt='A')
        a_task.run()
        self.workflow.do_engine_steps()
        # Completing A leaves B's identity and its submittable (READY) state untouched.
        self.assertEqual(TaskState.READY, self.workflow.get_task_instance(b_task.id, self.source_b).state)
        b_task = self.workflow.get_task_instance(b_task.id, self.source_b)
        b_task.set_data(receipt='B')
        b_task.run()
        self.workflow.do_engine_steps()
        self.assertTrue(self.workflow.is_completed())

    def test_completing_a_does_not_change_b_identity(self):
        a_task = self.reviews(self.source_a)[0]
        b_before = self.reviews(self.source_b)[0].id
        a_task.set_data(receipt='A')
        a_task.run()
        self.workflow.do_engine_steps()
        b_after = self.reviews(self.source_b)
        self.assertEqual(1, len(b_after))
        self.assertEqual(b_before, b_after[0].id)
        self.assertEqual(TaskState.READY, b_after[0].state)

    def test_scoped_lookup_does_not_fall_back_to_other_subprocess(self):
        b_task = self.reviews(self.source_b)[0]
        # B's task id must not resolve when asked for it inside A's sub-process.
        with self.assertRaises(TaskNotFoundException):
            self.workflow.get_task_instance(b_task.id, self.source_a)
        # The correctly scoped lookup resolves to the exact same task object.
        self.assertIs(b_task, self.workflow.get_task_instance(b_task.id, self.source_b))

    def test_unknown_identity_inside_real_subprocess_is_missing(self):
        with self.assertRaises(TaskNotFoundException):
            self.workflow.get_task_instance(uuid4(), self.source_b)

    def test_unknown_source_is_missing(self):
        with self.assertRaises(TaskNotFoundException):
            self.workflow.get_task_instance(uuid4(), uuid4())

    def test_top_level_lookup_ignores_subprocesses(self):
        # source None restricts results to the top workflow, even though reviews live in sub-processes.
        self.assertEqual([], self.workflow.get_tasks(spec_name='review', source_task_id=None))
        # A top level task is still reachable.
        top_tasks = self.workflow.get_tasks(spec_name='split', source_task_id=None)
        self.assertEqual(1, len(top_tasks))
        self.assertIsNone(top_tasks[0].source_task_id)

    def test_result_matches_original_read_entry(self):
        # Every result handed back by the scoped query can be re-read through the standard entry.
        for source in (self.source_a, self.source_b):
            task = self.reviews(source)[0]
            self.assertIs(task, self.workflow.get_task_from_id(task.id))
            self.assertIs(task, self.workflow.get_task_instance(task.id, source))

    def test_result_does_not_depend_on_subprocess_dict_order(self):
        # Reverse the internal sub-process mapping and confirm scoped results are unchanged:
        # callers must not rely on the order the dictionary happens to be traversed in.
        expected_b = self.reviews(self.source_b)[0].id
        expected_a = self.reviews(self.source_a)[0].id
        reordered = dict(reversed(list(self.workflow.subprocesses.items())))
        self.workflow.subprocesses.clear()
        self.workflow.subprocesses.update(reordered)
        self.assertEqual(expected_b, self.reviews(self.source_b)[0].id)
        self.assertEqual(expected_a, self.reviews(self.source_a)[0].id)
        b_task = self.workflow.get_tasks(spec_name='review', source_task_id=self.source_b)[0]
        self.assertIs(b_task, self.workflow.get_task_instance(b_task.id, self.source_b))

    def test_identity_survives_serialization(self):
        a_task = self.reviews(self.source_a)[0]
        b_task = self.reviews(self.source_b)[0]
        a_task.set_data(receipt='A')
        a_task.run()
        self.workflow.do_engine_steps()
        self.roundtrip()
        # B keeps the same id and stays ready; A's completed receipt is still readable.
        b_restored = self.workflow.get_task_instance(b_task.id, self.source_b)
        self.assertEqual(TaskState.READY, b_restored.state)
        self.assertEqual(b_task.id, self.reviews(self.source_b)[0].id)
        with self.assertRaises(TaskNotFoundException):
            self.workflow.get_task_instance(b_task.id, self.source_a)

    def test_reopen_only_this_review_keeps_other_subprocess_intact(self):
        # Complete A, then reopen A only. B must be completely unaffected.
        a_task = self.reviews(self.source_a)[0]
        b_task = self.reviews(self.source_b)[0]
        a_task.set_data(receipt='A-round-1')
        a_task.run()
        self.workflow.do_engine_steps()
        self.workflow.reset_from_task_id(a_task.id)
        self.workflow.do_engine_steps()
        # A is ready again, with a verifiable parent (source) and the same open round location.
        reopened_a = self.reviews(self.source_a)
        self.assertEqual(1, len(reopened_a))
        self.assertEqual(self.source_a, reopened_a[0].source_task_id)
        # B's identity and ready state do not move.
        self.assertEqual(b_task.id, self.reviews(self.source_b)[0].id)
        self.assertEqual(TaskState.READY, self.workflow.get_task_instance(b_task.id, self.source_b).state)

    def test_reopen_identity_survives_serialization_and_keeps_b_intact(self):
        a_task = self.reviews(self.source_a)[0]
        b_task = self.reviews(self.source_b)[0]
        a_task.set_data(receipt='A-round-1')
        a_task.run()
        self.workflow.do_engine_steps()
        self.workflow.reset_from_task_id(a_task.id)
        self.workflow.do_engine_steps()
        reopened_id = self.reviews(self.source_a)[0].id

        self.roundtrip()

        # Walking by parent instance after restore still yields A's open todo ...
        reopened_a = self.workflow.get_tasks(
            state=TaskState.READY, manual=True, spec_name='review', source_task_id=self.source_a)
        self.assertEqual(1, len(reopened_a))
        self.assertEqual(reopened_id, reopened_a[0].id)
        self.assertEqual(self.source_a, reopened_a[0].source_task_id)
        # ... and B's identity and ready state are unchanged.
        b_restored = self.reviews(self.source_b)
        self.assertEqual(1, len(b_restored))
        self.assertEqual(b_task.id, b_restored[0].id)
        self.assertEqual(TaskState.READY, b_restored[0].state)
        # The two same-name todos remain independently addressable after restore.
        self.assertNotEqual(reopened_id, b_task.id)

    def test_distinct_instances_keep_distinct_receipts(self):
        # Two same-name tasks in different sub-processes never overwrite each other's data.
        a_task = self.reviews(self.source_a)[0]
        b_task = self.reviews(self.source_b)[0]
        a_task.set_data(receipt='receipt-A')
        b_task.set_data(receipt='receipt-B')
        self.assertEqual('receipt-A', self.sub_a.get_task_from_id(a_task.id).data['receipt'])
        self.assertEqual('receipt-B', self.sub_b.get_task_from_id(b_task.id).data['receipt'])


class NestedTaskInstanceSourceTest(unittest.TestCase):
    """Source scoping must work when the matching tasks live in nested sub-processes."""

    def setUp(self):
        top, subprocesses = make_nested_processes()
        self.workflow = BpmnWorkflow(top, subprocesses)
        self.workflow.do_engine_steps()
        containers = {
            t.task_spec.name: t for t in self.workflow.get_tasks()
            if t.task_spec.name in ('a', 'b')
        }
        self.inner_source = {}
        for name, container in containers.items():
            outer = self.workflow.get_subprocess(container)
            nested_task = outer.get_next_task(spec_name='nested')
            inner = self.workflow.get_subprocess(nested_task)
            self.inner_source[name] = inner.parent_task_id

    def test_nested_scope_returns_only_its_branch(self):
        for name in ('a', 'b'):
            tasks = self.workflow.get_tasks(
                state=TaskState.READY, manual=True, spec_name='do',
                source_task_id=self.inner_source[name])
            self.assertEqual(1, len(tasks))
            self.assertEqual(self.inner_source[name], tasks[0].source_task_id)

    def test_nested_aggregate_returns_both(self):
        tasks = self.workflow.get_tasks(state=TaskState.READY, manual=True, spec_name='do')
        self.assertEqual(2, len(tasks))
        self.assertEqual(set(self.inner_source.values()), {t.source_task_id for t in tasks})

    def test_nested_top_level_excludes_subprocesses(self):
        self.assertEqual([], self.workflow.get_tasks(spec_name='do', source_task_id=None))

    def test_nested_cross_branch_identity_is_missing(self):
        do_a = self.workflow.get_tasks(
            state=TaskState.READY, manual=True, spec_name='do',
            source_task_id=self.inner_source['a'])[0]
        with self.assertRaises(TaskNotFoundException):
            self.workflow.get_task_instance(do_a.id, self.inner_source['b'])

    def test_nested_scoped_lookup_resolves_exact_task(self):
        do_a = self.workflow.get_tasks(
            state=TaskState.READY, manual=True, spec_name='do',
            source_task_id=self.inner_source['a'])[0]
        self.assertIs(do_a, self.workflow.get_task_instance(do_a.id, self.inner_source['a']))


def suite():
    loader = unittest.TestLoader()
    return unittest.TestSuite([
        loader.loadTestsFromTestCase(TaskInstanceSourceTest),
        loader.loadTestsFromTestCase(NestedTaskInstanceSourceTest),
    ])


if __name__ == '__main__':
    unittest.TextTestRunner(verbosity=2).run(suite())
