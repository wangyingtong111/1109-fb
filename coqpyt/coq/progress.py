"""Structured proof-progress reports for CoqPyt.

``GoalAnswer`` already contains the raw goal configuration returned by
coq-lsp.  This module turns that configuration into a small caller-facing
state model.  In particular, it keeps three kinds of unresolved work
separate:

* foreground/stack goals that are still active;
* goals on Coq's shelf, which can be brought back with ``Unshelve``;
* goals recorded as given up, which are abandoned admitted obligations.

A :class:`ProofProgressReport` is an immutable observation.  A
:class:`ProofProgressTracker` stores named observations so that an old
checkpoint can be read after the live proof has moved on without issuing
another Coq query.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

from coqpyt.coq.lsp.structs import Goal, GoalAnswer, GoalConfig


class ProgressStatus(str, Enum):
    """High-level state of the proof at one observed position."""

    NOT_IN_PROOF = "not_in_proof"
    ACTIVE_GOALS = "active_goals"
    SHELVED_OBLIGATIONS = "shelved_obligations"
    GIVEN_UP_OBLIGATIONS = "given_up_obligations"
    READY_TO_CLOSE = "ready_to_close"
    ERROR = "error"


class ObligationKind(str, Enum):
    """Location of one unresolved proof obligation."""

    ACTIVE = "active"
    STACK = "stack"
    SHELF = "shelf"
    GIVEN_UP = "given_up"
    FOCUS = "focus"


@dataclass(frozen=True)
class Obligation:
    """One goal or focus marker that can prevent a final ``Qed``."""

    kind: ObligationKind
    index: int
    goal_text: str
    goal_type: Optional[str] = None
    hypotheses: List[Dict[str, Any]] = field(default_factory=list)
    stack_depth: Optional[int] = None
    stack_side: Optional[str] = None
    recoverable: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind.value,
            "index": self.index,
            "goal_text": self.goal_text,
            "goal_type": self.goal_type,
            "hypotheses": self.hypotheses,
            "stack_depth": self.stack_depth,
            "stack_side": self.stack_side,
            "recoverable": self.recoverable,
        }


@dataclass(frozen=True)
class ProofProgressReport:
    """Immutable classification of one Coq proof observation."""

    checkpoint_id: str
    status: ProgressStatus
    can_close_with_qed: bool
    obligations: List[Obligation]
    active_obligations: List[Obligation]
    shelved_obligations: List[Obligation]
    given_up_obligations: List[Obligation]
    focus_bullet: Optional[str]
    position: Optional[Dict[str, int]]
    messages: List[Dict[str, Any]]
    error: Optional[Dict[str, Any]]

    @property
    def blocking_obligations(self) -> List[Obligation]:
        """All obligations that must be resolved before ``Qed``."""
        return list(self.obligations)

    @property
    def primary_blocker(self) -> Optional[Obligation]:
        if self.given_up_obligations:
            return self.given_up_obligations[0]
        if self.active_obligations:
            return self.active_obligations[0]
        if self.shelved_obligations:
            return self.shelved_obligations[0]
        return None

    @property
    def kernel_blockers(self) -> List[str]:
        """Stable machine-readable descriptions of kernel-facing blockers."""
        blockers = [
            f"{obligation.kind.value}:{obligation.goal_type or obligation.goal_text}"
            for obligation in self.obligations
        ]
        if self.error is not None:
            blockers.append(f"error:{self.error.get('message', 'unknown error')}")
        return blockers

    def to_dict(self) -> Dict[str, Any]:
        return {
            "checkpoint_id": self.checkpoint_id,
            "status": self.status.value,
            "can_close_with_qed": self.can_close_with_qed,
            "kernel_blockers": self.kernel_blockers,
            "primary_blocker": (
                self.primary_blocker.to_dict() if self.primary_blocker else None
            ),
            "obligations": [item.to_dict() for item in self.obligations],
            "active_obligations": [
                item.to_dict() for item in self.active_obligations
            ],
            "shelved_obligations": [
                item.to_dict() for item in self.shelved_obligations
            ],
            "given_up_obligations": [
                item.to_dict() for item in self.given_up_obligations
            ],
            "focus_bullet": self.focus_bullet,
            "position": self.position,
            "messages": self.messages,
            "error": self.error,
        }


def _hypotheses(goal: Goal) -> List[Dict[str, Any]]:
    return [
        {
            "names": list(hypothesis.names),
            "type": hypothesis.ty,
            "definition": hypothesis.definition,
        }
        for hypothesis in goal.hyps
    ]


def _goal_obligation(
    kind: ObligationKind,
    index: int,
    goal: Goal,
    *,
    stack_depth: Optional[int] = None,
    stack_side: Optional[str] = None,
    recoverable: bool = False,
) -> Obligation:
    return Obligation(
        kind=kind,
        index=index,
        goal_text=repr(goal),
        goal_type=goal.ty,
        hypotheses=_hypotheses(goal),
        stack_depth=stack_depth,
        stack_side=stack_side,
        recoverable=recoverable,
    )


def _message_dict(message: Any) -> Dict[str, Any]:
    result: Dict[str, Any] = {"level": getattr(message, "level", None)}
    text = getattr(message, "text", message)
    result["text"] = str(text)
    range_value = getattr(message, "range", None)
    if range_value is not None and hasattr(range_value, "start"):
        result["range"] = {
            "start": {
                "line": range_value.start.line,
                "character": range_value.start.character,
            },
            "end": {
                "line": range_value.end.line,
                "character": range_value.end.character,
            },
        }
    return result


def _error_dict(error: Any) -> Optional[Dict[str, Any]]:
    if error is None:
        return None
    if isinstance(error, dict):
        return dict(error)
    return {
        "code": getattr(error, "code", None),
        "message": str(getattr(error, "message", error)),
        "data": getattr(error, "data", None),
    }


def progress_from_goal_answer(
    answer: Optional[GoalAnswer], checkpoint_id: str = "current"
) -> ProofProgressReport:
    """Classify a CoqPyt ``GoalAnswer`` without querying Coq again."""
    if answer is None or answer.goals is None:
        return ProofProgressReport(
            checkpoint_id=checkpoint_id,
            status=ProgressStatus.NOT_IN_PROOF,
            can_close_with_qed=False,
            obligations=[],
            active_obligations=[],
            shelved_obligations=[],
            given_up_obligations=[],
            focus_bullet=None,
            position=None if answer is None else {
                "line": answer.position.line,
                "character": answer.position.character,
            },
            messages=[_message_dict(message) for message in getattr(answer, "messages", [])],
            error=_error_dict(getattr(answer, "error", None)),
        )

    config: GoalConfig = answer.goals
    active: List[Obligation] = [
        _goal_obligation(ObligationKind.ACTIVE, index, goal)
        for index, goal in enumerate(config.goals)
    ]

    stack: List[Obligation] = []
    for depth, (left, right) in enumerate(config.stack):
        for side_index, goal in enumerate(left):
            stack.append(
                _goal_obligation(
                    ObligationKind.STACK,
                    len(stack),
                    goal,
                    stack_depth=depth,
                    stack_side="left",
                )
            )
        for side_index, goal in enumerate(right):
            stack.append(
                _goal_obligation(
                    ObligationKind.STACK,
                    len(stack),
                    goal,
                    stack_depth=depth,
                    stack_side="right",
                )
            )

    shelved = [
        _goal_obligation(
            ObligationKind.SHELF,
            index,
            goal,
            recoverable=True,
        )
        for index, goal in enumerate(config.shelf)
    ]
    given_up = [
        _goal_obligation(ObligationKind.GIVEN_UP, index, goal)
        for index, goal in enumerate(config.given_up)
    ]

    focus: List[Obligation] = []
    focus_bullet = config.bullet
    if focus_bullet is not None:
        focus.append(
            Obligation(
                kind=ObligationKind.FOCUS,
                index=0,
                goal_text=str(focus_bullet),
            )
        )

    active_obligations = active + stack + focus
    obligations = active_obligations + shelved + given_up
    error = _error_dict(answer.error)

    if error is not None:
        status = ProgressStatus.ERROR
    elif given_up:
        status = ProgressStatus.GIVEN_UP_OBLIGATIONS
    elif active_obligations:
        status = ProgressStatus.ACTIVE_GOALS
    elif shelved:
        status = ProgressStatus.SHELVED_OBLIGATIONS
    else:
        status = ProgressStatus.READY_TO_CLOSE

    can_close = status == ProgressStatus.READY_TO_CLOSE

    return ProofProgressReport(
        checkpoint_id=checkpoint_id,
        status=status,
        can_close_with_qed=can_close,
        obligations=obligations,
        active_obligations=active_obligations,
        shelved_obligations=shelved,
        given_up_obligations=given_up,
        focus_bullet=None if focus_bullet is None else str(focus_bullet),
        position={
            "line": answer.position.line,
            "character": answer.position.character,
        },
        messages=[_message_dict(message) for message in answer.messages],
        error=error,
    )


class ProofProgressTracker:
    """Store named immutable progress observations for one proof session."""

    def __init__(self, proof_file: Any):
        self.proof_file = proof_file
        self._checkpoints: Dict[str, ProofProgressReport] = {}

    def capture(self, checkpoint_id: str) -> ProofProgressReport:
        """Read the current CoqPyt goals and freeze them under ``checkpoint_id``."""
        report = progress_from_goal_answer(
            self.proof_file.current_goals, checkpoint_id
        )
        self._checkpoints[checkpoint_id] = report
        return report

    def store(
        self, checkpoint_id: str, report: ProofProgressReport
    ) -> ProofProgressReport:
        """Freeze a report obtained from a named CoqPyt goal observation."""
        self._checkpoints[checkpoint_id] = report
        return report

    def get(self, checkpoint_id: str) -> ProofProgressReport:
        """Return a stored checkpoint without contacting Coq again."""
        return self._checkpoints[checkpoint_id]

    def ids(self) -> List[str]:
        return list(self._checkpoints)

    def to_dict(self) -> Dict[str, Any]:
        return {
            checkpoint_id: report.to_dict()
            for checkpoint_id, report in self._checkpoints.items()
        }
