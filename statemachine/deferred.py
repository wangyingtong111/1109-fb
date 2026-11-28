from threading import Lock
from typing import TYPE_CHECKING
from typing import Any

if TYPE_CHECKING:
    from .event import Event
    from .event_data import TriggerData


class DeferredEvent:
    """A trigger retained by a state that declares its event as deferrable.

    It reads both like the :class:`~statemachine.event.Event` that was sent and like the
    :class:`~statemachine.event_data.TriggerData` that carries the original arguments and
    ``send_id``, so code inspecting a pending event does not have to unwrap it first.
    """

    __slots__ = ("trigger_data",)

    def __init__(self, trigger_data: "TriggerData"):
        self.trigger_data = trigger_data

    @property
    def event(self) -> "Event | None":
        return self.trigger_data.event

    @property
    def id(self) -> str:
        event = self.trigger_data.event
        return str(event) if event is not None else ""

    @property
    def send_id(self) -> "str | None":
        return self.trigger_data.send_id

    @property
    def args(self) -> tuple:
        return self.trigger_data.args

    @property
    def kwargs(self) -> dict:
        return self.trigger_data.kwargs

    @property
    def machine(self) -> Any:
        return self.trigger_data.machine

    def __getattr__(self, name: str) -> Any:
        event = self.trigger_data.event
        if event is not None and hasattr(event, name):
            return getattr(event, name)
        return getattr(self.trigger_data, name)

    def __str__(self) -> str:
        return self.id

    def __repr__(self) -> str:
        return f"DeferredEvent({self.id!r}, send_id={self.send_id!r})"

    def __eq__(self, other: object) -> bool:
        if isinstance(other, DeferredEvent):
            return self.trigger_data is other.trigger_data
        if isinstance(other, str):
            return self.event == other
        return self.trigger_data == other

    def __hash__(self) -> int:
        return hash(self.event)


class DeferredEventQueue:
    """Ordered triggers held until every active state stops deferring their event.

    A trigger sent twice with the same non-empty ``send_id`` while one copy is held is
    ignored: the event already has a place in the deferred queue. Once a trigger has been
    recalled and run, a later copy with that ``send_id`` is ignored too, so replaying an
    event cannot confirm the same piece of work a second time.
    """

    def __init__(self):
        self._triggers: "list[TriggerData]" = []
        self._keys: "set[tuple[str, str]]" = set()
        self._consumed: "set[tuple[str, str]]" = set()
        self._lock = Lock()

    @staticmethod
    def _key(trigger_data: "TriggerData") -> "tuple[str, str] | None":
        send_id = trigger_data.send_id
        if send_id is None:
            return None
        event = trigger_data.event
        return (str(event) if event is not None else "", send_id)

    def add(self, trigger_data: "TriggerData") -> bool:
        """Retain ``trigger_data`` unless it is cancelled or already has a copy."""
        if trigger_data.cancelled:
            return False

        key = self._key(trigger_data)
        with self._lock:
            if key is not None and (key in self._keys or key in self._consumed):
                return False
            self._triggers.append(trigger_data)
            if key is not None:
                self._keys.add(key)
        return True

    def pop_ready(self, is_deferred) -> "list[TriggerData]":
        """Remove and return the triggers no active state defers any more, in send order."""
        ready: "list[TriggerData]" = []
        held: "list[TriggerData]" = []
        with self._lock:
            for trigger_data in self._triggers:
                if trigger_data.cancelled:
                    continue
                if is_deferred(trigger_data):
                    held.append(trigger_data)
                    continue
                ready.append(trigger_data)
                key = self._key(trigger_data)
                if key is not None:
                    self._keys.discard(key)
                    self._consumed.add(key)
            self._triggers = held
        return ready

    def cancel(self, send_id: str) -> None:
        """Expire every held trigger with ``send_id`` before it is recalled."""
        with self._lock:
            held: "list[TriggerData]" = []
            for trigger_data in self._triggers:
                if trigger_data.send_id != send_id:
                    held.append(trigger_data)
                    continue
                trigger_data.cancelled = True
                key = self._key(trigger_data)
                if key is not None:
                    self._keys.discard(key)
                future = trigger_data.future
                if future is not None and not future.done():
                    future.set_result(None)
            self._triggers = held

    def triggers(self) -> "list[TriggerData]":
        with self._lock:
            return list(self._triggers)

    def is_empty(self) -> bool:
        with self._lock:
            return not self._triggers

    def clear(self) -> None:
        with self._lock:
            self._triggers.clear()
            self._keys.clear()
