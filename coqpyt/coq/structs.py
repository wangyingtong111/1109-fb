import time
from enum import Enum
from typing import Any, Optional, List, Union, Callable

from coqpyt.lsp.structs import Diagnostic, Position
from coqpyt.coq.lsp.structs import RangedSpan, GoalAnswer


class SegmentType(Enum):
    MODULE = 1
    MODULE_TYPE = 2
    SECTION = 3


class TermType(Enum):
    THEOREM = 1
    LEMMA = 2
    DEFINITION = 3
    NOTATION = 4
    INDUCTIVE = 5
    COINDUCTIVE = 6
    RECORD = 7
    CLASS = 8
    INSTANCE = 9
    FIXPOINT = 10
    COFIXPOINT = 11
    SCHEME = 12
    VARIANT = 13
    FACT = 14
    REMARK = 15
    COROLLARY = 16
    PROPOSITION = 17
    PROPERTY = 18
    OBLIGATION = 19
    TACTIC = 20
    RELATION = 21
    SETOID = 22
    FUNCTION = 23
    DERIVE = 24
    EQUATION = 25
    OTHER = 100


class SegmentStack:
    def __init__(self):
        self.modules: List[str] = []
        self.module_types: List[str] = []
        self.sections: List[str] = []
        self.stack: List[SegmentType] = []
        self.__current = -1

    def __match_apply(self, type: SegmentType, operation: Callable, *args: Any):
        match type:
            case SegmentType.MODULE:
                operation(self.modules, *args)
            case SegmentType.MODULE_TYPE:
                operation(self.module_types, *args)
            case SegmentType.SECTION:
                operation(self.sections, *args)

    def push(self, name: str, type: SegmentType):
        self.__current += 1
        self.stack.insert(self.__current, type)
        self.__match_apply(type, list.append, name)

    def pop(self):
        self.__match_apply(self.stack.pop(self.__current), list.pop)
        self.__current -= 1

    def go_forward(self, name: str):
        self.__current += 1
        self.__match_apply(self.stack[self.__current], list.append, name)

    def go_back(self):
        self.__match_apply(self.stack[self.__current], list.pop)
        self.__current -= 1


class Step(object):
    def __init__(self, text: str, short_text: str, ast: RangedSpan):
        self.text = text
        self.short_text = short_text
        self.ast = ast
        self.diagnostics: List[Diagnostic] = []

    def __repr__(self) -> str:
        return self.text


class Term:
    def __init__(
        self,
        step: Step,
        type: TermType,
        file_path: str,
        module: List[str],
    ):
        """Term of a Coq file.

        Args:
            text (str): The textual representation of the term.
            ast (RangedSpan): The ast representation of the term.
            term_type (TermType): The type of the term.
            file_path (str): The file where the term is.
            module (str): The module where the term is.
        """
        self.step = step
        self.type = type
        self.file_path = file_path
        self.module = module

    def __eq__(self, __value: object) -> bool:
        if not isinstance(__value, Term):
            return False
        return __value.text == self.text

    def __hash__(self) -> int:
        return hash(self.text)

    def __repr__(self) -> str:
        return self.text

    @property
    def text(self) -> str:
        return self.step.short_text

    @property
    def ast(self) -> RangedSpan:
        return self.step.ast


class GoalObservation:
    """An immutable description of one request for a proof state.

    A lazy :class:`ProofStep` does not store a bound method that resolves
    against the *latest* document.  It stores the document URI, document
    version and position that the caller actually observed.  Resolving an
    observation therefore either returns the result cached for that exact
    version or fails explicitly; it never re-targets a shifted position in a
    newer document.
    """

    def __init__(
        self,
        uri: str,
        version: int,
        position: Position,
        resolver: Optional[Callable[[], GoalAnswer]] = None,
        result: Optional[GoalAnswer] = None,
        created_at: Optional[float] = None,
        cache_key=None,
    ):
        self.uri = uri
        self.version = version
        self.position = Position(position.line, position.character)
        self.created_at = time.time() if created_at is None else created_at
        self.requested_at: Optional[float] = None
        self.resolved_at: Optional[float] = None
        self.cache_key = cache_key
        self._resolver = resolver
        self._result = result
        if self._result is not None:
            if self.requested_at is None:
                self.requested_at = self.created_at
            stamp_goal_answer(
                self._result,
                uri=self.uri,
                version=self.version,
                position=self.position,
                requested_at=self.requested_at,
            )
            self._result.observation = self
        self._pinned = False
        self._resolving = False
        self._stale = False
        self.stale_reason: Optional[str] = None

    def __repr__(self) -> str:
        state = "cached" if self._result is not None else "lazy"
        return (
            f"GoalObservation({self.uri!r}, version={self.version}, "
            f"position={self.position.line}:{self.position.character}, {state})"
        )

    def __call__(self, position: Optional[Position] = None) -> GoalAnswer:
        # Keeping the object callable is convenient for backwards compatibility
        # with ProofStep's original lazy-callable representation.  The stored
        # position wins: a later caller cannot accidentally move the query.
        return self.resolve()

    @property
    def result(self) -> Optional[GoalAnswer]:
        return self._result

    @property
    def goals(self) -> GoalAnswer:
        return self.resolve()

    @property
    def pinned(self) -> bool:
        return self._pinned

    @property
    def observed_version(self) -> int:
        return self.version

    @property
    def document_uri(self) -> str:
        return self.uri

    @property
    def timestamp(self) -> Optional[float]:
        return self.requested_at if self.requested_at is not None else self.created_at

    @property
    def available(self) -> bool:
        """Whether this observation can return a concrete answer right now."""
        return self._result is not None

    @property
    def stale(self) -> bool:
        return self._stale

    def pin(self) -> "GoalObservation":
        """Keep the observation attached to this historical proof step."""
        self._pinned = True
        return self

    def resolve(self) -> GoalAnswer:
        if self._result is not None:
            return self._result
        if self._resolver is None:
            raise RuntimeError("Goal observation has no resolver")
        if self._resolving:
            raise RuntimeError("Goal observation is already being resolved")

        self._resolving = True
        if self.requested_at is None:
            self.requested_at = time.time()
        try:
            result = self._resolver()
            stamp_goal_answer(
                result,
                uri=self.uri,
                version=self.version,
                position=self.position,
                requested_at=self.requested_at,
            )
            if result is not None:
                result.observation = self
        except Exception as error:
            from coqpyt.coq.exceptions import GoalUnavailableException

            if isinstance(error, GoalUnavailableException):
                self._stale = True
                self.stale_reason = str(error)
            raise
        finally:
            self._resolving = False

        self._result = result
        self.resolved_at = time.time()
        return result


def stamp_goal_answer(
    answer: Optional[GoalAnswer],
    uri: str,
    version: int,
    position: Optional[Position] = None,
    requested_at: Optional[float] = None,
) -> Optional[GoalAnswer]:
    """Attach provenance to a GoalAnswer without changing its public shape.

    ``GoalAnswer.textDocument`` remains the authoritative coq-lsp response.
    The additional attributes make it possible to tell which observation a
    step belongs to, even after a proof file has been edited.
    """
    if answer is None:
        return None

    response_version = None
    if getattr(answer, "textDocument", None) is not None:
        response_version = getattr(answer.textDocument, "version", None)
        response_uri = getattr(answer.textDocument, "uri", None)
    else:
        response_uri = None

    answer.document_uri = uri
    answer.observed_version = version
    answer.response_version = response_version
    answer.requested_at = requested_at
    if position is not None:
        answer.observation_position = Position(position.line, position.character)
    if response_uri is not None:
        answer.response_uri = response_uri
    return answer


class ProofStep:
    MAX_GOAL_HISTORY = 8

    def __init__(
        self,
        step: Step,
        goals: Union[
            GoalAnswer,
            Callable[[Position], GoalAnswer],
            GoalObservation,
        ],
        context: List[Term],
    ):
        self.step = step
        self._goals = goals
        self.observation = goals if isinstance(goals, GoalObservation) else None
        self._history: List[GoalObservation] = []
        self.context = context

    def __repr__(self) -> str:
        return repr(self.step)

    @property
    def goals(self) -> GoalAnswer:
        if isinstance(self._goals, GoalObservation):
            self._goals = self._goals.resolve()
        if callable(self._goals):
            self._goals = self._goals(self.ast.range.start)
        return self._goals

    @goals.setter
    def goals(
        self,
        goals: Union[
            GoalAnswer, Callable[[Position], GoalAnswer], GoalObservation
        ],
    ):
        if isinstance(self._goals, GoalObservation) and self._goals is not goals:
            self._remember(self._goals)
        self._goals = goals
        self.observation = goals if isinstance(goals, GoalObservation) else None

    def _remember(self, observation: Optional[GoalObservation]):
        if observation is None:
            return
        if observation in self._history:
            return
        self._history.append(observation)
        del self._history[: max(0, len(self._history) - self.MAX_GOAL_HISTORY)]

    @property
    def goals_history(self) -> List[GoalObservation]:
        """Previous observations of this step, retained with bounded callers."""
        return self._history

    def observe_goals(self, resolve: bool = False) -> GoalObservation:
        """Pin the current observation so later edits cannot repurpose it."""
        if isinstance(self._goals, GoalObservation):
            observation = self._goals
        else:
            observation = self.observation
        if observation is None:
            # A concrete answer has no lazy observation.  Keep the answer as
            # the record; callers can still read it after the file changes.
            return self._goals  # type: ignore[return-value]
        if resolve:
            observation.resolve()
        observation.pin()
        return observation

    def snapshot_goals(self) -> GoalObservation:
        """Resolve and pin the goal record while its version is still current."""
        return self.observe_goals(resolve=True)

    pin_goals = observe_goals

    def goals_at(self, version: int) -> GoalAnswer:
        """Return the exact goal answer recorded for ``version``.

        Raises GoalUnavailableException if the version was observed but is no
        longer cached, or RuntimeError if this step has no such observation.
        """
        observations = self._history + (
            [self.observation] if self.observation is not None else []
        )
        for observation in observations:
            if observation.version == version:
                return observation.resolve()
        if isinstance(self._goals, GoalAnswer):
            if getattr(self._goals, "observed_version", None) == version:
                return self._goals
        raise RuntimeError("No cached goals for version {}".format(version))

    def with_goals(self, goals) -> "ProofStep":
        """Create the live view for a shifted step while leaving the old
        ProofStep object as a historical record."""
        refreshed = ProofStep(self.step, goals, self.context)
        for historical in self._history:
            refreshed._remember(historical)
        if isinstance(self._goals, GoalObservation):
            refreshed._remember(self._goals)
        elif self.observation is not None:
            refreshed._remember(self.observation)
        return refreshed

    previous_goals = goals_history

    @property
    def observed_version(self) -> Optional[int]:
        if isinstance(self._goals, GoalAnswer):
            return getattr(self._goals, "observed_version", None)
        if self.observation is not None:
            return self.observation.version
        return None

    @property
    def document_uri(self) -> Optional[str]:
        if isinstance(self._goals, GoalAnswer):
            return getattr(self._goals, "document_uri", None)
        if self.observation is not None:
            return self.observation.uri
        return None

    @property
    def ast(self) -> RangedSpan:
        return self.step.ast

    @property
    def text(self) -> str:
        return self.step.text

    @property
    def diagnostics(self) -> List[Diagnostic]:
        return self.step.diagnostics


class ProofTerm(Term):
    def __init__(
        self,
        term: Term,
        context: List[Term],
        steps: List[ProofStep],
        program: Optional[Term] = None,
    ):
        super().__init__(term.step, term.type, term.file_path, term.module)
        self.steps = steps
        self.context = context
        self.program = program
