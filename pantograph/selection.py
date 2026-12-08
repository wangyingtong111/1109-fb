"""
Stable selection handling for short, interactive Lean exercises.

The REPL protocol addresses a tactic site by the *position* of a goal in the
current ``GoalState.goals`` array.  Display names for local hypotheses are not
stable identities: sibling goals may both contain ``h`` and shadowed binders
may be rendered as ``h`` / ``h✝``.

This module keeps a small, immutable selection record containing the REPL's
stable metavariable and free-variable names.  Every submission is resolved
against the caller's current context in one linear scan.  No goal history or
browser-order state is retained here.
"""

from dataclasses import dataclass
from typing import Optional, Union

from .expr import Goal, GoalState, Site, Variable
from .message import AmbiguousSelectionError, SelectionError, StaleSelectionError

GoalReference = Union[Goal, int, str, None]
LocalReference = Union[Variable, "LocalSelection", str, None]


@dataclass(frozen=True)
class LocalSelection:
    """
    A stable reference to one local declaration inside a selected goal.

    ``variable_id`` is the raw Lean free-variable name returned by the REPL
    (for example ``_uniq.18``).  ``name`` is the user-visible name at selection
    time and is retained for diagnostics and unambiguous tactic text.
    """

    variable_id: Optional[str] = None
    name: Optional[str] = None
    type: Optional[str] = None
    inaccessible: Optional[bool] = None

    @classmethod
    def from_variable(cls, variable: Variable) -> "LocalSelection":
        return cls(
            variable_id=variable.internal_name,
            name=variable.name,
            type=variable.t,
            inaccessible=variable.is_inaccessible,
        )

    def description(self) -> str:
        name = self.name or self.variable_id or "_"
        kind = "inaccessible " if self.inaccessible else ""
        variable_id = f" [{self.variable_id}]" if self.variable_id else ""
        variable_type = f" : {self.type}" if self.type else ""
        return f"{kind}{name}{variable_type}{variable_id}"


@dataclass(frozen=True)
class GoalSelection:
    """
    An explicit choice of one goal and, optionally, one local item in it.

    The record is intentionally small.  It does not contain the whole goal
    state.  The state id binds the choice to its snapshot, while the stable
    goal and local ids relocate the item when the displayed goal order changes.
    """

    state_id: int
    goal_id: str
    index: Optional[int] = None
    user_name: Optional[str] = None
    target: Optional[str] = None
    local: Optional[LocalSelection] = None

    def description(self) -> str:
        case = f" case {self.user_name}" if self.user_name else ""
        target = f" ⊢ {self.target}" if self.target else ""
        local = f"; local {self.local.description()}" if self.local else ""
        return f"state #{self.state_id} goal {self.goal_id}{case}{target}{local}"


@dataclass(frozen=True)
class ResolvedSelection:
    index: int
    goal: Goal
    selection: GoalSelection
    variable: Optional[Variable]


def _coerce_local_selection(
    local: LocalReference = None,
    variable: Optional[Variable] = None,
    variable_id: Optional[str] = None,
    name: Optional[str] = None,
) -> Optional[LocalSelection]:
    if variable is not None:
        return LocalSelection.from_variable(variable)
    if isinstance(local, Variable):
        return LocalSelection.from_variable(local)
    if isinstance(local, LocalSelection):
        return local
    if isinstance(local, str):
        return LocalSelection(name=local)
    if variable_id is not None or name is not None:
        return LocalSelection(variable_id=variable_id, name=name)
    return None


def _find_goal_by_reference(
    state: GoalState, goal: GoalReference
) -> tuple[int, Goal]:
    if isinstance(goal, Goal):
        for index, candidate in enumerate(state.goals):
            if candidate.id == goal.id:
                return index, candidate
        raise StaleSelectionError(
            f"Selected goal {goal.id} is not present in state #{state.state_id}; "
            "the goal may already have been closed."
        )

    if isinstance(goal, int) and not isinstance(goal, bool):
        if goal < 0 or goal >= len(state.goals):
            current = ", ".join(f"{index}:{item.id}" for index, item in enumerate(state.goals))
            raise StaleSelectionError(
                f"Goal index {goal} is out of range in state #{state.state_id} "
                f"with goals [{current}]."
            )
        return goal, state.goals[goal]

    if isinstance(goal, str):
        for index, candidate in enumerate(state.goals):
            if candidate.id == goal:
                return index, candidate
        for index, candidate in enumerate(state.goals):
            if candidate.name == goal:
                return index, candidate
        current = ", ".join(f"{index}:{item.id}" for index, item in enumerate(state.goals))
        raise StaleSelectionError(
            f"Selected goal {goal!r} is not present in state #{state.state_id} "
            f"with goals [{current}]."
        )

    raise TypeError(f"Unsupported goal reference: {goal!r}")


def resolve_local(goal: Goal, selection: Optional[LocalSelection]) -> Optional[Variable]:
    """
    Resolve a saved local choice inside one current goal.

    Stable fvar identity is checked first.  Display names are only used when no
    stable id was captured, and duplicate display names are rejected rather than
    silently choosing the most recently viewed item.
    """
    if selection is None:
        return None

    if selection.variable_id is not None:
        for variable in goal.variables:
            if variable.internal_name == selection.variable_id:
                return variable
        raise StaleSelectionError(
            f"Selected local {selection.variable_id} is no longer in goal {goal.id}; "
            "the binding may have left scope or the goal may have changed."
        )

    if selection.name is not None:
        matches = [
            variable
            for variable in goal.variables
            if variable.name == selection.name
            or variable.internal_name == selection.name
        ]
        if not matches:
            available = ", ".join(str(variable) for variable in goal.variables) or "<empty>"
            raise StaleSelectionError(
                f"Selected local {selection.name!r} is not in goal {goal.id}; "
                f"available context: {available}"
            )
        if len(matches) > 1:
            candidates = ", ".join(
                f"{variable.name}[{variable.internal_name or '?'}] : {variable.t}"
                for variable in matches
            )
            raise AmbiguousSelectionError(
                f"Local name {selection.name!r} is ambiguous in goal {goal.id}: {candidates}. "
                "Select the stable internal identity instead."
            )
        return matches[0]

    return None


def select_goal(
    state: GoalState,
    goal: GoalReference = None,
    *,
    local: LocalReference = None,
    variable: Optional[Variable] = None,
    variable_id: Optional[str] = None,
    name: Optional[str] = None,
) -> GoalSelection:
    """
    Create an immutable selection from the current goal context.

    ``goal`` may be a ``Goal``, the current array index, a stable ``Goal.id``,
    or a case user name.  When omitted and the state has exactly one goal, that
    goal is selected; with multiple goals an explicit choice is required.
    """
    if not isinstance(state, GoalState):
        raise TypeError("select_goal expects a pantograph.GoalState")

    if goal is None:
        if not state.goals:
            raise StaleSelectionError("Cannot select a goal from a solved goal state.")
        if len(state.goals) > 1:
            raise AmbiguousSelectionError(
                "Multiple goals are present; pass the selected Goal, index, or stable goal id."
            )
        goal = 0

    index, selected_goal = _find_goal_by_reference(state, goal)
    local_selection = _coerce_local_selection(local, variable, variable_id, name)
    if local_selection is not None:
        resolve_local(selected_goal, local_selection)

    return GoalSelection(
        state_id=state.state_id,
        goal_id=selected_goal.id,
        index=index,
        user_name=selected_goal.name,
        target=selected_goal.target,
        local=local_selection,
    )


def resolve_selection(state: GoalState, selection: GoalSelection) -> ResolvedSelection:
    """
    Validate a saved selection against its selected snapshot and locate the
    goal's current array index.

    The state id prevents a later exercise from reusing a repeated REPL mvar
    name.  Within the selected state, the saved index is not trusted: branch
    order can differ from the order shown when the choice was captured.
    """
    if not isinstance(selection, GoalSelection):
        raise TypeError("resolve_selection expects a GoalSelection")

    if state.state_id != selection.state_id:
        raise StaleSelectionError(
            f"Selection {selection.description()} belongs to state "
            f"#{selection.state_id}, but the supplied context is state "
            f"#{state.state_id}. Re-select the goal in the current state."
        )

    for index, goal in enumerate(state.goals):
        if goal.id == selection.goal_id:
            variable = resolve_local(goal, selection.local)
            return ResolvedSelection(
                index=index,
                goal=goal,
                selection=selection,
                variable=variable,
            )

    current = ", ".join(f"{index}:{goal.id}" for index, goal in enumerate(state.goals))
    raise StaleSelectionError(
        f"Expired goal selection {selection.description()} cannot be applied to "
        f"state #{state.state_id}; current goals: [{current}]."
    )



def site_for_selection(
    state: GoalState,
    selection: GoalSelection,
    *,
    auto_resume: Optional[bool] = None,
) -> Site:
    """Return the backward-compatible REPL ``Site`` for a stable selection."""
    resolved = resolve_selection(state, selection)
    return Site(goal_id=resolved.index, auto_resume=auto_resume)


def accessible_local_name(selection: GoalSelection) -> Optional[str]:
    """
    Return a tactic-text name for a selected local when it is directly usable.

    A sanitized shadow name containing the printer's dagger marker is not a
    valid Lean identifier; callers should select the accessible inner binding
    or use the goal-scoped candidate supplied by the exercise.
    """
    local = selection.local
    if local is None or local.name is None or local.inaccessible:
        return None
    if any(ord(character) > 127 and character not in "→∀∃" for character in local.name):
        return None
    return local.name


class SelectionSession:
    """
    Convenience holder for one explicitly confirmed selection.

    It keeps no goal history and never substitutes the most recently viewed
    goal for a selection passed explicitly to :meth:`resolve` or
    :func:`resolve_selection`.
    """

    def __init__(self) -> None:
        self._selection: Optional[GoalSelection] = None

    def select(self, state: GoalState, goal: GoalReference = None, **kwargs) -> GoalSelection:
        self._selection = select_goal(state, goal, **kwargs)
        return self._selection

    @property
    def selection(self) -> Optional[GoalSelection]:
        return self._selection

    def clear(self) -> None:
        self._selection = None

    def resolve(
        self, state: GoalState, selection: Optional[GoalSelection] = None
    ) -> ResolvedSelection:
        chosen = selection if selection is not None else self._selection
        if chosen is None:
            raise SelectionError("No goal selection has been explicitly confirmed.")
        return resolve_selection(state, chosen)
