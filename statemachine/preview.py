"""Read-only transition preview.

A preview answers the question "what would the engine do with this event?" without
running the state machine. It reuses the engine's transition selection, conflict
resolution, exit-set and entry-set algorithms against a private copy of the active
configuration, so the ordering and hierarchy rules are the same as a real step.

Only ``cond``/``unless`` outcomes are evaluated, and only from explicitly supplied
values. Callback bodies are never called: a guard whose value was not supplied is
reported as pending instead of being executed. No action, invocation, persistence or
external read runs during a preview.
"""

import ast
import operator
from collections.abc import Iterable
from collections.abc import Mapping
from dataclasses import dataclass
from dataclasses import field
from itertools import chain
from typing import TYPE_CHECKING
from typing import Any

from .callbacks import CallbackSpec
from .callbacks import SpecReference
from .engines.base import BaseEngine
from .orderedset import OrderedSet
from .spec_parser import Functions
from .spec_parser import UnsupportedExpression
from .spec_parser import names_in_boolean_expr
from .spec_parser import replace_operators
from .state import State
from .transition import Transition

if TYPE_CHECKING:
    from .statemachine import StateChart


_CONDITION_SOURCE_KEYS = (
    "conditions",
    "condition_inputs",
    "condition_values",
    "condition_data",
    "guard_values",
    "guards",
    "inputs",
    "values",
    "data",
    "context",
    "known",
)


class PreviewStates(list[State]):
    """A list of states that also compares equal to a list of ids, values or names."""

    @staticmethod
    def _state_matches(state: State, expected: Any) -> bool:
        if isinstance(expected, State):
            return state == expected
        if expected is state:
            return True
        return expected in (state.id, state.value, state.name, str(state))

    def __eq__(self, other: object) -> bool:
        if isinstance(other, (list, tuple, set, OrderedSet)):
            expected = list(other)
            if len(expected) != len(self):
                return False
            return all(
                self._state_matches(state, item)
                for state, item in zip(self, expected, strict=True)
            )
        return super().__eq__(other)

    def __ne__(self, other: object) -> bool:
        return not self == other


class PreviewConditions(tuple):
    """Condition names that compare equal to a tuple, list or set of names."""

    def __eq__(self, other: object) -> bool:
        if isinstance(other, (list, tuple, set, OrderedSet)):
            return list(self) == list(other)
        return super().__eq__(other)

    def __ne__(self, other: object) -> bool:
        return not self == other

    __hash__ = tuple.__hash__


class PreviewStateId(str):
    """A state id that also exposes the state it came from."""

    state: "State"

    def __new__(cls, state: State):
        value = str.__new__(cls, state.id)
        value.state = state
        return value

    @property
    def id(self) -> str:
        return self.state.id

    @property
    def value(self):
        return self.state.value

    @property
    def name(self) -> str:
        return self.state.name


class PreviewIdList(list[PreviewStateId]):
    """Ordered state ids that compare equal to a list, tuple or set."""

    def __eq__(self, other: object) -> bool:
        if isinstance(other, (list, tuple, set, OrderedSet)):
            expected = list(other)
            if len(expected) != len(self):
                return False
            return all(
                PreviewStates._state_matches(state_id.state, item)
                for state_id, item in zip(self, expected, strict=True)
            )
        return super().__eq__(other)

    def __ne__(self, other: object) -> bool:
        return not self == other


def _state_ids(states: Iterable[State]) -> PreviewIdList:
    return PreviewIdList(PreviewStateId(state) for state in states)


def _state_values(states: Iterable[State]) -> OrderedSet:
    return OrderedSet(state.value for state in states)


@dataclass
class PreviewPending:
    """A judgement that a preview could not resolve without executing a callback."""

    message: str
    conditions: PreviewConditions = PreviewConditions()
    """Guard names or expressions whose value is needed to continue."""

    would_continue_if: dict[str, bool] = field(default_factory=dict)
    """The value each condition would need for the candidate transition to continue."""

    event: "str | None" = None
    step: int = 0
    automatic: bool = False
    state: "State | None" = None
    transition: "Transition | None" = None
    known: dict[str, Any] = field(default_factory=dict)
    configuration: OrderedSet = field(default_factory=OrderedSet)
    reason: str = "condition"
    alternatives: list["Transition"] = field(default_factory=list)

    @property
    def condition_names(self) -> tuple[str, ...]:
        return self.conditions

    @property
    def condition(self) -> "str | None":
        return self.conditions[0] if self.conditions else None

    @property
    def names(self) -> tuple[str, ...]:
        return self.conditions

    @property
    def missing(self) -> tuple[str, ...]:
        return self.conditions

    @property
    def unknown(self) -> tuple[str, ...]:
        return self.conditions

    @property
    def source(self) -> "State | None":
        return self.transition.source if self.transition is not None else None

    @property
    def target(self) -> "State | None":
        return self.transition.target if self.transition is not None else None

    @property
    def location(self) -> dict[str, Any]:
        return {
            "step": self.step,
            "event": self.event,
            "state": self.state.id if self.state is not None else None,
            "source": self.source.id if self.source is not None else None,
            "target": self.target.id if self.target is not None else None,
            "automatic": self.automatic,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "reason": self.reason,
            "message": self.message,
            "conditions": list(self.conditions),
            "would_continue_if": dict(self.would_continue_if),
            "event": self.event,
            "step": self.step,
            "automatic": self.automatic,
            "state": self.state.id if self.state is not None else None,
            "source": self.source.id if self.source is not None else None,
            "target": self.target.id if self.target is not None else None,
            "known": dict(self.known),
            "configuration": _state_ids(self.configuration),
        }

    def __getitem__(self, key: str) -> Any:
        return self.to_dict()[key]

    def as_dict(self) -> dict[str, Any]:
        return self.to_dict()

    def keys(self):
        return self.to_dict().keys()

    def get(self, key: str, default: Any = None) -> Any:
        return self.to_dict().get(key, default)


@dataclass
class PreviewStep:
    """One microstep in a preview: the selected transitions and the state movement."""

    transitions: list["Transition"]
    event: "str | None"
    automatic: bool
    previous_configuration: OrderedSet
    exit_states: PreviewStates
    enter_states: PreviewStates
    configuration: OrderedSet
    emitted_events: list[str] = field(default_factory=list)
    terminated: bool = False

    @property
    def transition(self) -> "Transition | None":
        return self.transitions[0] if self.transitions else None

    @property
    def selected_transition(self) -> "Transition | None":
        return self.transition

    @property
    def chosen_transition(self) -> "Transition | None":
        return self.transition

    @property
    def selected_transitions(self) -> list["Transition"]:
        return self.transitions

    @property
    def event_id(self) -> "str | None":
        return self.event

    @property
    def is_automatic(self) -> bool:
        return self.automatic

    @property
    def exits(self) -> list[str]:
        return _state_ids(self.exit_states)

    @property
    def exited(self) -> list[str]:
        return self.exits

    @property
    def exited_states(self) -> PreviewStates:
        return self.exit_states

    @property
    def entered(self) -> list[str]:
        return _state_ids(self.enter_states)

    @property
    def entered_states(self) -> PreviewStates:
        return self.enter_states

    @property
    def enters(self) -> list[str]:
        return self.entered

    @property
    def configuration_values(self) -> OrderedSet:
        return _state_values(self.configuration)

    @property
    def configuration_ids(self) -> list[str]:
        return _state_ids(self.configuration)

    @property
    def source(self) -> "State | None":
        return self.transition.source if self.transition is not None else None

    @property
    def target(self) -> "State | None":
        return self.transition.target if self.transition is not None else None

    @property
    def description(self) -> str:
        event = self.event or "automatic"
        source = self.source.id if self.source is not None else "?"
        target = self.target.id if self.target is not None else "?"
        exits = ", ".join(self.exits) or "-"
        enters = ", ".join(self.entered) or "-"
        return f"{event}: {source} -> {target} (exit: {exits}; enter: {enters})"

    @property
    def execution_trace(self) -> list[dict[str, Any]]:
        """The movement in the order a real microstep performs it."""
        records: list[dict[str, Any]] = []
        for state in self.exit_states:
            records.append(
                {
                    "action": "exit",
                    "state": state.id,
                    "event": self.event,
                    "automatic": self.automatic,
                }
            )
        for transition in self.transitions:
            records.append(
                {
                    "action": "transition",
                    "source": transition.source.id,
                    "target": transition.target.id if transition.target is not None else None,
                    "event": self.event,
                    "automatic": self.automatic,
                }
            )
        for state in self.enter_states:
            records.append(
                {
                    "action": "enter",
                    "state": state.id,
                    "event": self.event,
                    "automatic": self.automatic,
                }
            )
        return records

    def to_dict(self) -> dict[str, Any]:
        return {
            "event": self.event,
            "automatic": self.automatic,
            "transitions": [_transition_id(t) for t in self.transitions],
            "exited": self.exits,
            "entered": self.entered,
            "configuration": self.configuration_ids,
            "emitted_events": list(self.emitted_events),
            "terminated": self.terminated,
        }

    def __getitem__(self, key: str) -> Any:
        return self.to_dict()[key]

    def as_dict(self) -> dict[str, Any]:
        return self.to_dict()

    def keys(self):
        return self.to_dict().keys()

    def get(self, key: str, default: Any = None) -> Any:
        return self.to_dict().get(key, default)


def _transition_id(transition: Transition) -> str:
    source = transition.source.id
    target = transition.target.id if transition.target is not None else None
    event = transition.event or "automatic"
    return f"{event}:{source}->{target}"


@dataclass
class PreviewResult:
    """The result of a read-only preview."""

    event: "str | None"
    initial_configuration: OrderedSet
    configuration: OrderedSet
    steps: list[PreviewStep] = field(default_factory=list)
    pending: list[PreviewPending] = field(default_factory=list)
    terminated: bool = False
    suppressed_callbacks: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        return "pending" if self.pending else "complete"

    @property
    def is_complete(self) -> bool:
        return not self.pending

    @property
    def complete(self) -> bool:
        return self.is_complete

    @property
    def is_deterministic(self) -> bool:
        return self.is_complete

    @property
    def is_pending(self) -> bool:
        return bool(self.pending)

    @property
    def has_pending(self) -> bool:
        return self.is_pending

    @property
    def has_transitions(self) -> bool:
        return bool(self.steps)

    @property
    def transitions(self) -> list["Transition"]:
        return [t for step in self.steps for t in step.transitions]

    @property
    def selected_transition(self) -> "Transition | None":
        return self.transitions[0] if self.transitions else None

    @property
    def chosen_transition(self) -> "Transition | None":
        return self.selected_transition

    @property
    def selected_transitions(self) -> list["Transition"]:
        return self.transitions

    @property
    def chosen_transitions(self) -> list["Transition"]:
        return self.transitions

    @property
    def selected(self) -> list["Transition"]:
        return self.transitions

    @property
    def automatic_steps(self) -> list[PreviewStep]:
        return [step for step in self.steps if step.automatic]

    @property
    def exit_states(self) -> PreviewStates:
        return PreviewStates(state for step in self.steps for state in step.exit_states)

    @property
    def exited_states(self) -> PreviewStates:
        return self.exit_states

    @property
    def enter_states(self) -> PreviewStates:
        return PreviewStates(state for step in self.steps for state in step.enter_states)

    @property
    def entered_states(self) -> PreviewStates:
        return self.enter_states

    @property
    def exited(self) -> list[str]:
        return _state_ids(self.exit_states)

    @property
    def entered(self) -> list[str]:
        return _state_ids(self.enter_states)

    @property
    def configuration_values(self) -> OrderedSet:
        return _state_values(self.configuration)

    @property
    def final_configuration(self) -> OrderedSet:
        return self.configuration

    @property
    def final_configuration_values(self) -> OrderedSet:
        return self.configuration_values

    @property
    def configuration_ids(self) -> list[str]:
        return _state_ids(self.configuration)

    @property
    def trace(self) -> list[PreviewStep]:
        return self.steps

    @property
    def execution_trace(self) -> list[dict[str, Any]]:
        """Flattened exit/transition/enter records, in real execution order."""
        return [record for step in self.steps for record in step.execution_trace]

    @property
    def trace_records(self) -> list[dict[str, Any]]:
        return self.execution_trace

    @property
    def plan(self) -> list[PreviewStep]:
        return self.steps

    @property
    def unknowns(self) -> list[PreviewPending]:
        return self.pending

    @property
    def unresolved(self) -> list[PreviewPending]:
        return self.pending

    @property
    def pending_conditions(self) -> PreviewConditions:
        return PreviewConditions(name for item in self.pending for name in item.conditions)

    @property
    def unknown_conditions(self) -> PreviewConditions:
        return self.pending_conditions

    @property
    def exits(self) -> list[str]:
        return self.exited

    @property
    def enters(self) -> list[str]:
        return self.entered

    @property
    def explanation(self) -> str:
        lines = []
        if self.initial_configuration:
            lines.append(f"start: {', '.join(_state_ids(self.initial_configuration))}")
        for step in self.steps:
            lines.append(step.description)
        for item in self.pending:
            lines.append(f"pending at step {item.step}: {item.message}")
        if not self.steps and not self.pending:
            lines.append("no transition")
        lines.append(f"end: {', '.join(self.configuration_ids)}")
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event": self.event,
            "status": self.status,
            "is_complete": self.is_complete,
            "has_transitions": self.has_transitions,
            "initial_configuration": _state_ids(self.initial_configuration),
            "configuration": self.configuration_ids,
            "configuration_values": list(self.configuration_values),
            "steps": [step.to_dict() for step in self.steps],
            "transitions": [_transition_id(t) for t in self.transitions],
            "exited": self.exited,
            "entered": self.entered,
            "pending": [item.to_dict() for item in self.pending],
            "terminated": self.terminated,
            "suppressed_callbacks": list(self.suppressed_callbacks),
        }

    def keys(self):
        return self.to_dict().keys()

    def items(self):
        return self.to_dict().items()

    def get(self, key: str, default: Any = None) -> Any:
        return self.to_dict().get(key, default)

    def as_dict(self) -> dict[str, Any]:
        return self.to_dict()

    def __getitem__(self, key: "int | slice | str"):
        if isinstance(key, (int, slice)):
            return self.steps[key]
        return self.to_dict()[key]

    def __len__(self) -> int:
        return len(self.steps)

    def __contains__(self, key: object) -> bool:
        if isinstance(key, str):
            return key in self.to_dict()
        return key in self.steps

    def __bool__(self) -> bool:
        return True

    def __await__(self):
        yield from ()
        return self

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(event={self.event!r}, status={self.status!r}, "
            f"steps={self.steps!r}, pending={self.pending!r})"
        )

    def __str__(self) -> str:
        return self.explanation


@dataclass
class _ConditionOutcome:
    value: "bool | None"
    unknown: tuple[str, ...] = ()
    required: dict[str, bool] = field(default_factory=dict)
    known: dict[str, Any] = field(default_factory=dict)


class _UnknownValue:
    """A guard operand whose value was not supplied."""

    def __init__(self, names: Iterable[str]):
        self.names = frozenset(names)


def _unknown_names(values: Iterable[Any]) -> set[str]:
    names: set[str] = set()
    for value in values:
        if isinstance(value, _UnknownValue):
            names.update(value.names)
    return names


_COMPARISONS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
}


class _ExpressionEvaluator:
    """Three-valued evaluator for the boolean-guard DSL.

    Mirrors the DSL's ``and``/``or``/``not`` short-circuiting: an unneeded name
    is never looked up, so an expression such as ``known_false and external``
    can be resolved without asking for ``external``.
    """

    def __init__(self, known: dict[str, Any], builtins: dict[str, Any]):
        self.known = known
        self.builtins = builtins

    def evaluate(self, node):
        match node:
            case ast.Expression():
                return self.evaluate(node.body)
            case ast.Name(id=name):
                if name in self.known:
                    return self.known[name]
                return _UnknownValue([name])
            case ast.Constant(value=value):
                return value
            case ast.UnaryOp(op=ast.Not()):
                value = self.evaluate(node.operand)
                if isinstance(value, _UnknownValue):
                    return value
                return not value
            case ast.BoolOp(op=ast.And()):
                unknown: set[str] = set()
                for child in node.values:
                    value = self.evaluate(child)
                    if isinstance(value, _UnknownValue):
                        unknown.update(value.names)
                    elif not value:
                        return False
                return _UnknownValue(unknown) if unknown else True
            case ast.BoolOp(op=ast.Or()):
                unknown = set()
                for child in node.values:
                    value = self.evaluate(child)
                    if isinstance(value, _UnknownValue):
                        unknown.update(value.names)
                    elif value:
                        return True
                return _UnknownValue(unknown) if unknown else False
            case ast.Compare(left=left_node, ops=ops, comparators=comparators):
                left = self.evaluate(left_node)
                unknown = set()
                for op, comparator in zip(ops, comparators, strict=True):
                    right = self.evaluate(comparator)
                    unknown.update(_unknown_names([left, right]))
                    if isinstance(left, _UnknownValue) or isinstance(right, _UnknownValue):
                        left = right
                        continue
                    if not _COMPARISONS[type(op)](left, right):
                        return False
                    left = right
                return _UnknownValue(unknown) if unknown else True
            case ast.Call(func=ast.Name(id=func_id), args=args):
                if not all(isinstance(arg, ast.Constant) for arg in args):
                    raise UnsupportedExpression("Function arguments must be constants")
                constructor = Functions.get(func_id)
                function = constructor(*(arg.value for arg in args))
                return function(**self.builtins)
            case _:
                raise UnsupportedExpression(
                    f"Unsupported expression structure: {node.__class__.__name__}"
                )


class _PreviewMachineView:
    """The subset of ``StateChart`` the engine's pure configuration helpers need."""

    def __init__(self, machine: "StateChart"):
        self.machine = machine
        self.configuration = OrderedSet(machine.configuration)
        self.history_values = {
            key: list(values) for key, values in machine.history_values.items()
        }
        self.atomic_configuration_update = machine.atomic_configuration_update
        self.enable_self_transition_entries = machine.enable_self_transition_entries
        self.allow_event_without_transition = machine.allow_event_without_transition
        self.model = machine.model


class _PreviewEngine(BaseEngine):
    """Runs only the engine's pure selection and plan computations."""

    def __init__(self, machine: "StateChart", conditions: dict[Any, Any]):
        self.sm = _PreviewMachineView(machine)  # type: ignore[assignment]
        self.conditions = conditions
        self.current_event: Any = None
        self._debug = lambda *args, **kwargs: None
        self._log_id = f"[preview:{machine.name}]"

    @property
    def configuration(self) -> OrderedSet:
        return self.sm.configuration

    @configuration.setter
    def configuration(self, value: OrderedSet):
        self.sm.configuration = value

    def _lookup_input(self, spec: CallbackSpec) -> "tuple[bool, Any]":
        candidates = [spec.func, spec.attr_name]
        if spec.reference is SpecReference.PROPERTY:
            candidates = [spec.attr_name]
        for candidate in candidates:
            try:
                if candidate in self.conditions:
                    return True, self.conditions[candidate]
            except TypeError:  # pragma: no cover - unhashable callback
                continue
        return False, None

    def _expression_value(self, expression: str, transition: Transition) -> _ConditionOutcome:
        if expression in self.conditions:
            value = self.conditions[expression]
            return _ConditionOutcome(bool(value), known={expression: value})

        builtins = {
            "machine": self.sm,
            "model": self.sm.model,
            "event": self.current_event,
            "transition": transition,
            "state": transition.source,
            "source": transition.source,
            "target": transition.target,
        }
        names = {
            name
            for name in names_in_boolean_expr(expression)
            if name not in Functions.registry
        }
        known = {name: self.conditions[name] for name in names if name in self.conditions}
        known.update({name: value for name, value in builtins.items() if name in names})

        try:
            tree = ast.parse(replace_operators(expression), mode="eval")
            value = _ExpressionEvaluator(known, builtins).evaluate(tree)
        except (UnsupportedExpression, SyntaxError, KeyError, TypeError, ValueError):
            missing = tuple(sorted(names)) or (expression,)
            return _ConditionOutcome(
                None,
                unknown=missing,
                required={name: True for name in missing},
                known=known,
            )
        if isinstance(value, _UnknownValue):
            unknown = tuple(sorted(value.names))
            return _ConditionOutcome(
                None,
                unknown=unknown,
                required={name: True for name in unknown},
                known=known,
            )
        return _ConditionOutcome(bool(value), known=known)

    def _spec_outcome(self, spec: CallbackSpec, transition: Transition) -> _ConditionOutcome:
        expected = spec.expected_value is not False
        if isinstance(spec.func, str) and spec.may_contain_boolean_expression:
            outcome = self._expression_value(spec.func, transition)
        else:
            found, value = self._lookup_input(spec)
            if not found:
                label = spec.attr_name or str(spec.func)
                return _ConditionOutcome(
                    None,
                    unknown=(label,),
                    required={label: expected},
                )
            outcome = _ConditionOutcome(True, known={spec.attr_name: value})

        if outcome.value is None:
            outcome.required = {
                name: expected for name in outcome.unknown
            } or outcome.required
            return outcome
        return _ConditionOutcome(
            bool(outcome.value) == expected,
            known=outcome.known,
        )

    def transition_conditions(self, transition: Transition) -> _ConditionOutcome:
        unknowns: list[str] = []
        required: dict[str, bool] = {}
        known: dict[str, Any] = {}
        any_false = False
        any_unknown = False

        for spec in transition.cond:
            outcome = self._spec_outcome(spec, transition)
            known.update(outcome.known)
            if outcome.value is False:
                any_false = True
            elif outcome.value is None:
                any_unknown = True
                unknowns.extend(outcome.unknown)
                required.update(outcome.required)

        if any_false:
            return _ConditionOutcome(False, known=known)
        if any_unknown:
            return _ConditionOutcome(
                None,
                unknown=tuple(dict.fromkeys(unknowns)),
                required=required,
                known=known,
            )
        return _ConditionOutcome(True, known=known)

    def _pending(
        self,
        state: State,
        transition: Transition,
        outcome: _ConditionOutcome,
        event: "str | None",
        step: int,
        automatic: bool,
    ) -> PreviewPending:
        conditions = outcome.unknown
        source = transition.source.id
        target = transition.target.id if transition.target is not None else None
        labels = ", ".join(repr(name) for name in conditions)
        event_label = event or "automatic"
        message = (
            f"Condition {labels} on transition {event_label}:{source}->{target} "
            "needs an explicit value to continue; the callback was not executed."
        )
        return PreviewPending(
            message=message,
            conditions=PreviewConditions(conditions),
            would_continue_if=dict(outcome.required),
            event=event,
            step=step,
            automatic=automatic,
            state=state,
            transition=transition,
            known=dict(outcome.known),
            configuration=OrderedSet(self.sm.configuration),
        )

    def _first_transition(
        self,
        state: State,
        event: "str | None",
        predicate,
        step: int,
        automatic: bool,
    ) -> "tuple[Transition | None, PreviewPending | None]":
        for candidate_state in chain([state], state.ancestors()):
            for transition in candidate_state.transitions:
                if transition.initial or not predicate(transition, event):
                    continue
                outcome = self.transition_conditions(transition)
                if outcome.value is True:
                    return transition, None
                if outcome.value is None:
                    return None, self._pending(
                        state, transition, outcome, event, step, automatic
                    )
        return None, None

    def select(
        self,
        event: "str | None",
        predicate,
        step: int,
        automatic: bool,
    ) -> "tuple[OrderedSet[Transition], list[PreviewPending]]":
        selected = OrderedSet[Transition]()
        pending: list[PreviewPending] = []
        for state in [s for s in self.sm.configuration if s.is_atomic]:
            transition, pending_item = self._first_transition(
                state, event, predicate, step, automatic
            )
            if transition is not None:
                selected.add(transition)
            if pending_item is not None:
                pending.append(pending_item)

        if pending:
            return OrderedSet(), pending
        return self._filter_conflicting_transitions(selected), []

    def select_event(self, event: "str | None", step: int, automatic: bool):
        self.current_event = event
        if event is None:
            return self.select(
                None, lambda transition, _event: transition.is_eventless, step, True
            )
        return self.select(
            event,
            lambda transition, trigger: transition.match(trigger),
            step,
            automatic,
        )

    def take(
        self,
        transitions: list[Transition],
        event: "str | None",
        automatic: bool,
    ) -> PreviewStep:
        previous_configuration = self.sm.configuration
        self.current_event = event
        ordered_exits, exit_states = self._prepare_exit_states(transitions)
        ordered_entries, _default_entry, _history, new_configuration = (
            self._prepare_entry_states(transitions, exit_states, previous_configuration)
        )
        self.sm.configuration = new_configuration

        entered = PreviewStates(info.state for info in ordered_entries)
        emitted: list[str] = []
        terminated = False
        for info in ordered_entries:
            state = info.state
            if not state.final:
                continue
            parent = state.parent
            if parent is None:
                terminated = True
                continue
            emitted.append(f"done.state.{parent.id}")
            grandparent = parent.parent
            if grandparent is not None and grandparent.parallel:
                if all(self.is_in_final_state(child) for child in grandparent.states):
                    emitted.append(f"done.state.{grandparent.id}")
                    if grandparent.parent is None:
                        terminated = True

        return PreviewStep(
            transitions=list(transitions),
            event=event,
            automatic=automatic,
            previous_configuration=previous_configuration,
            exit_states=PreviewStates(info.state for info in ordered_exits),
            enter_states=entered,
            configuration=new_configuration,
            emitted_events=list(dict.fromkeys(emitted)),
            terminated=terminated,
        )


class Preview:
    """Entry point for :meth:`StateChart.preview` and its aliases."""

    @classmethod
    def run(
        cls,
        machine: "StateChart",
        event: Any,
        conditions: Any = None,
        **kwargs,
    ) -> PreviewResult:
        max_steps = kwargs.pop("max_steps", 1000)
        inputs = cls._merge_conditions(conditions, kwargs)
        event_id = cls._event_id(event)
        engine = _PreviewEngine(machine, inputs)
        initial_configuration = OrderedSet(machine.configuration)
        result = PreviewResult(
            event=event_id,
            initial_configuration=initial_configuration,
            configuration=initial_configuration,
            suppressed_callbacks=[],
        )

        selected, pending = engine.select_event(event_id, step=1, automatic=False)
        result.pending.extend(pending)
        if result.pending:
            result.configuration = engine.configuration
            return result

        internal_events: list[str] = []
        if selected:
            step = engine.take(list(selected), event_id, automatic=False)
            result.steps.append(step)
            result.terminated = step.terminated
            internal_events.extend(step.emitted_events)

        while not result.terminated and len(result.steps) < max_steps:
            selected, pending = engine.select_event(
                None, step=len(result.steps) + 1, automatic=True
            )
            if pending:
                result.pending.extend(pending)
                break
            if selected:
                step = engine.take(list(selected), None, automatic=True)
                result.steps.append(step)
                result.terminated = step.terminated
                internal_events.extend(step.emitted_events)
                continue

            if internal_events:
                internal_event = internal_events.pop(0)
                selected, pending = engine.select_event(
                    internal_event, step=len(result.steps) + 1, automatic=True
                )
                if pending:
                    result.pending.extend(pending)
                    break
                if selected:
                    step = engine.take(list(selected), internal_event, automatic=True)
                    result.steps.append(step)
                    result.terminated = step.terminated
                    internal_events.extend(step.emitted_events)
                    continue
                if not internal_events:
                    break
                continue
            break

        if len(result.steps) >= max_steps and not result.pending and not result.terminated:
            result.pending.append(
                PreviewPending(
                    reason="step_limit",
                    message=f"Preview stopped after {max_steps} steps.",
                    step=len(result.steps) + 1,
                    configuration=OrderedSet(engine.configuration),
                )
            )

        result.configuration = engine.configuration
        return result

    @staticmethod
    def _event_id(event: Any) -> "str | None":
        if event is None:
            return None
        return getattr(event, "id", event)

    @staticmethod
    def _merge_conditions(conditions: Any, kwargs: dict[str, Any]) -> dict[Any, Any]:
        merged: dict[Any, Any] = {}
        sources = [conditions]
        for key in _CONDITION_SOURCE_KEYS:
            if key in kwargs:
                sources.append(kwargs.pop(key))
        for source in sources:
            if source is None:
                continue
            if isinstance(source, Mapping):
                merged.update(source)
            elif isinstance(source, str):
                merged[source] = True
            elif isinstance(source, Iterable):
                merged.update({name: True for name in source})
            else:
                raise TypeError("Preview conditions must be a mapping, a name, or an iterable")
        merged.update(kwargs)
        return merged

def preview_event(machine: "StateChart", event: Any, conditions: Any = None, **kwargs):
    """Module-level shortcut for :meth:`StateChart.preview`."""
    return Preview.run(machine, event, conditions=conditions, **kwargs)


def simulate(machine: "StateChart", event: Any, conditions: Any = None, **kwargs):
    """Alias for :func:`preview_event`."""
    return Preview.run(machine, event, conditions=conditions, **kwargs)


dry_run = simulate
dry_run_event = simulate
explain = simulate
explain_event = simulate
plan_event = simulate
simulate_event = simulate
preview = preview_event
