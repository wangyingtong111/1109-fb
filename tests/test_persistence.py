"""Portable snapshot save/load across processes, including history restoration.

These tests exercise the ``snapshot()`` / ``restore()`` API (and the underlying
:class:`~statemachine.persistence.Snapshot`) with an approval workflow theme:

- a paused instance is saved as transportable JSON and resumed in a fresh process without
  replaying any entry/exit/transition action;
- a machine that never visited a history-bearing compound still starts from its default;
- an upgraded graph that removed a recorded history path reports the exact missing path,
  while keeping the original data usable through an explicit compatibility flag;
- two parallel regions keep independent histories and round-trip in document order;
- the legacy pickle/deepcopy entry points and history-free flat machines keep working.
"""

import json
import pickle
from copy import deepcopy
from enum import Enum
from pathlib import Path

import pytest

from statemachine import HistoryState
from statemachine import InvalidSnapshot
from statemachine import Snapshot
from statemachine import State
from statemachine import StateChart
from statemachine import StateMachine


class ActionRecorder:
    """Listener that records every entry/exit/transition action for replay assertions."""

    def __init__(self):
        self.actions = []

    def on_enter_state(self, target):
        self.actions.append(("enter", target.id))

    def on_exit_state(self, source):
        self.actions.append(("exit", source.id))

    def on_submit(self):
        self.actions.append(("notify", "submit"))

    def on_resume(self):
        self.actions.append(("notify", "resume"))


class ApprovalV1(StateChart):
    """Triage -> review compound (with deep history) -> back to triage."""

    triage = State(initial=True)

    class review(State.Compound):
        first_check = State(initial=True)
        second_check = State()
        h = HistoryState(type="deep")

        advance = first_check.to(second_check)

    submit = triage.to(review)
    pause = review.to(triage)
    resume = triage.to(review.h)


class ApprovalV2(StateChart):
    """Upgraded definition: the ``h`` history pseudo-state (its historical path) is removed."""

    triage = State(initial=True)

    class review(State.Compound):
        first_check = State(initial=True)
        second_check = State()

        advance = first_check.to(second_check)

    submit = triage.to(review)
    pause = review.to(triage)
    enter = triage.to(review)


class ParallelApproval(StateChart):
    """Two parallel regions, each with its own independent shallow history."""

    idle = State(initial=True)

    class flow(State.Parallel):
        class region_a(State.Compound):
            a1 = State(initial=True)
            a2 = State()
            ha = HistoryState()

            step_a = a1.to(a2)

        class region_b(State.Compound):
            b1 = State(initial=True)
            b2 = State()
            b3 = State()
            hb = HistoryState()

            step_b = b1.to(b2)
            more_b = b2.to(b3)

    start = idle.to(flow)
    suspend = flow.to(idle)
    resume = idle.to(flow)


class FlatMachine(StateMachine):
    """A history-free, flat machine that must keep using the plain state entry points."""

    draft = State(initial=True)
    published = State(final=True)

    publish = draft.to(published)


def _transport(payload: dict) -> dict:
    """Round-trip a payload through JSON to emulate a real cross-process transfer."""
    return json.loads(json.dumps(payload))


def _pickle_round_trip(obj):
    return pickle.loads(pickle.dumps(obj))


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "snapshot_samples.json"


class TestSnapshotRoundTrip:
    def test_snapshot_is_plain_json_safe_data(self):
        sm = ApprovalV1()
        sm.send("submit")
        sm.send("advance")
        sm.send("pause")

        payload = sm.snapshot().to_dict()

        # Must survive a text transport and contain no runtime-only objects.
        assert _transport(payload) == payload
        assert set(payload) == {"format", "machine", "state_field", "configuration", "history"}
        assert payload["configuration"] == ["triage"]
        assert payload["history"] == {"h": ["second_check"]}

    def test_paused_instance_resumes_without_replaying_actions(self):
        recorder = ActionRecorder()
        sm = ApprovalV1(listeners=[recorder])
        sm.send("submit")
        sm.send("advance")
        assert set(sm.configuration_values) == {"review", "second_check"}
        sm.send("pause")
        assert set(sm.configuration_values) == {"triage"}

        payload = _transport(sm.snapshot().to_dict())

        # A brand-new process: fresh listeners, no shared runtime state.
        new_recorder = ActionRecorder()
        restored = ApprovalV1.restore(payload, listeners=[new_recorder])

        assert set(restored.configuration_values) == {"triage"}
        # No entry/exit and no transition notification is replayed on load.
        assert new_recorder.actions == []

        restored.send("resume")
        assert set(restored.configuration_values) == {"review", "second_check"}
        assert new_recorder.actions == [
            ("exit", "triage"),
            ("notify", "resume"),
            ("enter", "review"),
            ("enter", "second_check"),
        ]

    def test_restore_from_snapshot_object_and_dict_are_equivalent(self):
        sm = ApprovalV1()
        sm.send("submit")
        sm.send("advance")
        sm.send("pause")
        snapshot = sm.snapshot()

        from_dict = ApprovalV1.restore(_transport(snapshot.to_dict()))
        from_object = ApprovalV1.restore(snapshot)

        assert set(from_dict.configuration_values) == set(from_object.configuration_values)
        assert from_dict.history_values.keys() == from_object.history_values.keys()

    def test_instance_that_never_entered_review_uses_default_state(self):
        # No transition taken beyond the implicit initial activation: no history recorded.
        sm = ApprovalV1()
        payload = _transport(sm.snapshot().to_dict())

        assert payload["history"] == {}

        restored = ApprovalV1.restore(payload)
        assert set(restored.configuration_values) == {"triage"}

        # A fresh, non-restored instance still starts at its declared default.
        fresh = ApprovalV1()
        assert set(fresh.configuration_values) == {"triage"}

    def test_restore_accepts_a_custom_model_and_writes_state_field(self):
        class CustomModel:
            def __init__(self):
                self.state = None

        sm = ApprovalV1()
        sm.send("submit")
        sm.send("advance")
        sm.send("pause")
        payload = _transport(sm.snapshot().to_dict())

        model = CustomModel()
        restored = ApprovalV1.restore(payload, model=model)

        assert restored.model is model
        assert model.state == "triage"
        assert set(restored.configuration_values) == {"triage"}

    def test_empty_configuration_snapshot_restores_without_activation(self):
        # A machine whose configuration was never captured round-trips to an empty
        # configuration and can then be activated normally.
        snapshot = Snapshot(configuration=[])

        restored = ApprovalV1.restore(snapshot)

        assert set(restored.configuration_values) == set()
        restored.activate_initial_state()
        assert set(restored.configuration_values) == {"triage"}

    def test_restore_forwards_kwargs_to_class_listener_setup(self):
        class SetupListener:
            def setup(self, machine, session=None, **kwargs):
                self.session = session

        class ConfiguredMachine(StateChart):
            listeners = [SetupListener]

            draft = State(initial=True)
            done = State(final=True)
            finish = draft.to(done)

        restored = ConfiguredMachine.restore(
            Snapshot(configuration=["done"]), session="session-1"
        )

        assert [getattr(listener, "session", None) for listener in restored.active_listeners] == [
            "session-1"
        ]
        assert restored.is_terminated


class TestGraphUpgrade:
    def _paused_payload(self):
        sm = ApprovalV1()
        sm.send("submit")
        sm.send("advance")
        sm.send("pause")
        return _transport(sm.snapshot().to_dict())

    def test_removed_history_path_is_reported_with_specific_name(self):
        payload = self._paused_payload()

        with pytest.raises(InvalidSnapshot) as exc_info:
            ApprovalV2.restore(payload)

        message = str(exc_info.value)
        assert "h" in message
        assert "second_check" in message
        assert "ApprovalV2" in message

    def test_original_remains_usable_via_explicit_compatibility(self):
        payload = self._paused_payload()

        # The active configuration is still valid on V2; only history is stale.
        restored = ApprovalV2.restore(payload, strict_history=False)

        assert set(restored.configuration_values) == {"triage"}
        assert restored.history_values == {}  # stale history explicitly dropped

        # The machine keeps functioning on the new graph.
        restored.send("enter")
        assert set(restored.configuration_values) == {"review", "first_check"}

    def test_unknown_active_state_value_is_always_rejected(self):
        payload = self._paused_payload()
        payload["configuration"] = ["removed_state"]

        # Compatibility mode must never paper over an unknown *active* path.
        with pytest.raises(InvalidSnapshot, match="removed_state"):
            ApprovalV2.restore(payload, strict_history=False)

    def test_validate_does_not_mutate_the_snapshot(self):
        payload = self._paused_payload()
        snapshot = Snapshot.from_dict(payload)

        with pytest.raises(InvalidSnapshot):
            snapshot.validate(ApprovalV2)

        assert snapshot.to_dict()["history"] == {"h": ["second_check"]}

    def test_removed_leaf_under_remaining_history_is_reported(self):
        class BoxV1(StateChart):
            idle = State(initial=True)

            class box(State.Compound):
                a = State(initial=True)
                b = State()
                h = HistoryState()

                go = a.to(b)

            enter = idle.to(box)
            leave = box.to(idle)
            back = idle.to(box.h)

        class BoxV2(StateChart):
            idle = State(initial=True)

            class box(State.Compound):
                a = State(initial=True)
                c = State()
                h = HistoryState()

                go = a.to(c)

            enter = idle.to(box)
            leave = box.to(idle)
            back = idle.to(box.h)

        sm = BoxV1()
        sm.send("enter")
        sm.send("go")
        sm.send("leave")
        payload = _transport(sm.snapshot().to_dict())

        with pytest.raises(InvalidSnapshot, match="b"):
            BoxV2.restore(payload)

        tolerant = BoxV2.restore(payload, strict_history=False)
        assert tolerant.history_values == {}


class TestParallelHistory:
    def test_parallel_regions_keep_independent_histories(self):
        sm = ParallelApproval()
        sm.send("start")
        sm.send("step_a")
        sm.send("step_b")
        sm.send("more_b")
        sm.send("suspend")

        payload = _transport(sm.snapshot().to_dict())

        assert payload["configuration"] == ["idle"]
        assert payload["history"] == {"ha": ["a2"], "hb": ["b3"]}

        restored = ParallelApproval.restore(payload)
        assert {
            history_id: [s.id for s in states]
            for history_id, states in restored.history_values.items()
        } == {"ha": ["a2"], "hb": ["b3"]}

    def test_in_flight_parallel_configuration_round_trips_in_order(self):
        sm = ParallelApproval()
        sm.send("start")
        sm.send("step_a")
        sm.send("step_b")
        sm.send("more_b")

        payload = _transport(sm.snapshot().to_dict())
        assert payload["configuration"] == ["a2", "b3"]  # leaf order preserved

        restored = ParallelApproval.restore(_transport(payload))
        # The live configuration expands leaves with their parallel/compound ancestors.
        assert list(restored.configuration_values) == [
            "a2",
            "region_a",
            "flow",
            "b3",
            "region_b",
        ]

        # The restored in-flight machine can keep processing each region.
        restored.send("suspend")
        assert set(restored.configuration_values) == {"idle"}

    def test_restored_parallel_final_state_is_terminated(self):
        class ParallelFinal(StateChart):
            idle = State(initial=True)

            class flow(State.Parallel):
                class left(State.Compound):
                    l1 = State(initial=True)
                    l_done = State(final=True)

                    finish_l = l1.to(l_done)

                class right(State.Compound):
                    r1 = State(initial=True)
                    r_done = State(final=True)

                    finish_r = r1.to(r_done)

            start = idle.to(flow)

        sm = ParallelFinal()
        sm.send("start")
        sm.send("finish_l")
        sm.send("finish_r")
        assert sm.is_terminated

        payload = _transport(sm.snapshot().to_dict())
        restored = ParallelFinal.restore(payload)

        assert restored.is_terminated

    def test_nested_final_state_does_not_terminate_machine(self):
        class NestedFinal(StateChart):
            idle = State(initial=True)

            class box(State.Compound):
                a = State(initial=True)
                inner_done = State(final=True)

                go = a.to(inner_done)

            enter = idle.to(box)

        sm = NestedFinal()
        sm.send("enter")
        assert not sm.is_terminated

        restored = NestedFinal.restore(_transport(sm.snapshot().to_dict()))

        assert not restored.is_terminated


class TestLegacyEntryPoints:
    def test_flat_machine_state_remains_a_scalar(self):
        sm = FlatMachine()
        sm.send("publish")

        payload = _transport(sm.snapshot().to_dict())
        assert payload["configuration"] == ["published"]

        restored = FlatMachine.restore(payload)
        assert restored.model.state == "published"  # not a one-element list/set
        assert restored.is_terminated

    @pytest.mark.parametrize("copier", [deepcopy, _pickle_round_trip])
    def test_pickle_and_deepcopy_still_restore_state(self, copier):
        sm = FlatMachine()
        sm.send("publish")

        copied = copier(sm)
        assert set(copied.configuration_values) == {"published"}

    def test_history_free_machine_has_empty_history_and_default_start(self):
        sm = FlatMachine()
        assert sm.snapshot().to_dict()["history"] == {}

        fresh = FlatMachine()
        assert set(fresh.configuration_values) == {"draft"}


class TestEnumValues:
    def test_enum_state_values_travel_as_their_native_value(self):
        class Phase(str, Enum):
            START = "start"
            DONE = "done"

        class EnumMachine(StateChart):
            start = State(value=Phase.START, initial=True)
            done = State(value=Phase.DONE, final=True)

            finish = start.to(done)

        sm = EnumMachine()
        sm.send("finish")
        payload = _transport(sm.snapshot().to_dict())

        assert payload["configuration"] == ["done"]
        restored = EnumMachine.restore(payload)
        assert Phase.DONE in restored.configuration_values
        assert restored.is_terminated


class TestReadableFixture:
    """The checked-in JSON sample must restore correctly, simulating a new process."""

    @pytest.fixture(scope="class")
    def bundle(self):
        return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

    def test_fixture_holds_only_json_primitives(self, bundle):
        def assert_primitive(value):
            assert isinstance(value, (str, int, float, bool, type(None), list, dict))
            if isinstance(value, dict):
                for child in value.values():
                    assert_primitive(child)
            elif isinstance(value, list):
                for child in value:
                    assert_primitive(child)

        assert_primitive(bundle)

    def test_paused_approval_sample_restores_and_resumes(self, bundle):
        sample = bundle["samples"]["paused_approval"]
        recorder = ActionRecorder()

        restored = ApprovalV1.restore(sample, listeners=[recorder])

        assert set(restored.configuration_values) == {"triage"}
        assert recorder.actions == []

        restored.send("resume")
        assert set(restored.configuration_values) == {"review", "second_check"}

    def test_parallel_sample_restores_independent_histories(self, bundle):
        sample = bundle["samples"]["parallel_approval"]

        restored = ParallelApproval.restore(sample)

        assert set(restored.configuration_values) == {"idle"}
        assert {
            history_id: [s.id for s in states]
            for history_id, states in restored.history_values.items()
        } == {"ha": ["a2"], "hb": ["b3"]}
