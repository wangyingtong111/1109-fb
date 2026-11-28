from dataclasses import dataclass
from dataclasses import field
from enum import Enum
from itertools import count
from time import monotonic
from typing import TYPE_CHECKING
from typing import Any

if TYPE_CHECKING:
    from .event import Event
    from .state import State
    from .statemachine import StateChart
    from .transition import Transition

_sequence = count()
"""Numbers each trigger as it is created, so triggers due at the same time keep their order."""


class ReplaceStatus(str, Enum):
    """The outcome of replacing a pending delayed trigger.

    The comparison aliases keep the wording used by callers stable: ``OK``,
    ``ALREADY_SENT`` and ``MISSING`` are the same members as ``REPLACED``,
    ``FINISHED`` and ``NOT_FOUND``.
    """

    REPLACED = "replaced"
    """A pending trigger was cancelled and a new one was queued in its place."""

    FINISHED = "finished"
    """The trigger had already been taken from the queue for execution."""

    NOT_FOUND = "not_found"
    """No live trigger matches the requested identity."""

    OK = "replaced"
    ALREADY_SENT = "finished"
    ALREADY_PROCESSED = "finished"
    ALREADY_DISPATCHED = "finished"
    MISSING = "not_found"

    @property
    def replaced(self) -> bool:
        return self is ReplaceStatus.REPLACED

    @property
    def finished(self) -> bool:
        return self is ReplaceStatus.FINISHED

    @property
    def not_found(self) -> bool:
        return self is ReplaceStatus.NOT_FOUND

    def __str__(self) -> str:
        return self.value


class ReplaceResult:
    """The result of :meth:`~statemachine.StateChart.replace_event`.

    The object compares equal to its :class:`ReplaceStatus` (and to the status'
    string value), so callers may write either ``result == ReplaceStatus.REPLACED``
    or ``result == "replaced"``. It is truthy only when a replacement happened.
    Attribute access falls back to the new trigger, so ``result.execution_time``
    and ``result.send_id`` work directly.
    """

    REPLACED = ReplaceStatus.REPLACED
    FINISHED = ReplaceStatus.FINISHED
    NOT_FOUND = ReplaceStatus.NOT_FOUND
    OK = ReplaceStatus.REPLACED
    ALREADY_SENT = ReplaceStatus.FINISHED
    ALREADY_PROCESSED = ReplaceStatus.FINISHED
    MISSING = ReplaceStatus.NOT_FOUND

    __slots__ = ("status", "old_trigger", "trigger")

    def __init__(
        self,
        status: ReplaceStatus,
        old_trigger: "TriggerData | None" = None,
        trigger: "TriggerData | None" = None,
    ):
        self.status = status
        self.old_trigger = old_trigger
        self.trigger = trigger

    @property
    def new_trigger(self) -> "TriggerData | None":
        """Alias for :attr:`trigger`."""
        return self.trigger

    @property
    def replaced(self) -> bool:
        return self.status.replaced

    @property
    def finished(self) -> bool:
        return self.status.finished

    @property
    def not_found(self) -> bool:
        return self.status.not_found

    @property
    def value(self) -> str:
        return self.status.value

    @property
    def name(self) -> str:
        return self.status.name

    def __bool__(self) -> bool:
        return self.replaced

    def __eq__(self, other: object) -> bool:
        if isinstance(other, ReplaceResult):
            return (
                self.status is other.status
                and self.old_trigger is other.old_trigger
                and self.trigger is other.trigger
            )
        if isinstance(other, ReplaceStatus):
            return self.status is other
        if isinstance(other, bool):
            return self.replaced is other
        if isinstance(other, str):
            return self.status.value == other or self.status.name == other
        return NotImplemented  # type: ignore[return-value]

    def __hash__(self) -> int:
        return hash(self.status)

    def __str__(self) -> str:
        return self.status.value

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}({self.status!r}, "
            f"old_trigger={self.old_trigger!r}, trigger={self.trigger!r})"
        )

    def __getattr__(self, name: str) -> Any:
        trigger = object.__getattribute__(self, "trigger")
        if trigger is not None:
            return getattr(trigger, name)
        raise AttributeError(name)


@dataclass(order=True)
class TriggerData:
    machine: "StateChart" = field(compare=False)

    event: "Event | None" = field(compare=False)
    """The Event that was triggered."""

    send_id: "str | None" = field(compare=False, default=None)
    """A string literal to be used as the id of this instance of :ref:`TriggerData`.

    Allow revoking a delayed :ref:`TriggerData` instance.
    """

    execution_time: float = field(default=0.0)
    """The time at which the :ref:`Event` should run, on the :func:`time.monotonic` clock, so
    that a step of the wall clock neither holds nor hastens it."""

    sequence: int = field(default=0, init=False)
    """The order this trigger was created in, which breaks a tie between triggers due at the
    same time: the queues are priority queues, and without it two triggers stamped alike come
    out in no particular order."""

    model: Any = field(init=False, compare=False)
    """A reference to the underlying model that holds the current :ref:`State`."""

    args: tuple = field(default_factory=tuple, compare=False)
    """All positional arguments provided on the :ref:`Event`."""

    kwargs: dict = field(default_factory=dict, compare=False)
    """All keyword arguments provided on the :ref:`Event`."""

    future: Any = field(default=None, compare=False, repr=False, init=False)
    """An optional :class:`asyncio.Future` for async result routing.

    When set, the processing loop will resolve this future with the microstep
    result (or exception), allowing the caller to ``await`` it.
    """

    cancelled: bool = field(default=False, compare=False, init=False)
    """Whether :meth:`~statemachine.StateChart.cancel_event` cancelled this trigger. A cancelled
    trigger stays in its queue, so the triggers around it keep their due order, and is dropped
    when it reaches the head."""

    dispatched: bool = field(default=False, compare=False, init=False)
    """Whether this trigger has been taken from its queue for execution.

    A dispatched trigger cannot be replaced: its event already ran (or was handed to the
    engine), so replacing it would execute the same request a second time.
    """

    def __post_init__(self):
        self.model = self.machine.model
        delay = self.event.delay if self.event and self.event.delay else 0
        self.execution_time = monotonic() + (delay / 1000)
        self.sequence = next(_sequence)

    def replace(self, *args, delay: "float | None" = None, **kwargs) -> ReplaceResult:
        """Replace this pending trigger with a new one.

        Arguments passed here become the new trigger's arguments; omitted arguments are
        inherited from this trigger. See :meth:`~statemachine.StateChart.replace_event`.
        """
        return self.machine.replace_event(self, *args, delay=delay, **kwargs)

    reschedule = replace


@dataclass
class EventData:
    trigger_data: TriggerData
    """The :ref:`TriggerData` of the :ref:`event`."""

    transition: "Transition"
    """The :ref:`Transition` instance that was activated by the :ref:`Event`."""

    state: "State" = field(init=False)
    """The current :ref:`State` of the :ref:`statemachine`."""

    source: "State" = field(init=False)
    """The :ref:`State` which :ref:`statemachine` was in when the Event started."""

    target: "State | None" = field(init=False)
    """The destination :ref:`State` of the :ref:`transition`, or ``None`` for targetless."""

    def __post_init__(self):
        self.state = self.transition.source
        self.source = self.transition.source
        self.target = self.transition.target
        self.machine = self.trigger_data.machine

    @property
    def event(self):
        return self.trigger_data.event

    @property
    def args(self):
        return self.trigger_data.args

    @property
    def extended_kwargs(self):
        kwargs = self.trigger_data.kwargs.copy()
        kwargs["event_data"] = self
        kwargs["machine"] = self.trigger_data.machine
        kwargs["event"] = self.trigger_data.event
        kwargs["model"] = self.trigger_data.model
        kwargs["transition"] = self.transition
        kwargs["state"] = self.state
        kwargs["source"] = self.source
        kwargs["target"] = self.target
        return kwargs
