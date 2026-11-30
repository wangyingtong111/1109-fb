import pytest
from statemachine.exceptions import InvalidStateConfiguration
from statemachine.exceptions import InvalidStateValue
from statemachine.orderedset import OrderedSet

from statemachine import State
from statemachine import StateChart


class TrackingModel:
    def __init__(self):
        self._state = None
        self.writes = 0

    @property
    def state(self):
        return self._state

    @state.setter
    def state(self, value):
        self.writes += 1
        self._state = value


class ApprovalWorkflow(StateChart):
    class approval(State.Parallel):
        class materials(State.Compound):
            pending_review = State(initial=True)
            verified = State()

            verify_materials = pending_review.to(verified)

        class fees(State.Compound):
            pending_fee = State(initial=True)
            approved_fee = State()

            approve_fee = pending_fee.to(approved_fee)


class DeepApprovalWorkflow(StateChart):
    def __init__(self, *args, **kwargs):
        self.entered = []
        super().__init__(*args, **kwargs)

    class approval(State.Parallel):
        class review(State.Parallel):
            class documents(State.Compound):
                pending = State(initial=True)
                verified = State()

                verify = pending.to(verified)

            class signature(State.Compound):
                unsigned = State(initial=True)
                signed = State()

                sign = unsigned.to(signed)

        class fees(State.Compound):
            pending_fee = State(initial=True)
            approved_fee = State()

            approve_fee = pending_fee.to(approved_fee)

    def on_enter_verified(self):
        self.entered.append("verified")


class LegacyFlatWorkflow(StateChart):
    draft = State(initial=True, value="legacy-draft")
    reviewing = State(value="legacy-reviewing")
    approved = State(final=True, value="legacy-approved")

    submit = draft.to(reviewing)
    approve = reviewing.to(approved)


class TwoTopLevelBranches(StateChart):
    class first(State.Compound):
        one = State(initial=True)

    class second(State.Compound):
        two = State(initial=True)

    advance = first.to(second)


def test_strict_restore_reports_conflicting_children_without_writing_model():
    model = TrackingModel()
    sm = ApprovalWorkflow(model=model)
    before = model.state
    model.writes = 0

    with pytest.raises(InvalidStateConfiguration, match="materials") as exc_info:
        sm.restore_configuration(
            [
                "approval",
                "materials",
                "pending_review",
                "verified",
                "fees",
                "pending_fee",
            ]
        )

    assert "pending_review" in str(exc_info.value)
    assert "verified" in str(exc_info.value)
    assert exc_info.value.conflicts == (
        "compound state 'approval.materials' has conflicting active children: "
        "'approval.materials.pending_review', 'approval.materials.verified'",
    )
    assert model.writes == 0
    assert model.state == before


def test_strict_restore_accepts_legal_parallel_regions_and_events_continue():
    model = TrackingModel()
    sm = ApprovalWorkflow(model=model)
    model.writes = 0

    values = OrderedSet(
        [
            "approval",
            "materials",
            "pending_review",
            "fees",
            "approved_fee",
        ]
    )
    resolved = sm.validate_configuration(values)

    assert [state.id for state in resolved] == list(values)
    assert model.writes == 0

    sm.restore_configuration(values)

    assert sm.materials.is_active
    assert sm.pending_review.is_active
    assert sm.fees.is_active
    assert sm.approved_fee.is_active

    sm.send("verify_materials")

    assert sm.verified.is_active
    assert not sm.pending_review.is_active
    assert sm.approved_fee.is_active
    assert set(sm.configuration_values) == {
        "approval",
        "materials",
        "verified",
        "fees",
        "approved_fee",
    }


def test_strict_restore_rejects_active_child_of_inactive_parent_atomically():
    model = TrackingModel()
    sm = DeepApprovalWorkflow(model=model)
    before = model.state
    model.writes = 0
    sm.entered.clear()

    with pytest.raises(InvalidStateConfiguration, match="documents") as exc_info:
        sm.restore_configuration(
            (
                "approval",
                "review",
                "signature",
                "unsigned",
                "verified",
                "fees",
                "pending_fee",
            )
        )

    assert "verified" in str(exc_info.value)
    assert any("inactive ancestor" in conflict for conflict in exc_info.value.conflicts)
    assert model.writes == 0
    assert model.state == before
    assert sm.entered == []

    sm.restore_configuration(
        (
            "approval",
            "review",
            "documents",
            "pending",
            "signature",
            "unsigned",
            "fees",
            "pending_fee",
        )
    )

    assert sm.entered == []
    assert sm.pending.is_active

    sm.send("verify")

    assert sm.entered == ["verified"]
    assert sm.verified.is_active
    assert sm.unsigned.is_active
    assert sm.pending_fee.is_active


def test_strict_restore_uses_custom_values_and_legacy_model_restore_stays_unchanged():
    model = TrackingModel()
    model.state = "legacy-reviewing"

    sm = LegacyFlatWorkflow(model=model)

    assert sm.reviewing.is_active
    assert sm.current_state_value == "legacy-reviewing"

    sm.restore_configuration(sm.draft)
    assert sm.draft.is_active
    assert model.state == "legacy-draft"

    with pytest.raises(InvalidStateConfiguration, match="legacy-reviewing") as exc_info:
        sm.restore_configuration(["legacy-draft", "legacy-reviewing"])

    assert "legacy-draft" in str(exc_info.value)

    sm.send("submit")
    sm.send("approve")

    assert sm.approved.is_active
    assert model.state == "legacy-approved"


def test_strict_restore_rejects_unknown_values_empty_configuration_and_multiple_roots():
    sm = ApprovalWorkflow()

    with pytest.raises(InvalidStateValue, match="unknown"):
        sm.restore_configuration(["approval", "not-a-state"])

    with pytest.raises(InvalidStateConfiguration, match="no active states"):
        sm.restore_configuration(None)

    with pytest.raises(InvalidStateConfiguration, match="requires active regions"):
        sm.restore_configuration("approval")

    with pytest.raises(InvalidStateConfiguration, match="mutually exclusive"):
        TwoTopLevelBranches().restore_configuration(["first", "one", "second", "two"])


def test_strict_restore_reports_missing_regions_and_children():
    sm = ApprovalWorkflow()

    with pytest.raises(
        InvalidStateConfiguration, match="requires active regions: 'approval.fees'"
    ):
        sm.restore_configuration(["approval", "materials", "pending_review"])

    with pytest.raises(InvalidStateConfiguration, match="requires one active child"):
        sm.restore_configuration(["approval", "materials", "fees", "pending_fee"])


def test_non_strict_restore_preserves_legacy_structural_tolerance():
    sm = ApprovalWorkflow()

    sm.restore_configuration(
        ["approval", "materials", "pending_review", "verified", "fees", "pending_fee"],
        strict=False,
    )

    assert set(sm.configuration_values) == {
        "approval",
        "materials",
        "pending_review",
        "verified",
        "fees",
        "pending_fee",
    }
