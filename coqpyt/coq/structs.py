import re
from enum import Enum
from typing import Any, Dict, Iterable, Optional, List, Tuple, Union, Callable, Sequence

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


class ProofStep:
    def __init__(
        self,
        step: Step,
        goals: Union[GoalAnswer, Callable[[Position], GoalAnswer]],
        context: List[Term],
    ):
        self.step = step
        self._goals = goals
        self.context = context

    def __repr__(self) -> str:
        return repr(self.step)

    @property
    def goals(self) -> GoalAnswer:
        if callable(self._goals):
            self._goals = self._goals(self.ast.range.start)
        return self._goals

    @goals.setter
    def goals(self, goals: Union[GoalAnswer, Callable[[Position], GoalAnswer]]):
        self._goals = goals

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


class RuleStatus(str, Enum):
    """Whether an induction rule can be used in the current Coq context.

    ``AVAILABLE`` means that Coq has a declaration with this name and the rule
    was accepted for the requested check.  ``MISSING`` means that no such
    declaration exists.  ``INAPPLICABLE`` means that the declaration exists but
    cannot be applied to the tested goal.
    """

    AVAILABLE = "available"
    FOUND = "available"
    GENERATED = "available"
    MISSING = "missing"
    NOT_GENERATED = "missing"
    INAPPLICABLE = "inapplicable"
    NOT_APPLICABLE = "inapplicable"


class InductionRule(object):
    """A generated (or explicitly declared) induction/elimination rule.

    The rule is discovered from the live Coq context rather than inferred from
    the inductive declaration in the source file.  In particular, ``tree_ind``
    for a mutual ``tree``/``forest`` definition is a one-sided rule: it has a
    predicate only for ``tree`` and no induction hypothesis on ``forest``.  An
    explicit mutual scheme such as ``tree_mut_ind`` has predicates for both
    members and exposes induction hypotheses for both of them.
    """

    def __init__(
        self,
        name: str,
        *,
        member: Optional[str] = None,
        type: Optional[str] = None,
        sort: Optional[str] = None,
        sorts: Optional[List[str]] = None,
        members: Optional[List[str]] = None,
        predicates: Optional[List[str]] = None,
        predicate_members: Optional[Dict[str, str]] = None,
        induction_hypotheses: Optional[List[str]] = None,
        constructor_cases: Optional[List[str]] = None,
        status: RuleStatus = RuleStatus.AVAILABLE,
        error: Optional[str] = None,
        source: Optional[str] = None,
    ):
        self.name = name
        self.member = member
        self.type = type
        self.statement = type
        self.sort = sort
        self.sorts = [] if sorts is None else sorts
        self.members = [] if members is None else members
        self.predicates = [] if predicates is None else predicates
        self.predicate_members = (
            {} if predicate_members is None else predicate_members
        )
        self.induction_hypotheses = (
            [] if induction_hypotheses is None else induction_hypotheses
        )
        self.constructor_cases = (
            [] if constructor_cases is None else constructor_cases
        )
        self.status = status
        self.error = error
        self.source = source

    @property
    def inductive(self) -> Optional[str]:
        """The mutual member eliminated by this rule (alias of ``member``)."""

        return self.member

    @property
    def ihs(self) -> List[str]:
        """Alias of ``induction_hypotheses``."""

        return self.induction_hypotheses

    @property
    def available(self) -> bool:
        return self.status == RuleStatus.AVAILABLE

    @property
    def generated(self) -> bool:
        return self.available

    @property
    def checked(self) -> bool:
        return self.available

    @property
    def missing(self) -> bool:
        return self.status == RuleStatus.MISSING

    @property
    def inapplicable(self) -> bool:
        return self.status == RuleStatus.INAPPLICABLE

    @property
    def is_mutual(self) -> bool:
        """True when the rule provides predicates for several mutual members."""

        return len(self.members) > 1

    @property
    def mutual(self) -> bool:
        return self.is_mutual

    @property
    def one_sided(self) -> bool:
        return not self.is_mutual

    @property
    def covers_mutual_types(self) -> bool:
        return self.is_mutual

    @property
    def covers_both(self) -> bool:
        return self.is_mutual

    @property
    def n_ihs(self) -> int:
        return len(self.induction_hypotheses)

    @property
    def number_of_induction_hypotheses(self) -> int:
        return len(self.induction_hypotheses)

    @property
    def n_constructor_cases(self) -> int:
        return len(self.constructor_cases)

    @property
    def solvable(self) -> bool:
        return self.available

    @property
    def induction_hypothesis_members(self) -> List[str]:
        """Members whose predicates occur in the induction hypotheses."""

        result = []
        for ih in self.induction_hypotheses:
            pred = ih.split()[0] if ih.split() else ""
            member = self.predicate_members.get(pred)
            if member is not None and member not in result:
                result.append(member)
        return result

    def applies_to(self, goal: Union[str, "Goal", None]) -> RuleStatus:
        """Cheap, textual applicability check.

        This is intentionally conservative.  ``ProofFile.test_induction_rule``
        performs the authoritative check by running ``apply`` in the live Coq
        session and inspects the real subgoals.
        """

        if not self.available:
            return self.status
        if goal is None:
            return RuleStatus.AVAILABLE

        goal_ty = goal if isinstance(goal, str) else getattr(goal, "ty", None)
        if not isinstance(goal_ty, str):
            return RuleStatus.INAPPLICABLE

        # The rule must have a predicate for a type that is actually the
        # principal type of the goal.  This avoids promising that a rule for
        # ``forest`` applies to a goal whose variable is a ``tree``.
        goal_names = set(re.findall(r"[A-Za-z0-9_.']+", goal_ty))
        if self.member is not None and self.member in goal_names:
            return RuleStatus.AVAILABLE
        if self.members and any(member in goal_names for member in self.members):
            return RuleStatus.AVAILABLE
        return RuleStatus.INAPPLICABLE

    def __repr__(self) -> str:
        if self.status == RuleStatus.MISSING:
            return f"<induction rule {self.name}: missing>"
        return f"<induction rule {self.name} for {self.member}: {self.status.value}>"


class InductionRuleSet(list):
    """List of :class:`InductionRule` objects with name-based lookup.

    The class behaves like a normal list (iteration, slicing and ``len``) but
    also supports ``rules["tree_ind"]`` and ``rules.get("tree_ind")``.  This
    keeps the result convenient for interactive use without changing the
    existing term-query API.
    """

    def __init__(self, rules: Iterable[InductionRule] = ()):
        super().__init__(rules)

    @property
    def names(self) -> List[str]:
        return [rule.name for rule in self]

    @property
    def available(self) -> List[InductionRule]:
        return [rule for rule in self if rule.available]

    @property
    def missing(self) -> List[InductionRule]:
        return [rule for rule in self if rule.missing]

    def of_member(self, member: str) -> "InductionRuleSet":
        return InductionRuleSet(rule for rule in self if rule.member == member)

    def get(self, name: str, default: Optional[InductionRule] = None):
        for rule in self:
            if rule.name == name:
                return rule
            if rule.name.split(".")[-1] == name.split(".")[-1]:
                return rule
        return default

    def __getitem__(self, key):
        if isinstance(key, str):
            rule = self.get(key)
            if rule is None:
                raise KeyError(key)
            return rule
        return super().__getitem__(key)

    def __contains__(self, key) -> bool:
        if isinstance(key, str):
            return self.get(key) is not None
        return super().__contains__(key)


# Convenient aliases used by different Coq-facing APIs.
EliminationRule = InductionRule
InductionScheme = InductionRule
Rule = InductionRule
RuleSet = InductionRuleSet


_PREDICATE_RE = re.compile(
    r"(?:\(\s*)?([A-Za-z0-9_']+)\s*:\s*([A-Za-z0-9_.']+)\s*->\s*(Prop|Type|Set|SProp)(?:\s*\))?"
)


def _strip_balanced_outer(text: str) -> str:
    text = text.strip()
    while text.startswith("(") and text.endswith(")"):
        depth = 0
        balanced = True
        for i, char in enumerate(text):
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0 and i != len(text) - 1:
                    balanced = False
                    break
        if not balanced:
            break
        text = text[1:-1].strip()
    return text


def _split_top_level(text: str, separator: str) -> List[str]:
    parts, start, depth = [], 0, 0
    i = 0
    while i < len(text):
        char = text[i]
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        elif depth == 0 and text.startswith(separator, i):
            parts.append(text[start:i].strip())
            i += len(separator)
            start = i
            continue
        i += 1
    parts.append(text[start:].strip())
    return parts


def _strip_forall(text: str) -> str:
    """Remove a leading ``forall ...`` binder group, if present."""

    text = text.strip()
    if not text.startswith("forall"):
        return text
    parts = _split_top_level(text, ",")
    return parts[1].strip() if len(parts) > 1 else text


def _split_search_results(text: str) -> List[Tuple[str, str]]:
    results, name, lines = [], None, []

    def flush():
        if name is not None:
            results.append((name, " ".join(" ".join(lines).split())))

    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            flush()
            name, lines = None, []
            continue
        match = re.match(r"^([A-Za-z0-9_.'-]+)\s*:\s*(.*)$", line)
        if match and not raw_line.startswith(" "):
            flush()
            name = match.group(1)
            rest = match.group(2).strip()
            lines = [rest] if rest else []
        elif name is not None:
            lines.append(line.strip())

    flush()
    return results


def _parse_principal_member(rule_type: str, predicate_members: Dict[str, str]):
    matches = re.findall(
        r"forall\s+([A-Za-z0-9_']+)\s*:\s*([A-Za-z0-9_.']+)\s*,\s*([A-Za-z0-9_']+)\s",
        rule_type,
    )
    for _, member, predicate in reversed(matches):
        if predicate in predicate_members:
            return member
    return next(iter(predicate_members.values()), None)


def _predicate_application(text: str, predicates: Sequence[str]) -> Optional[str]:
    text = text.strip()
    for predicate in predicates:
        if re.match(rf"^{re.escape(predicate)}\s+\S", text):
            return text
    return None


def _collect_antecedent_ihs(
    text: str, predicates: Sequence[str], found: List[str]
) -> None:
    text = _strip_balanced_outer(text)
    text = _strip_forall(text)
    parts = _split_top_level(text, "->")
    if len(parts) > 1:
        for part in parts[:-1]:
            _collect_antecedent_ihs(part, predicates, found)
        return
    application = _predicate_application(text, predicates)
    if application is not None and application not in found:
        found.append(application)


def _parse_induction_rule(
    name: str, rule_type: str, *, source: Optional[str] = None
) -> Optional[InductionRule]:
    rule_type = " ".join(rule_type.split())
    if not rule_type.startswith("forall"):
        return None

    predicate_matches = list(_PREDICATE_RE.finditer(rule_type))
    if len(predicate_matches) == 0:
        return None

    predicates, predicate_members, members, sorts = [], {}, [], []
    for match in predicate_matches:
        predicate, member, sort = match.group(1), match.group(2), match.group(3)
        if predicate not in predicate_members:
            predicates.append(predicate)
            predicate_members[predicate] = member
        if member not in members:
            members.append(member)
        if sort not in sorts:
            sorts.append(sort)

    member = _parse_principal_member(rule_type, predicate_members)

    _, body = _split_top_level(rule_type, ",")[:2] if "," in rule_type else ("", rule_type)
    cases = _split_top_level(body, "->")
    constructor_cases = cases[:-1]
    ihs: List[str] = []
    for case in constructor_cases:
        case = _strip_balanced_outer(case)
        case = _strip_forall(case)
        for antecedent in _split_top_level(case, "->")[:-1]:
            _collect_antecedent_ihs(antecedent, predicates, ihs)

    return InductionRule(
        name,
        member=member,
        type=rule_type,
        sort=sorts[0] if sorts else None,
        sorts=sorts,
        members=members,
        predicates=predicates,
        predicate_members=predicate_members,
        induction_hypotheses=ihs,
        constructor_cases=constructor_cases,
        source=source,
    )


def parse_induction_rules(text: Optional[str]) -> InductionRuleSet:
    """Parse the output of a targeted ``Search`` query into rule records."""

    if text is None:
        return InductionRuleSet()
    rules = []
    for name, rule_type in _split_search_results(text):
        rule = _parse_induction_rule(name, rule_type, source="search")
        if rule is not None:
            rules.append(rule)
    return InductionRuleSet(rules)


def parse_induction_rule_check(
    name: str, text: Optional[str], *, error: bool = False
) -> InductionRule:
    """Build a rule record from a ``Check <name>.`` response."""

    if text is None or error:
        return InductionRule(
            name,
            status=RuleStatus.MISSING,
            error=text,
            source="check",
        )

    normalized = " ".join(text.split())
    short_name = name.split(".")[-1]
    prefix = normalized.find(":")
    if prefix == -1:
        rule_type = normalized
    else:
        head = normalized[:prefix].strip()
        if head == name or head == short_name or head.endswith(short_name):
            rule_type = normalized[prefix + 1 :].strip()
        else:
            rule_type = normalized

    if rule_type.startswith(name):
        rule_type = rule_type[len(name) :].lstrip(" :")
    elif rule_type.startswith(short_name):
        rule_type = rule_type[len(short_name) :].lstrip(" :")

    rule = _parse_induction_rule(name, rule_type, source="check")
    if rule is not None:
        return rule
    return InductionRule(
        name,
        type=rule_type,
        status=RuleStatus.AVAILABLE,
        source="check",
    )
