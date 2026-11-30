"""One sendable event listed once across the parallel regions that all handle it.

Two review regions (material and fee) declare the same ``submit`` event. The caller must see
each event that can actually be sent exactly once, while a single send broadcasts to every
region whose active state and guards enable it. Deduplication is a display/list concern only:
it must not change broadcast, callback order, or the corrective transition owned by one region.

Theme: a grant application reviewed on parallel tracks.
"""

from inspect import isawaitable

import pytest
from statemachine.exceptions import TransitionNotAllowed

from statemachine import State
from statemachine import StateChart


class ReviewModel:
    def __init__(self, material_allowed=True, fee_allowed=True):
        self.material_allowed = material_allowed
        self.fee_allowed = fee_allowed
        self.calls = []

    def material_guard(self):
        return self.material_allowed

    def fee_guard(self):
        return self.fee_allowed

    def before_submit(self, event, source, target, **kwargs):
        self.calls.append(("before", source.id, target.id))

    def on_submit(self, event, source, target, **kwargs):
        self.calls.append(("on", source.id, target.id))

    def after_submit(self, event, source, target, **kwargs):
        self.calls.append(("after", source.id, target.id))


class ParallelReview(StateChart):
    """Two regions handle ``submit`` independently, each behind its own guard."""

    class review(State.Parallel):
        class material(State.Compound):
            draft = State(initial=True)
            submitted = State(final=True)

            submit = draft.to(submitted, cond="material_guard")

        class fee(State.Compound):
            entry = State(initial=True)
            filed = State(final=True)

            submit = entry.to(filed, cond="fee_guard")


class ScopedReview(StateChart):
    """A nested parallel region and an ancestor compound share the event name.

    The leaf regions own their own ``submit`` while active; the ancestor compound's same-named
    action only becomes reachable once the parallel has been left.
    """

    class process(State.Compound):
        start = State(initial=True)
        done = State(final=True)

        class work(State.Parallel):
            class material(State.Compound):
                draft = State(initial=True)
                submitted = State(final=True)

                submit = draft.to(submitted)

            class fee(State.Compound):
                entry = State(initial=True)
                filed = State(final=True)

                submit = entry.to(filed)

        submit = work.to(done)

    begin = process.start.to(process.work)


async def awaited(result):
    if isawaitable(result):
        result = await result
    return result


@pytest.mark.timeout(5)
class TestParallelEventDeduplication:
    async def test_pending_event_is_listed_once_while_two_regions_wait(self, sm_runner):
        """Two regions pending on ``submit`` expose a single action to the caller."""
        sm = await sm_runner.start(ParallelReview, model=ReviewModel())

        assert [event.id for event in sm.allowed_events] == ["submit"]
        assert [event.id for event in await awaited(sm.enabled_events())] == ["submit"]

    async def test_one_send_broadcasts_to_every_eligible_region(self, sm_runner):
        """A single ``submit`` advances both regions to their own targets."""
        model = ReviewModel()
        sm = await sm_runner.start(ParallelReview, model=model)

        await sm_runner.send(sm, "submit")

        values = set(sm.configuration_values)
        assert {"review", "material", "submitted", "fee", "filed"} <= values
        assert "draft" not in values
        assert "entry" not in values

        # Each region keeps its own transition callbacks; the event itself ran once per region
        # in document order, grouped by callback phase.
        assert model.calls == [
            ("before", "draft", "submitted"),
            ("before", "entry", "filed"),
            ("on", "draft", "submitted"),
            ("on", "entry", "filed"),
            ("after", "draft", "submitted"),
            ("after", "entry", "filed"),
        ]

        # Once both regions are final there is nothing left to submit.
        assert sm.allowed_events == []
        assert await awaited(sm.enabled_events()) == []

    async def test_guard_rejecting_one_region_keeps_the_action_for_the_other(self, sm_runner):
        """The fee guard refuses while the material guard passes: ``submit`` stays actionable
        and explains it can still advance the material region."""
        model = ReviewModel(material_allowed=True, fee_allowed=False)
        sm = await sm_runner.start(ParallelReview, model=model)

        allowed = sm.allowed_events
        assert [event.id for event in allowed] == ["submit"]
        enabled = await awaited(sm.enabled_events())
        assert [event.id for event in enabled] == ["submit"]

        await sm_runner.send(sm, "submit")

        values = set(sm.configuration_values)
        assert "submitted" in values  # material advanced
        assert "entry" in values  # fee refused and stayed put
        assert "filed" not in values
        assert [entry[1] for entry in model.calls] == ["draft", "draft", "draft"]

    async def test_exited_region_is_recomputed_without_borrowing_the_old_permission(
        self, sm_runner
    ):
        """After material exits, the lists are recomputed from the live configuration: the
        stale region no longer contributes and its previous allowance is not reused."""
        model = ReviewModel(material_allowed=True, fee_allowed=False)
        sm = await sm_runner.start(ParallelReview, model=model)

        await sm_runner.send(sm, "submit")
        assert "submitted" in sm.configuration_values

        # The fee region still declares submit, so topology still lists it, but its guard is
        # what now decides — the exited material region cannot keep it enabled.
        assert [event.id for event in sm.allowed_events] == ["submit"]
        assert await awaited(sm.enabled_events()) == []

        # Re-sending now changes nothing: no region accepts the event.
        before = set(sm.configuration_values)
        await sm_runner.send(sm, "submit")
        assert set(sm.configuration_values) == before

        # Flip the fee guard and the same event becomes enabled again, on this region alone.
        model.fee_allowed = True
        assert [event.id for event in await awaited(sm.enabled_events())] == ["submit"]
        await sm_runner.send(sm, "submit")
        assert "filed" in sm.configuration_values

    async def test_all_regions_rejecting_follows_the_unavailable_event_rule(self, sm_runner):
        """When every guard refuses, the input is unavailable as before: strict machines raise
        and lenient ones take no transition."""

        class StrictParallelReview(ParallelReview):
            allow_event_without_transition = False

        model = ReviewModel(material_allowed=False, fee_allowed=False)
        sm = await sm_runner.start(StrictParallelReview, model=model)

        assert sm.allowed_events  # topology still knows submit
        assert await awaited(sm.enabled_events()) == []

        with pytest.raises(TransitionNotAllowed):
            await sm_runner.send(sm, "submit")

        assert {"review", "material", "draft", "fee", "entry"} <= set(sm.configuration_values)
        assert model.calls == []

    async def test_duplicate_listing_does_not_duplicate_broadcast_or_callbacks(self, sm_runner):
        """The action is offered once and fired once; regions never react twice to one send."""
        model = ReviewModel()
        sm = await sm_runner.start(ParallelReview, model=model)

        action = sm.allowed_events[0]
        await awaited(action())

        assert len([entry for entry in model.calls if entry[0] == "on"]) == 2
        assert model.calls.count(("on", "draft", "submitted")) == 1
        assert model.calls.count(("on", "entry", "filed")) == 1


@pytest.mark.timeout(5)
class TestEventNameScopeAcrossHierarchy:
    async def test_leaf_regions_shadow_the_ancestor_action_while_active(self, sm_runner):
        """Inside the parallel the same-named leaf actions win; the ancestor transition is not
        selected and the parallel is not exited."""
        sm = await sm_runner.start(ScopedReview)
        await sm_runner.send(sm, "begin")

        assert set(sm.configuration_values) == {
            "process",
            "work",
            "material",
            "draft",
            "fee",
            "entry",
        }
        assert [event.id for event in sm.allowed_events] == ["submit"]

        await sm_runner.send(sm, "submit")

        values = set(sm.configuration_values)
        assert {"work", "submitted", "filed"} <= values
        assert "done" not in values

    async def test_ancestor_action_is_the_one_reachable_after_the_parallel(self, sm_runner):
        """Once both regions are final, only the ancestor's same-named action remains, and it
        exits the parallel toward its own target."""
        sm = await sm_runner.start(ScopedReview)
        await sm_runner.send(sm, "begin")
        await sm_runner.send(sm, "submit")

        assert [event.id for event in sm.allowed_events] == ["submit"]
        await sm_runner.send(sm, "submit")

        assert set(sm.configuration_values) == {"process", "done"}

    async def test_callbacks_remain_scoped_to_the_transition_actually_taken(self, sm_runner):
        """Dedup at the listing layer never changes which transition a send executes."""

        class LoggedScopedReview(ScopedReview):
            def __init__(self, *args, **kwargs):
                self.log = []
                super().__init__(*args, **kwargs)

            def on_submit(self, source, target, **kwargs):
                self.log.append((source.id, target.id))

        sm = await sm_runner.start(LoggedScopedReview)
        await sm_runner.send(sm, "begin")
        await sm_runner.send(sm, "submit")

        assert sm.log == [("draft", "submitted"), ("entry", "filed")]

        await sm_runner.send(sm, "submit")
        assert sm.log[-1] == ("work", "done")
