"""Trial evaluation of events without executing any transition.

This module powers the public "dry-run" inspection API. It answers the business
question *"can this button be enabled right now, and if not, why?"* by evaluating
only the guard (``cond``/``unless``) callbacks of the transitions that the real
processing loop would consider — never their ``validators``, ``before``,
``on``, ``after`` or state entry/exit callbacks.

Each evaluated transition ends in exactly one :class:`GuardStatus`:

- :attr:`GuardStatus.SATISFIED` — every guard returned a truthy value, so the
  transition would be selected.
- :attr:`GuardStatus.UNSATISFIED` — a guard returned a falsy value; the
  condition simply does not hold.
- :attr:`GuardStatus.MISSING_PARAMETER` — a guard could not be bound/called
  because the caller did not supply a required argument (a :class:`TypeError`).
- :attr:`GuardStatus.ERROR` — a guard raised any other exception; the guard
  itself is broken rather than merely unmet.
"""

from dataclasses import dataclass
from dataclasses import field
from enum import Enum
from itertools import chain
from typing import TYPE_CHECKING
from typing import Any

if TYPE_CHECKING:
    from .event import BoundEvent
    from .state import State
    from .statemachine import StateChart
    from .transition import Transition


class GuardStatus(str, Enum):
    """Outcome of evaluating one candidate transition's guards."""

    SATISFIED = "satisfied"
    """All guards passed; the transition is selectable."""

    UNSATISFIED = "unsatisfied"
    """At least one guard evaluated to a falsy value."""

    MISSING_PARAMETER = "missing_parameter"
    """A guard could not be called because a required argument was not supplied."""

    ERROR = "error"
    """A guard raised an exception other than a missing-argument ``TypeError``."""


@dataclass
class GuardEvaluation:
    """The trial-evaluation result for a single candidate transition."""

    transition: "Transition"
    """The candidate transition that was evaluated."""

    source: "State"
    """The active state the transition is considered from."""

    status: GuardStatus
    """How the guards resolved."""

    error: "Exception | None" = None
    """The exception captured for :attr:`GuardStatus.MISSING_PARAMETER` and
    :attr:`GuardStatus.ERROR`, otherwise ``None``."""

    @property
    def allowed(self) -> bool:
        """Whether the transition's guards are satisfied."""
        return self.status is GuardStatus.SATISFIED

    @property
    def target(self) -> "State | None":
        """The transition's primary target state (``None`` for targetless)."""
        return self.transition.target

    def __repr__(self) -> str:
        return (
            f"GuardEvaluation(transition={self.transition!r}, source={self.source.id!r}, "
            f"status={self.status.value!r})"
        )


@dataclass
class EventEvaluation:
    """Trial-evaluation report for one event against the current configuration.

    The report aggregates every candidate transition considered for the event, in
    the same state/ancestor and document order the real engine uses. The event is
    :attr:`allowed` when at least one candidate is :attr:`GuardStatus.SATISFIED`;
    the candidates that could not be evaluated (missing parameter or a broken
    guard) are still reported so a UI can explain why a button is disabled or
    flag a defect.
    """

    event: "BoundEvent"
    """The bound event the report describes."""

    evaluations: list[GuardEvaluation] = field(default_factory=list)
    """One entry per candidate transition, in evaluation order."""

    @property
    def id(self) -> str:
        """The event id."""
        return self.event.id

    @property
    def name(self) -> str:
        """The human-readable event name."""
        return self.event.name

    @property
    def allowed(self) -> bool:
        """Whether at least one candidate transition has satisfied guards."""
        return any(item.allowed for item in self.evaluations)

    @property
    def enabled(self) -> bool:
        """Permissive flag matching :meth:`StateChart.enabled_events`.

        ``True`` when a candidate is satisfied or a guard could not be evaluated
        (missing parameter or raised exception). A guard that fails to run is not
        a reason to hide the event; inspect the individual :attr:`evaluations` to
        tell a satisfied transition apart from an unevaluable one.
        """
        return bool(self.allowed or self.missing_parameters or self.errors)

    @property
    def selected(self) -> "GuardEvaluation | None":
        """The first satisfied candidate, mirroring the engine's first-match
        selection, or ``None`` when no candidate is satisfied."""
        return next((item for item in self.evaluations if item.allowed), None)

    def _with_status(self, status: GuardStatus) -> list[GuardEvaluation]:
        return [item for item in self.evaluations if item.status is status]

    @property
    def satisfied(self) -> list[GuardEvaluation]:
        """Candidates whose guards all passed."""
        return self._with_status(GuardStatus.SATISFIED)

    @property
    def unsatisfied(self) -> list[GuardEvaluation]:
        """Candidates rejected by a falsy guard."""
        return self._with_status(GuardStatus.UNSATISFIED)

    @property
    def missing_parameters(self) -> list[GuardEvaluation]:
        """Candidates that could not be evaluated for lack of an argument."""
        return self._with_status(GuardStatus.MISSING_PARAMETER)

    @property
    def errors(self) -> list[GuardEvaluation]:
        """Candidates whose guards raised an unexpected exception."""
        return self._with_status(GuardStatus.ERROR)

    @property
    def reason(self) -> "str | None":
        """A short machine-readable reason when the event is not allowed.

        ``None`` when the event is allowed. Otherwise the most severe unresolved
        status found among the candidates: ``error`` wins over
        ``missing_parameter``, which wins over ``unsatisfied``.
        """
        if self.allowed:
            return None
        if self.errors:
            return GuardStatus.ERROR.value
        if self.missing_parameters:
            return GuardStatus.MISSING_PARAMETER.value
        if self.unsatisfied:
            return GuardStatus.UNSATISFIED.value
        return None

    def __repr__(self) -> str:
        return (
            f"EventEvaluation(event={self.event.id!r}, allowed={self.allowed}, "
            f"candidates={len(self.evaluations)})"
        )


def classify_guard_error(error: Exception) -> GuardStatus:
    """Map an exception raised while evaluating guards to a status.

    A :class:`TypeError` is the signature-adapter signal that the callback could
    not be invoked with the supplied arguments (a missing or incompatible
    parameter). Every other exception means the guard itself failed.
    """
    if isinstance(error, TypeError):
        return GuardStatus.MISSING_PARAMETER
    return GuardStatus.ERROR


def candidate_transitions(
    sm: "StateChart", event_id: str
) -> "list[tuple[State, Transition]]":
    """Collect the transitions considered for ``event_id``, in selection order.

    Mirrors ``SyncEngine._first_transition_that_matches`` followed by
    ``_filter_conflicting_transitions``: for each atomic state in the current
    configuration, walk the state and its ancestors in order and yield every
    matching, non-initial transition in document order. The engine short-circuits
    on the first satisfied candidate of each atomic state, so callers must stop
    evaluating a state as soon as one of its candidates is satisfied.
    """
    candidates: list[tuple[State, Transition]] = []
    for state in sm.configuration:
        if not state.is_atomic:
            continue
        for holder in chain([state], state.ancestors()):
            for transition in holder.transitions:
                if not transition.initial and transition.match(event_id):
                    candidates.append((state, transition))
    return candidates


def build_guard_kwargs(
    sm: "StateChart",
    transition: "Transition",
    state: "State",
    event_id: str,
    kwargs: dict[str, Any],
) -> dict[str, Any]:
    """Assemble the keyword context the guard callbacks expect.

    Kept identical to the kwargs used by the previous ``enabled_events``
    implementation so dry-run results match what a real trigger would bind.
    """
    extended_kwargs = kwargs.copy()
    extended_kwargs.update(
        {
            "machine": sm,
            "model": sm.model,
            "event": getattr(sm, event_id),
            "source": transition.source,
            "target": transition.target,
            "state": state,
            "transition": transition,
        }
    )
    return extended_kwargs
