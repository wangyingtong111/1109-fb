import pytest

from statemachine import BranchReceipt
from statemachine import BranchResult
from statemachine import BranchStatus
from statemachine import State
from statemachine import StateChart


class OrderFulfillment(StateChart):
    """Parallel regions receiving the same ``confirm`` command.

    The material region returns ``"M7"``, the logistics region runs but returns
    nothing, and the finance region is guarded out while ``finance_allowed`` is false.
    """

    finance_allowed = False

    class processing(State.Parallel):
        class material(State.Compound):
            idle_m = State(initial=True)
            done_m = State(final=True)
            confirm = idle_m.to(done_m, on="do_material")

        class finance(State.Compound):
            idle_f = State(initial=True)
            done_f = State(final=True)
            confirm = idle_f.to(done_f, cond="finance_allowed")

        class logistics(State.Compound):
            idle_l = State(initial=True)
            done_l = State(final=True)
            confirm = idle_l.to(done_l, on="do_logistics")

    def do_material(self):
        return "M7"

    def do_logistics(self):
        return None


def branch_by_source(receipt, source_id):
    return next(b for b in receipt if b.transition.source.id == source_id)


class TestBranchReceipt:
    async def test_receipt_reports_each_branch(self, sm_runner):
        sm = await sm_runner.start(OrderFulfillment)

        receipt = await sm_runner.send(sm, "confirm", branch_results=True)

        assert isinstance(receipt, BranchReceipt)
        assert len(receipt) == 3

        material = branch_by_source(receipt, "idle_m")
        assert material.status is BranchStatus.VALUE
        assert material.value == "M7"
        assert material.executed

        logistics = branch_by_source(receipt, "idle_l")
        assert logistics.status is BranchStatus.EXECUTED_NO_VALUE
        assert logistics.value is None
        assert logistics.executed

        finance = branch_by_source(receipt, "idle_f")
        assert finance.status is BranchStatus.NOT_EXECUTED
        assert not finance.executed

    async def test_receipt_merged_result_matches_legacy_result(self, sm_runner):
        sm = await sm_runner.start(OrderFulfillment)
        receipt = await sm_runner.send(sm, "confirm", branch_results=True)

        legacy = await sm_runner.start(OrderFulfillment)
        merged = await sm_runner.send(legacy, "confirm")

        assert receipt.result == merged == ["M7", None]

    async def test_branches_carry_the_actually_selected_transition(self, sm_runner):
        sm = await sm_runner.start(OrderFulfillment)

        receipt = await sm_runner.send(sm, "confirm", branch_results=True)

        material = branch_by_source(receipt, "idle_m")
        assert material.transition.target.id == "done_m"
        finance = branch_by_source(receipt, "idle_f")
        assert finance.transition.target.id == "done_f"

    async def test_opt_out_keeps_legacy_return(self, sm_runner):
        sm = await sm_runner.start(OrderFulfillment)

        result = await sm_runner.send(sm, "confirm")

        assert not isinstance(result, BranchReceipt)
        assert result == ["M7", None]

    async def test_all_branches_rejected_by_guards(self, sm_runner):
        sm = await sm_runner.start(OrderFulfillment)
        await sm_runner.send(sm, "confirm")

        receipt = await sm_runner.send(sm, "confirm", branch_results=True)

        assert isinstance(receipt, BranchReceipt)
        assert receipt.result is None
        assert receipt.values == []
        assert [b.status for b in receipt.not_executed] == [BranchStatus.NOT_EXECUTED]

    async def test_event_matching_nothing_returns_none(self, sm_runner):
        sm = await sm_runner.start(OrderFulfillment)

        assert await sm_runner.send(sm, "bogus", branch_results=True) is None

    async def test_guarded_fallback_transition_is_not_reported_as_rejected(self, sm_runner):
        class Fallback(StateChart):
            allowed = False

            class processing(State.Parallel):
                class region(State.Compound):
                    idle = State(initial=True)
                    done = State(final=True)
                    confirm = idle.to(done, cond="allowed") | idle.to(done, on="do_work")

            def do_work(self):
                return "W1"

        sm = await sm_runner.start(Fallback)

        receipt = await sm_runner.send(sm, "confirm", branch_results=True)

        assert receipt.result == "W1"
        assert receipt.not_executed == []
        assert [b.value for b in receipt] == ["W1"]

    async def test_branch_with_multiple_values(self, sm_runner):
        class MultiValue(StateChart):
            class processing(State.Parallel):
                class region(State.Compound):
                    idle = State(initial=True)
                    done = State(final=True)
                    confirm = idle.to(done, on=["first", "second"])

            def first(self):
                return "r1"

            def second(self):
                return "r2"

        sm = await sm_runner.start(MultiValue)

        receipt = await sm_runner.send(sm, "confirm", branch_results=True)

        assert receipt.result == ["r1", "r2"]
        assert [b.value for b in receipt] == [["r1", "r2"]]

    async def test_branch_without_action_reports_executed_no_value(self, sm_runner):
        class NoAction(StateChart):
            class processing(State.Parallel):
                class region(State.Compound):
                    idle = State(initial=True)
                    done = State(final=True)
                    confirm = idle.to(done)

        sm = await sm_runner.start(NoAction)

        receipt = await sm_runner.send(sm, "confirm", branch_results=True)

        assert receipt.result is None
        assert [b.status for b in receipt] == [BranchStatus.EXECUTED_NO_VALUE]

    async def test_error_during_microstep_returns_receipt_with_none_result(self, sm_runner):
        class Fragile(StateChart):
            class processing(State.Parallel):
                class region(State.Compound):
                    idle = State(initial=True)
                    done = State(final=True)
                    confirm = idle.to(done)

            def before_confirm(self):
                raise RuntimeError("boom")

        sm = await sm_runner.start(Fragile)

        receipt = await sm_runner.send(sm, "confirm", branch_results=True)

        assert isinstance(receipt, BranchReceipt)
        assert receipt.result is None
        assert list(receipt) == []

    def test_direct_event_call_accepts_branch_results(self):
        sm = OrderFulfillment()

        receipt = sm.confirm(branch_results=True)

        assert isinstance(receipt, BranchReceipt)
        assert receipt.values == ["M7"]

    def test_raise_accepts_branch_results(self):
        sm = OrderFulfillment()

        receipt = sm.raise_("confirm", branch_results=True)

        assert isinstance(receipt, BranchReceipt)
        assert receipt.values == ["M7"]


class TestBranchResultUnits:
    def test_from_values_discards_none(self):
        branch = BranchResult.from_values(object(), [None, "v"])
        assert branch.status is BranchStatus.VALUE
        assert branch.value == "v"

    def test_receipt_defaults_to_no_branches(self):
        receipt = BranchReceipt("r")
        assert receipt.result == "r"
        assert receipt.branches == []
        assert receipt.values == []
        assert receipt.not_executed == []

    def test_receipt_equality(self):
        branch = BranchResult.not_executed(object())
        assert BranchReceipt("r", [branch]) == BranchReceipt("r", [branch])
        assert BranchReceipt("r", [branch]) != BranchReceipt("r")
        assert BranchReceipt("r") != "r"

    def test_receipt_repr(self):
        branch = BranchResult.not_executed(object())
        receipt = BranchReceipt(None, [branch])
        assert repr(receipt) == f"BranchReceipt(result=None, branches={[branch]!r})"
