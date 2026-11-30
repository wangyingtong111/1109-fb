from collections.abc import MutableSet
from typing import TYPE_CHECKING

from .i18n import _

if TYPE_CHECKING:
    from .event import Event
    from .state import State


class StateMachineError(Exception):
    "Base exception for this project, all exceptions that can be raised inherit from this class."


class InvalidDefinition(StateMachineError):
    "The state machine has a definition error"


class InvalidStateValue(InvalidDefinition):
    "The current model state value is not mapped to a state definition."

    def __init__(self, value, msg=None):
        self.value = value
        if msg is None:
            msg = _("{!r} is not a valid state value.").format(value)
        super().__init__(msg)


class AttrNotFound(InvalidDefinition):
    "There's no method or property with the given name"


class SnapshotError(StateMachineError):
    """Base class for errors while saving or loading a portable state snapshot."""


class InvalidSnapshot(SnapshotError):
    """A snapshot cannot be applied to the given state machine definition.

    The message always names the concrete state values (or history pseudo-states) that the
    snapshot recorded but the target graph does not define, so a caller can decide how to
    migrate rather than having them silently replaced by the new graph's defaults.
    """


class TransitionNotAllowed(StateMachineError):
    "Raised when there's no transition that can run from the current :ref:`configuration`."

    def __init__(self, event: "Event | None", configuration: MutableSet["State"]):
        self.event = event
        self.configuration = configuration
        name = ", ".join(str(s.name) for s in configuration)
        msg = _("Can't {} when in {}.").format(
            self.event and self.event.name or "transition", name
        )
        super().__init__(msg)
