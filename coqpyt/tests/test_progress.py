import shutil
from pathlib import Path

import pytest

from coqpyt.coq.lsp.structs import Goal, GoalAnswer, GoalConfig, Hyp, Position
from coqpyt.coq.progress import (
    ProofProgressTracker,
    ProgressStatus,
    progress_from_goal_answer,
)
from coqpyt.coq.proof_file import ProofFile


def make_answer(
    goals=None,
    shelf=None,
    given_up=None,
    stack=None,
    bullet=None,
    error=None,
):
    config = GoalConfig(
        goals=goals or [],
        stack=stack or [],
        shelf=shelf or [],
        given_up=given_up or [],
        bullet=bullet,
    )
    return GoalAnswer(
        textDocument=object(),
        position=Position(3, 0),
        messages=[],
        goals=config,
        error=error,
    )


def nat_goal(goal_type: str = "0 < 1") -> Goal:
    return Goal([Hyp(["n"], "nat")], goal_type)


def test_active_goal_is_not_closable():
    report = progress_from_goal_answer(make_answer(goals=[nat_goal("1 = 1")]))

    assert report.status == ProgressStatus.ACTIVE_GOALS
    assert report.can_close_with_qed is False
    assert len(report.active_obligations) == 1
    assert report.primary_blocker.goal_type == "1 = 1"
    assert report.kernel_blockers == ["active:1 = 1"]


def test_shelved_goal_is_recoverable_and_distinct():
    report = progress_from_goal_answer(make_answer(shelf=[nat_goal()]))

    assert report.status == ProgressStatus.SHELVED_OBLIGATIONS
    assert report.can_close_with_qed is False
    assert report.active_obligations == []
    assert len(report.shelved_obligations) == 1
    assert report.shelved_obligations[0].recoverable is True
    assert report.primary_blocker.kind.value == "shelf"


def test_given_up_goal_is_abandoned_and_blocks_qed():
    report = progress_from_goal_answer(make_answer(given_up=[nat_goal()]))

    assert report.status == ProgressStatus.GIVEN_UP_OBLIGATIONS
    assert report.can_close_with_qed is False
    assert len(report.given_up_obligations) == 1
    assert report.given_up_obligations[0].recoverable is False
    assert report.primary_blocker.kind.value == "given_up"


def test_empty_goal_config_is_ready_to_close():
    report = progress_from_goal_answer(make_answer())

    assert report.status == ProgressStatus.READY_TO_CLOSE
    assert report.can_close_with_qed is True
    assert report.obligations == []
    assert report.kernel_blockers == []


def test_proof_file_close_predicate_includes_given_up():
    proof_file = ProofFile.__new__(ProofFile)
    can_close = ProofFile._ProofFile__can_close_proof

    assert can_close(proof_file, make_answer(shelf=[nat_goal()])) is False
    assert can_close(proof_file, make_answer(given_up=[nat_goal()])) is False
    assert can_close(proof_file, make_answer()) is True


class FakeProofFile:
    def __init__(self, answer):
        self.current_goals = answer
        self.reads = 0

    @property
    def current_goals(self):  # noqa: F811
        self.reads += 1
        return self._answer

    @current_goals.setter
    def current_goals(self, value):
        self._answer = value


def test_tracker_returns_stable_snapshot_without_requerying():
    fake = FakeProofFile(make_answer(shelf=[nat_goal()]))
    tracker = ProofProgressTracker(fake)

    first = tracker.capture("old-shelved")
    second = tracker.get("old-shelved")
    third = tracker.get("old-shelved")

    assert first is second is third
    assert fake.reads == 1
    assert tracker.to_dict()["old-shelved"]["status"] == "shelved_obligations"


@pytest.mark.skipif(
    shutil.which("coq-lsp") is None or shutil.which("coqc") is None,
    reason="sample verification requires a real Coq/coq-lsp toolchain",
)
def test_progress_sample_script_is_available():
    sample = (
        Path(__file__).resolve().parents[2]
        / "examples"
        / "proof_progress"
        / "verify_progress_sample.py"
    )
    assert sample.is_file()
