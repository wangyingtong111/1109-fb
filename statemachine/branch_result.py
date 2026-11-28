from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING
from typing import Any

if TYPE_CHECKING:
    from .transition import Transition


class BranchStatus(Enum):
    """What one branch of the configuration did with an event."""

    VALUE = "value"
    """The branch ran its transition and its action returned a value."""

    EXECUTED_NO_VALUE = "executed_no_value"
    """The branch ran its transition, but its action returned no value."""

    NOT_EXECUTED = "not_executed"
    """The branch did not run: a guard rejected its transition for the event."""


@dataclass(frozen=True)
class BranchResult:
    """The outcome of one branch for an event sent with ``branch_results=True``."""

    transition: "Transition"
    """The transition this outcome is about: the one actually selected for the branch, or
    the one whose guard rejected the event for a ``NOT_EXECUTED`` branch."""

    status: BranchStatus

    value: Any = None
    """What the branch's action returned, or ``None`` unless the status is ``VALUE``."""

    @property
    def executed(self) -> bool:
        """Whether the branch ran a transition for the event."""
        return self.status is not BranchStatus.NOT_EXECUTED

    @classmethod
    def from_values(cls, transition: "Transition", values: list) -> "BranchResult":
        """Build the branch outcome from the values its action returned."""
        values = [value for value in values if value is not None]
        if not values:
            return cls(transition=transition, status=BranchStatus.EXECUTED_NO_VALUE)
        return cls(
            transition=transition,
            status=BranchStatus.VALUE,
            value=values[0] if len(values) == 1 else values,
        )

    @classmethod
    def not_executed(cls, transition: "Transition") -> "BranchResult":
        """Build the outcome of a branch whose guard rejected the event."""
        return cls(transition=transition, status=BranchStatus.NOT_EXECUTED)


class BranchReceipt:
    """What each branch did with one event, asked for with ``branch_results=True``.

    ``result`` is the same merged value the call would return without the option, so
    existing result handling keeps working; ``branches`` breaks it down per branch,
    executed branches first in execution order, then the ones a guard rejected.
    """

    def __init__(self, result: Any, branches: "list[BranchResult] | None" = None):
        self.result = result
        """The merged result, exactly as returned when the option is off."""

        self.branches: list[BranchResult] = branches if branches is not None else []
        """One :class:`BranchResult` per branch that matched the event."""

    @property
    def values(self) -> list:
        """The values of the branches that returned one, in execution order."""
        return [branch.value for branch in self.branches if branch.status is BranchStatus.VALUE]

    @property
    def not_executed(self) -> list[BranchResult]:
        """The branches a guard kept from running."""
        return [branch for branch in self.branches if branch.status is BranchStatus.NOT_EXECUTED]

    def __iter__(self):
        return iter(self.branches)

    def __len__(self):
        return len(self.branches)

    def __repr__(self):
        return f"{type(self).__name__}(result={self.result!r}, branches={self.branches!r})"

    def __eq__(self, other):
        if not isinstance(other, BranchReceipt):
            return NotImplemented
        return self.result == other.result and self.branches == other.branches
