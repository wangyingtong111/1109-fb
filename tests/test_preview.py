import asyncio
from dataclasses import dataclass

import pytest

from statemachine import HistoryState
from statemachine import PreviewResult
from statemachine import State
from statemachine import StateChart
from statemachine.orderedset import OrderedSet


class Approval(StateChart):
    materials = State("材料待看", initial=True)
    review = State("复核")
    completed = State("已完结", final=True)

    submit = materials.to(review, cond="materials_ok")
    review.to(completed, cond="all_ok")

    def materials_ok(self):
        raise AssertionError("preview must not run the guard")

    def all_ok(self):
        raise AssertionError("preview must not run the guard")


class ExternalQuery(StateChart):
    materials = State("材料待看", initial=True)
    review = State("复核")
    completed = State("已完结", final=True)

    submit = materials.to(review)
    review.to(completed, cond="external_ok")

    def external_ok(self):
        raise AssertionError("preview must not run an external query")


class ParallelFlow(StateChart):
    class job(State.Compound):
        class regions(State.Parallel):
            class left(State.Compound):
                l1 = State(initial=True)
                l2 = State()

            class right(State.Compound):
                r1 = State(initial=True)
                r2 = State()

        advance = regions.left.l1.to(regions.left.l2) | regions.right.r1.to(
            regions.right.r2
        )

    done = State("done", final=True)
    close = job.to(done)


class WithHistory(StateChart):
    class mode(State.Compound):
        a = State(initial=True)
        b = State()
        h = HistoryState()
        switch = a.to(b)

    outside = State()
    leave = mode.to(outside)
    resume = outside.to(mode.h)


@dataclass
class Flags:
    materials_ok: bool = True
    all_ok: bool = True
    external_ok: bool = True
    state: object = None


class RecordingApproval(StateChart):
    materials = State("材料待看", initial=True)
    review = State("复核")
    completed = State("已完结", final=True)

    submit = materials.to(review, cond="materials_ok")
    review.to(completed, cond="all_ok")

    def __init__(self, *args, **kwargs):
        self.trace = []
        super().__init__(*args, **kwargs)

    def materials_ok(self):
        return self.model.materials_ok

    def all_ok(self):
        return self.model.all_ok

    def on_exit_state(self, state):
        self.trace.append(("exit", state.id))

    def on_enter_state(self, state):
        self.trace.append(("enter", state.id))

    def on_transition(self, source, target):
        self.trace.append(("transition", source.id, target.id))


def test_preview_enters_review_then_runs_eventless_completion():
    sm = Approval()
    before = list(sm.configuration_values)

    plan = sm.preview(
        "submit",
        conditions={"materials_ok": True, "all_ok": True},
    )

    assert plan.status == "complete"
    assert plan.pending == []
    assert [step.event for step in plan.steps] == ["submit", None]
    assert [step.automatic for step in plan.steps] == [False, True]
    assert plan.steps[0].exit_states == ["materials"]
    assert plan.steps[0].enter_states == ["review"]
    assert plan.steps[1].exit_states == ["review"]
    assert plan.steps[1].enter_states == ["completed"]
    assert plan.entered == ["review", "completed"]
    assert plan.configuration_ids == ["completed"]
    assert sm.configuration_values == OrderedSet(before)
    assert str(plan).startswith("start: materials")


def test_external_query_is_pending_until_its_value_is_supplied():
    sm = ExternalQuery()

    plan = sm.preview("submit")

    assert plan.status == "pending"
    assert plan.configuration_ids == ["review"]
    assert plan.steps[0].entered == ["review"]
    pending = plan.pending[0]
    assert pending.conditions == ("external_ok",)
    assert pending.would_continue_if == {"external_ok": True}
    assert pending.step == 2
    assert pending.source.id == "review"
    assert pending.target.id == "completed"
    assert pending.location == {
        "step": 2,
        "event": None,
        "state": "review",
        "source": "review",
        "target": "completed",
        "automatic": True,
    }
    assert pending["conditions"] == ["external_ok"]
    assert pending.get("source") == "review"
    assert "external_ok" in pending.message
    assert sm.configuration_values == OrderedSet(["materials"])


@pytest.mark.parametrize(
    ("value", "expected_configuration", "expected_steps"),
    [
        (True, ["completed"], 2),
        (False, ["review"], 1),
    ],
)
def test_external_query_value_continues_or_stops(value, expected_configuration, expected_steps):
    sm = ExternalQuery()

    plan = sm.preview("submit", conditions={"external_ok": value})

    assert plan.status == "complete"
    assert plan.pending == []
    assert plan.configuration_ids == expected_configuration
    assert len(plan.steps) == expected_steps
    assert sm.configuration_values == OrderedSet(["materials"])


def test_parallel_regions_and_ancestor_exits_keep_engine_order():
    sm = ParallelFlow()
    before = list(sm.configuration_values)
    history = {key: list(value) for key, value in sm.history_values.items()}
    queues = (
        sm._engine.external_queue.queue.qsize(),
        sm._engine.internal_queue.queue.qsize(),
    )

    plan = sm.preview("advance")

    assert plan.configuration_ids == ["job", "regions", "left", "right", "l2", "r2"]
    assert plan.steps[0].exited == ["r1", "l1"]
    assert plan.steps[0].entered == ["l2", "r2"]
    assert len(plan.steps[0].transitions) == 2
    assert sm.configuration_values == OrderedSet(before)

    close = sm.preview("close")
    assert close.steps[0].exited == ["r1", "l1", "right", "left", "regions", "job"]
    assert close.steps[0].entered == ["done"]
    assert close.configuration_ids == ["done"]

    assert sm.configuration_values == OrderedSet(before)
    assert sm.history_values == history
    assert (
        sm._engine.external_queue.queue.qsize(),
        sm._engine.internal_queue.queue.qsize(),
    ) == queues


def test_repeated_previews_do_not_change_configuration_history_queues_or_inputs():
    sm = Approval()
    conditions = {"materials_ok": True, "all_ok": True}
    conditions_before = dict(conditions)
    configuration = list(sm.configuration_values)
    history = {key: list(value) for key, value in sm.history_values.items()}
    queues = (
        sm._engine.external_queue.queue.qsize(),
        sm._engine.internal_queue.queue.qsize(),
    )
    model_state = sm.model.state

    first = sm.preview("submit", inputs=conditions)
    second = sm.preview("submit", inputs=conditions)
    third = sm.preview("submit", inputs=conditions)

    assert first.to_dict() == second.to_dict() == third.to_dict()
    assert conditions == conditions_before
    assert list(sm.configuration_values) == configuration
    assert sm.history_values == history
    assert sm.model.state == model_state
    assert (
        sm._engine.external_queue.queue.qsize(),
        sm._engine.internal_queue.queue.qsize(),
    ) == queues


def test_preview_uses_recorded_history_from_a_private_copy():
    sm = WithHistory()
    sm.send("switch")
    sm.send("leave")
    before = {key: list(value) for key, value in sm.history_values.items()}
    configuration = list(sm.configuration_values)

    plan = sm.preview("resume")

    assert plan.configuration_ids == ["mode", "b"]
    assert sm.history_values == before
    assert list(sm.configuration_values) == configuration


def test_preview_trace_matches_a_real_run_on_an_independent_instance():
    preview_sm = RecordingApproval(model=Flags())
    plan = preview_sm.preview(
        "submit",
        conditions={"materials_ok": True, "all_ok": True},
    )

    real_sm = RecordingApproval(model=Flags())
    real_sm.trace.clear()
    real_sm.send("submit")

    preview_trace = []
    for record in plan.execution_trace:
        if record["action"] == "transition":
            preview_trace.append((record["action"], record["source"], record["target"]))
        else:
            preview_trace.append((record["action"], record["state"]))
    assert preview_trace == real_sm.trace
    assert plan.configuration_ids == list(real_sm.configuration_values)
    assert preview_sm.configuration_values == OrderedSet(["materials"])
    assert preview_sm.model.state == "materials"


def test_preview_short_circuits_an_unneeded_condition():
    class Expression(StateChart):
        s1 = State(initial=True)
        s2 = State(final=True)

        go = s1.to(s2, cond="known_false and external_query")

        def known_false(self):
            raise AssertionError("preview must not run the guard")

        def external_query(self):
            raise AssertionError("preview must not run the callback")

    sm = Expression()

    plan = sm.preview("go", conditions={"known_false": False})

    assert plan.status == "complete"
    assert plan.pending == []
    assert plan.steps == []
    assert plan.configuration_ids == ["s1"]


def test_preview_reports_unless_as_needing_a_false_value():
    class Unless(StateChart):
        s1 = State(initial=True)
        s2 = State(final=True)

        go = s1.to(s2, cond="allowed", unless="blocked")

        def allowed(self):
            raise AssertionError("preview must not run the guard")

        def blocked(self):
            raise AssertionError("preview must not run the guard")

    plan = Unless().preview("go", conditions={"allowed": True})

    assert plan.status == "pending"
    assert plan.pending[0].conditions == ("blocked",)
    assert plan.pending[0].would_continue_if == {"blocked": False}


def test_expression_forms_are_evaluated_from_inputs():
    class Expressions(StateChart):
        s1 = State(initial=True)
        s2 = State(final=True)
        s3 = State(final=True)
        s4 = State(final=True)
        s5 = State(final=True)
        s6 = State(final=True)

        or_go = s1.to(s2, cond="left or right")
        not_go = s1.to(s3, cond="not blocked")
        compare_go = s1.to(s4, cond="10 <= amount < 20")
        in_go = s1.to(s5, cond="In('s1')")
        const_go = s1.to(s6, cond="1 == 1")

        def left(self):
            raise AssertionError("preview must not run the guard")

        def right(self):
            raise AssertionError("preview must not run the guard")

        def blocked(self):
            raise AssertionError("preview must not run the guard")

        def amount(self):
            raise AssertionError("preview must not run the guard")

    sm = Expressions()

    assert sm.preview("or_go", conditions={"left": True}).configuration_ids == ["s2"]
    assert sm.preview("not_go", conditions={"blocked": False}).configuration_ids == ["s3"]
    assert sm.preview("compare_go", conditions={"amount": 15}).configuration_ids == ["s4"]
    assert sm.preview("compare_go", conditions={"amount": 25}).steps == []
    assert sm.preview("in_go").configuration_ids == ["s5"]
    assert sm.preview("const_go").configuration_ids == ["s6"]
    assert sm.configuration_values == OrderedSet(["s1"])


def test_callable_guard_uses_its_name_as_the_explicit_input():
    class CallableGuard(StateChart):
        s1 = State(initial=True)
        s2 = State(final=True)

        def allowed(self):
            raise AssertionError("preview must not run the guard")

        go = s1.to(s2, cond=allowed)

    sm = CallableGuard()

    assert sm.preview("go").pending[0].conditions == ["allowed"]
    assert sm.preview("go", conditions={"allowed": True}).configuration_ids == ["s2"]


def test_child_final_state_schedules_done_event_without_mutating_the_machine():
    class DoneFlow(StateChart):
        class parent(State.Compound):
            a = State(initial=True)
            b = State(final=True)
            finish = a.to(b)

        done = State(final=True)
        done_state_parent = parent.to(done)

    sm = DoneFlow()

    plan = sm.preview("finish")

    assert [step.event for step in plan.steps] == ["finish", "done.state.parent"]
    assert plan.steps[0].emitted_events == ["done.state.parent"]
    assert plan.configuration_ids == ["done"]
    assert plan.terminated is True
    assert sm.configuration_values == OrderedSet(["parent", "a"])


def test_preview_step_limit_is_reported_as_pending():
    class Loop(StateChart):
        a = State(initial=True)
        b = State()
        c = State()

        go = a.to(b)
        b.to(c)
        c.to(b)

    plan = Loop().preview("go", max_steps=3)

    assert plan.status == "pending"
    assert plan.pending[0].reason == "step_limit"
    assert len(plan.steps) == 3


def test_conditions_can_be_an_iterable_or_a_string():
    sm = Approval()

    from_names = sm.preview("submit", ["materials_ok", "all_ok"])
    from_string = sm.preview("submit", "materials_ok")

    assert from_names.status == "complete"
    assert from_string.status == "pending"
    assert from_string.pending[0].conditions == ("all_ok",)


def test_condition_source_aliases_and_invalid_conditions():
    sm = Approval()

    plan = sm.preview(
        "submit",
        inputs={"materials_ok": True},
        data={"all_ok": True},
    )

    assert plan.status == "complete"
    with pytest.raises(TypeError):
        sm.preview("submit", 42)


def test_result_and_step_support_mapping_sequence_and_alias_access():
    sm = Approval()
    plan = sm.preview("submit", materials_ok=True, all_ok=True)

    assert isinstance(plan, PreviewResult)
    assert len(plan) == 2
    assert list(plan) == plan.steps
    assert plan[0] is plan.steps[0]
    assert plan[0:2] == plan.steps
    assert plan["status"] == "complete"
    assert plan.get("entered") == ["review", "completed"]
    assert "steps" in plan
    assert dict(plan)["configuration"] == ["completed"]
    assert repr(plan).startswith("PreviewResult(")
    assert plan.trace is plan.steps
    assert plan.plan is plan.steps
    assert plan.trace_records == plan.execution_trace
    assert plan.explanation == str(plan)

    step = plan.steps[0]
    assert step["event"] == "submit"
    assert step.get("exited") == ["materials"]
    assert step.description.startswith("submit: materials -> review")
    assert plan.steps[1].is_automatic is True
    assert plan.steps[1].configuration_values == OrderedSet(["completed"])
    assert plan.automatic_steps == [plan.steps[1]]
    assert plan.selected_transition is plan.steps[0].transition
    assert plan.selected_transitions == plan.transitions


def test_preview_result_can_be_awaited():
    sm = Approval()

    async def run():
        return await sm.simulate("submit", materials_ok=True, all_ok=True)

    plan = asyncio.run(run())

    assert plan.status == "complete"


def test_preview_aliases_are_read_only_and_explain_the_same_plan():
    sm = Approval()
    conditions = {"materials_ok": True, "all_ok": True}

    for name in ("preview", "preview_event", "simulate", "dry_run", "explain", "plan"):
        plan = getattr(sm, name)("submit", conditions)
        assert plan.configuration_ids == ["completed"]
        assert sm.configuration_values == OrderedSet(["materials"])
