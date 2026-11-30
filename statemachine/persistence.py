"""Portable, transportable state snapshots for :class:`~statemachine.StateChart`.

A :class:`Snapshot` captures everything required to resume a paused machine in a *different*
process without replaying any action:

- ``configuration``: the active atomic states, identified by their stable ``value``.
- ``history``: the value recorded by every history pseudo-state, keyed by the history
  pseudo-state's ``id``, so compound states can be restored to the configuration they held
  when they were last exited.

Only plain, JSON-compatible data is used (``str``, ``int``, ``float``, ``bool``, ``None``,
``list``, ``dict``). No runtime object -- engines, queues, callbacks, listeners, locks or
invocations -- is referenced, so the payload can be written to disk or sent over the wire.

Loading never runs entry/exit/transition actions: the target machine is rebuilt directly into
the recorded configuration. A recorded path that the target graph no longer defines is reported
through :class:`~statemachine.exceptions.InvalidSnapshot` instead of being silently dropped in
favour of the new graph's default entry.
"""

from dataclasses import dataclass
from dataclasses import field
from enum import Enum
from typing import TYPE_CHECKING
from typing import Any

from .exceptions import InvalidSnapshot
from .i18n import _
from .orderedset import OrderedSet

if TYPE_CHECKING:
    from .statemachine import StateChart

SNAPSHOT_FORMAT = "1.0"
"""Version of the portable snapshot payload written by :meth:`Snapshot.to_dict`."""


def _json_safe(value: Any) -> Any:
    """Convert a state value into a JSON-compatible representation.

    Enum members travel as their underlying value (their natural cross-process identifier);
    everything else must already be a JSON primitive.
    """
    if isinstance(value, Enum):
        return value.value
    return value


def _describe(values: list[Any]) -> str:
    return ", ".join(repr(value) for value in values)


@dataclass(frozen=True)
class Snapshot:
    """A transportable image of a machine's active configuration and history.

    Prefer building one with :meth:`StateChart.snapshot` rather than constructing this class
    directly. Instances are immutable and hold only JSON-safe data.

    Attributes:
        configuration: Values of the currently active states, in document order.
        history: Mapping of history pseudo-state ``id`` to the state values it remembered.
        state_field: Name of the model field that stores the configuration.
        machine: Class name of the state machine definition, for diagnostics only.
        format: Snapshot payload format version.
    """

    configuration: list[Any]
    history: dict[str, list[Any]] = field(default_factory=dict)
    state_field: str = "state"
    machine: str = ""
    format: str = SNAPSHOT_FORMAT

    def to_dict(self) -> dict[str, Any]:
        """Return a plain ``dict`` suitable for ``json.dumps`` or any other transport."""
        return {
            "format": self.format,
            "machine": self.machine,
            "state_field": self.state_field,
            "configuration": list(self.configuration),
            "history": {
                history_id: list(values) for history_id, values in self.history.items()
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Snapshot":
        """Rebuild a :class:`Snapshot` from a payload produced by :meth:`to_dict`."""
        return cls(
            configuration=list(data["configuration"]),
            history={
                history_id: list(values)
                for history_id, values in data.get("history", {}).items()
            },
            state_field=data.get("state_field", "state"),
            machine=data.get("machine", ""),
            format=data.get("format", SNAPSHOT_FORMAT),
        )

    def validate(self, machine_cls: type, *, strict_history: bool = True) -> None:
        """Check that every recorded path exists on ``machine_cls``.

        Args:
            machine_cls: The state machine definition the snapshot would be loaded into.
            strict_history: When ``True`` (default), an explicitly recorded history path whose
                target state no longer exists raises :class:`InvalidSnapshot`. When ``False``
                such a stale entry is tolerated and simply skipped on load, offering an
                explicit compatibility escape hatch for an upgraded graph.

        Raises:
            InvalidSnapshot: If an active state value or a strict-mode history value is
                unknown to the target definition.
        """
        states_map = machine_cls.states_map
        unknown_configuration = [
            value for value in self.configuration if value not in states_map
        ]
        if unknown_configuration:
            raise InvalidSnapshot(
                _(
                    "Snapshot references state value(s) {} that are not defined on {}."
                ).format(_describe(unknown_configuration), machine_cls.__name__)
            )

        unknown_history: dict[str, list[Any]] = {}
        for history_id, values in self.history.items():
            if history_id not in _history_ids(machine_cls):
                unknown_history[history_id] = list(values)
                continue
            missing = [value for value in values if value not in states_map]
            if missing:
                unknown_history[history_id] = missing

        if unknown_history and strict_history:
            details = "; ".join(
                f"{history_id} -> [{_describe(values)}]"
                for history_id, values in unknown_history.items()
            )
            raise InvalidSnapshot(
                _(
                    "Snapshot history references path(s) removed from {machine}: {details}. "
                    "Load with strict_history=False to drop the stale history explicitly, or "
                    "use a definition that still contains these states."
                ).format(machine=machine_cls.__name__, details=details)
            )

    def apply(self, machine: "StateChart", *, strict_history: bool = True) -> None:
        """Restore this snapshot onto an already-constructed ``machine``.

        The machine keeps the definition it was built with; only its stored configuration and
        history are overwritten. No callbacks run.
        """
        self.validate(type(machine), strict_history=strict_history)
        states_map = type(machine).states_map
        known_history_ids = _history_ids(type(machine))
        history_values: dict[str, list[Any]] = {}
        for history_id, values in self.history.items():
            if history_id not in known_history_ids:
                continue
            restored = [states_map[value] for value in values if value in states_map]
            if restored:
                history_values[history_id] = restored
        # Go through Configuration's value setter to get the scalar-vs-OrderedSet storage
        # convention (a plain list is a hashable scalar, not a set) and value validation.
        machine._config.value = _expand_to_full_configuration(type(machine), self.configuration)
        machine.history_values = history_values


def _history_ids(machine_cls: type) -> set[str]:
    return {
        history.id
        for state in machine_cls.states_map.values()
        for history in state.history
    }


def _expand_to_full_configuration(
    machine_cls: type, leaf_values: list[Any]
) -> OrderedSet[Any]:
    """Expand atomic leaf values into the full set of active state values.

    A snapshot stores only atomic states, but a running machine's configuration also contains
    every compound/parallel ancestor of those leaves. Re-deriving the ancestors on load keeps
    the payload minimal while making the restored machine indistinguishable from a running one.
    """
    states_map = machine_cls.states_map
    full_values: OrderedSet[Any] = OrderedSet()
    for value in leaf_values:
        leaf = states_map[value]
        full_values.add(leaf.value)
        for ancestor in leaf.ancestors():
            full_values.add(ancestor.value)
    return full_values


def take_snapshot(machine: "StateChart") -> Snapshot:
    """Capture a portable :class:`Snapshot` of a running machine's state."""
    configuration = [
        _json_safe(state.value) for state in machine.configuration if state.is_atomic
    ]
    history = {
        history_id: [_json_safe(state.value) for state in states]
        for history_id, states in machine.history_values.items()
    }
    return Snapshot(
        configuration=configuration,
        history=history,
        state_field=machine.state_field,
        machine=type(machine).__name__,
    )


def sync_engine_running_state(machine: "StateChart") -> None:
    """Align the freshly built engine's ``running`` flag with a restored configuration.

    Loading bypasses the processing loop, so the loop's normal termination check never runs.
    A snapshot taken at a top-level final state must therefore stop the engine explicitly;
    otherwise the restored machine would report ``is_terminated == False``.
    """
    engine = machine._engine
    configuration = machine.configuration
    for state in machine.states:
        if state.final and state in configuration:
            engine.running = False
            return
        if state.parallel and engine.is_in_final_state(state):
            engine.running = False
            return
