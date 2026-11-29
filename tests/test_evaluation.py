"""Tests for the trial-evaluation (dry-run) inspection API.

The API explains, without executing any transition, why an event button is
available or not. Each candidate transition is classified as satisfied,
unsatisfied, missing a required evaluation parameter, or failed inside its
guard. These tests run the same scenarios on both the sync and async engines
through the ``sm_runner`` fixture.
"""

from inspect import isawaitable

from statemachine import GuardStatus
from statemachine import State
from statemachine import StateChart
from statemachine.evaluation import EventEvaluation
from statemachine.evaluation import GuardEvaluation


def _ids(report: EventEvaluation) -> list[str]:
    return [item.status.value for item in report.evaluations]


async def _maybe(value):
    return await value if isawaitable(value) else value


class TestSingleTransition:
    async def test_satisfied_guard_allows_event(self, sm_runner):
        class Machine(StateChart):
            s0 = State(initial=True)
            s1 = State(final=True)

            go = s0.to(s1, cond="is_ready")

            def is_ready(self):
                return True

        sm = await sm_runner.start(Machine)
        report = await _maybe(sm.evaluate_event("go"))
        assert isinstance(report, EventEvaluation)
        assert report.id == "go"
        assert report.allowed is True
        assert report.reason is None
        assert _ids(report) == ["satisfied"]
        assert report.selected.target is Machine.s1

    async def test_unsatisfied_guard_reports_unmet_condition(self, sm_runner):
        class Machine(StateChart):
            s0 = State(initial=True)
            s1 = State(final=True)

            go = s0.to(s1, cond="is_ready")

            def is_ready(self):
                return False

        sm = await sm_runner.start(Machine)
        report = await _maybe(sm.evaluate_event("go"))
        assert report.allowed is False
        assert report.selected is None
        assert report.reason == GuardStatus.UNSATISFIED.value
        assert _ids(report) == ["unsatisfied"]
        assert report.unsatisfied and not report.errors

    async def test_missing_required_parameter_is_distinct(self, sm_runner):
        class Machine(StateChart):
            s0 = State(initial=True)
            s1 = State(final=True)

            approve = s0.to(s1, cond="has_credentials")

            def has_credentials(self, credentials):
                return bool(credentials)

        sm = await sm_runner.start(Machine)
        report = await _maybe(sm.evaluate_event("approve"))
        assert report.allowed is False
        assert report.reason == GuardStatus.MISSING_PARAMETER.value
        assert len(report.missing_parameters) == 1
        evaluation = report.missing_parameters[0]
        assert isinstance(evaluation, GuardEvaluation)
        assert isinstance(evaluation.error, TypeError)
        assert "credentials" in str(evaluation.error)

        report_ok = await _maybe(
            sm.evaluate_event("approve", credentials={"token": "x"})
        )
        assert report_ok.allowed is True
        assert _ids(report_ok) == ["satisfied"]

    async def test_guard_runtime_error_is_distinct_from_missing_parameter(
        self, sm_runner
    ):
        class Machine(StateChart):
            s0 = State(initial=True)
            s1 = State(final=True)

            go = s0.to(s1, cond="broken")

            def broken(self):
                raise RuntimeError("boom")

        sm = await sm_runner.start(Machine)
        report = await _maybe(sm.evaluate_event("go"))
        assert report.allowed is False
        assert report.reason == GuardStatus.ERROR.value
        assert len(report.errors) == 1
        evaluation = report.errors[0]
        assert isinstance(evaluation.error, RuntimeError)
        assert str(evaluation.error) == "boom"

    async def test_missing_parameter_and_other_error_are_not_confused(
        self, sm_runner
    ):
        class Machine(StateChart):
            s0 = State(initial=True)
            s1 = State(final=True)
            s2 = State(final=True)

            needs_arg = s0.to(s1, cond="needs")
            broken = s0.to(s2, cond="boom")

            def needs(self, value):
                return bool(value)

            def boom(self):
                raise ValueError("nope")

        sm = await sm_runner.start(Machine)
        needs_arg = await _maybe(sm.evaluate_event("needs_arg"))
        broken = await _maybe(sm.evaluate_event("broken"))
        assert needs_arg.missing_parameters and not needs_arg.errors
        assert broken.errors and not broken.missing_parameters


class TestMultipleCandidates:
    async def test_first_candidate_missing_second_allowed_keeps_both(
        self, sm_runner
    ):
        """The approval workflow from the requirement."""

        class Approval(StateChart):
            pending = State(initial=True)
            review = State()
            done = State(final=True)

            approve = (
                pending.to(done, cond="has_credentials")
                | pending.to(review, cond="can_review")
            )
            finish = review.to(done)

            def has_credentials(self, credentials):
                return bool(credentials)

            def can_review(self):
                return True

        sm = await sm_runner.start(Approval)
        report = await _maybe(sm.evaluate_event("approve"))

        assert report.allowed is True
        assert report.reason is None
        assert _ids(report) == ["missing_parameter", "satisfied"]

        assert len(report.missing_parameters) == 1
        assert isinstance(report.missing_parameters[0].error, TypeError)

        assert report.selected.target is Approval.review
        assert report.satisfied[0].target is Approval.review

    async def test_unsatisfied_then_satisfied_selects_second(self, sm_runner):
        class Machine(StateChart):
            s0 = State(initial=True)
            s1 = State()
            s2 = State(final=True)

            go = s0.to(s1, cond="off") | s0.to(s2, cond="on")
            back = s1.to(s0)

            def off(self):
                return False

            def on(self):
                return True

        sm = await sm_runner.start(Machine)
        report = await _maybe(sm.evaluate_event("go"))
        assert _ids(report) == ["unsatisfied", "satisfied"]
        assert report.selected.target is Machine.s2

    async def test_error_on_first_candidate_does_not_block_second(self, sm_runner):
        class Machine(StateChart):
            s0 = State(initial=True)
            s1 = State()
            s2 = State(final=True)

            go = s0.to(s1, cond="boom") | s0.to(s2, cond="fine")
            back = s1.to(s0)

            def boom(self):
                raise RuntimeError("boom")

            def fine(self):
                return True

        sm = await sm_runner.start(Machine)
        report = await _maybe(sm.evaluate_event("go"))
        assert report.allowed is True
        assert _ids(report) == ["error", "satisfied"]
        assert len(report.errors) == 1
        assert report.selected.target is Machine.s2

    async def test_all_candidates_unsatisfied_reports_each(self, sm_runner):
        class Machine(StateChart):
            s0 = State(initial=True)
            s1 = State(final=True)
            s2 = State(final=True)

            go = s0.to(s1, cond="a") | s0.to(s2, cond="b")

            def a(self):
                return False

            def b(self):
                return False

        sm = await sm_runner.start(Machine)
        report = await _maybe(sm.evaluate_event("go"))
        assert report.allowed is False
        assert report.reason == "unsatisfied"
        assert _ids(report) == ["unsatisfied", "unsatisfied"]
        assert len(report.unsatisfied) == 2


class TestNoSideEffects:
    async def test_only_guards_run_no_actions_or_entry_exit(self, sm_runner):
        calls = []

        class Machine(StateChart):
            s0 = State(initial=True, enter="enter_s0", exit="exit_s0")
            s1 = State(final=True, enter="enter_s1")

            go = s0.to(
                s1,
                cond="guard",
                validators="validator",
                before="before_go",
                on="on_go",
                after="after_go",
            )

            def guard(self):
                calls.append("guard")
                return True

            def validator(self):
                calls.append("validator")

            def before_go(self):
                calls.append("before")

            def on_go(self):
                calls.append("on")

            def after_go(self):
                calls.append("after")

            def enter_s0(self):
                calls.append("enter_s0")

            def exit_s0(self):
                calls.append("exit_s0")

            def enter_s1(self):
                calls.append("enter_s1")

        sm = await sm_runner.start(Machine)
        calls.clear()
        report = await _maybe(sm.evaluate_event("go"))
        assert report.allowed is True
        assert calls == ["guard"]
        assert sm.current_state_value == "s0"

    async def test_repeated_trial_does_not_change_state(self, sm_runner):
        class Machine(StateChart):
            s0 = State(initial=True)
            s1 = State(final=True)

            go = s0.to(s1, cond="is_ready", on="on_go")
            ran = False

            def is_ready(self):
                return True

            def on_go(self):
                type(self).ran = True

        sm = await sm_runner.start(Machine)
        for _ in range(3):
            report = await _maybe(sm.evaluate_event("go"))
            assert report.allowed is True
        assert sm.current_state_value == "s0"
        assert Machine.ran is False


class TestSelectionPriority:
    async def test_selected_candidate_matches_real_send(self, sm_runner):
        """The first satisfied candidate in engine order is what send() takes."""

        class Machine(StateChart):
            s0 = State(initial=True)
            s1 = State()
            s2 = State()
            s3 = State(final=True)

            go = (
                s0.to(s1, cond="c1")
                | s0.to(s2, cond="c2")
                | s0.to(s3, cond="c3")
            )
            back = s1.to(s0) | s2.to(s0)

            def c1(self):
                return False

            def c2(self):
                return True

            def c3(self):
                return True

        sm = await sm_runner.start(Machine)
        report = await _maybe(sm.evaluate_event("go"))
        dry_target = report.selected.target
        await sm_runner.send(sm, "go")
        assert sm.current_state_value == dry_target.value
        assert dry_target is Machine.s2

    async def test_short_circuits_after_first_satisfied_candidate(self, sm_runner):
        """Candidates after the first satisfied one are never evaluated."""

        evaluations = []

        class Machine(StateChart):
            s0 = State(initial=True)
            s1 = State()
            s2 = State(final=True)

            go = s0.to(s1, cond="first") | s0.to(s2, cond="second")
            back = s1.to(s0)

            def first(self):
                evaluations.append("first")
                return True

            def second(self):
                evaluations.append("second")
                return True

        sm = await sm_runner.start(Machine)
        report = await _maybe(sm.evaluate_event("go"))
        assert evaluations == ["first"]
        assert len(report.evaluations) == 1
        assert report.selected.target is Machine.s1


class TestBatchEvaluation:
    async def test_evaluate_events_covers_all_reachable_events(self, sm_runner):
        class Machine(StateChart):
            s0 = State(initial=True)
            s1 = State(final=True)
            s2 = State(final=True)

            go = s0.to(s1, cond="on_guard")
            stop = s0.to(s2, cond="off_guard")

            def on_guard(self):
                return True

            def off_guard(self):
                return False

        sm = await sm_runner.start(Machine)
        reports = await _maybe(sm.evaluate_events())
        by_id = {report.id: report for report in reports}
        assert set(by_id) == {"go", "stop"}
        assert by_id["go"].allowed is True
        assert by_id["stop"].allowed is False
        assert by_id["stop"].reason == "unsatisfied"

    async def test_enabled_events_keeps_permissive_contract(self, sm_runner):
        """enabled_events still lists an event whose guard raises or lacks args."""

        class Machine(StateChart):
            s0 = State(initial=True)
            s1 = State(final=True)
            s2 = State(final=True)
            s3 = State(final=True)

            good = s0.to(s1, cond="good_guard")
            broken = s0.to(s2, cond="broken_guard")
            needy = s0.to(s3, cond="needy_guard")

            def good_guard(self):
                return True

            def broken_guard(self):
                raise RuntimeError("boom")

            def needy_guard(self, value):
                return bool(value)

        sm = await sm_runner.start(Machine)
        enabled = await _maybe(sm.enabled_events())
        assert sorted(event.id for event in enabled) == [
            "broken",
            "good",
            "needy",
        ]

        precise = await _maybe(sm.evaluate_event("broken"))
        assert precise.enabled is True
        assert precise.allowed is False
        assert precise.reason == "error"


class TestUnless:
    async def test_unless_guard_unsatisfied_when_truthy(self, sm_runner):
        class Machine(StateChart):
            s0 = State(initial=True)
            s1 = State(final=True)

            go = s0.to(s1, unless="is_blocked")

            def is_blocked(self):
                return True

        sm = await sm_runner.start(Machine)
        report = await _maybe(sm.evaluate_event("go"))
        assert report.allowed is False
        assert _ids(report) == ["unsatisfied"]


class TestEdgeCases:
    async def test_final_state_has_no_candidates(self, sm_runner):
        class Machine(StateChart):
            s0 = State(initial=True)
            s1 = State(final=True)

            go = s0.to(s1)

        sm = await sm_runner.start(Machine)
        await sm_runner.send(sm, "go")
        report = await _maybe(sm.evaluate_event("go"))
        assert report.evaluations == []
        assert report.allowed is False
        assert report.selected is None
        assert (await _maybe(sm.evaluate_events())) == []

    async def test_multiple_event_ids_each_get_a_report(self, sm_runner):
        class Machine(StateChart):
            s0 = State(initial=True)
            s1 = State(final=True)

            error_foo = s0.to(s1)

        sm = await sm_runner.start(Machine)
        reports = await _maybe(sm.evaluate_events())
        by_id = {report.id: report for report in reports}
        assert set(by_id) == {"error_foo", "error.foo"}
        for report in reports:
            assert report.allowed is True
            assert _ids(report) == ["satisfied"]

    async def test_targetless_transition_reports_none_target(self, sm_runner):
        class Machine(StateChart):
            s0 = State(initial=True)

            ping = s0.to(None, cond="ok")

            def ok(self):
                return True

        sm = await sm_runner.start(Machine)
        report = await _maybe(sm.evaluate_event("ping"))
        assert report.allowed is True
        assert report.selected.target is None
