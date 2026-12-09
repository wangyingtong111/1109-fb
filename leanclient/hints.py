"""Bounded minimum-cardinality tactic hints.

The language server can propose a ``simp only`` hint, but a suggestion's
displayed length is not the same thing as the number of facts that are
actually needed.  This module treats the suggestion as a *candidate*, not as a
proof of minimality.  It enumerates allowed fact sets in a deterministic
cardinality-first order and asks a caller-supplied kernel oracle to certify
each candidate.

The caller owns the course policy: which declarations are visible, which
facts are excluded, and which dependencies a fact brings with it.  The search
itself only needs a bounded number of oracle calls, so a large pool of
interchangeable facts cannot turn into an unbounded proof-state experiment.

Typical use::

    outcome = bounded_minimal_search(
        ["measured", "List.nil_append", "List.length_append"],
        check=kernel_check,
        complete_candidate=["List.nil_append", "List.length_append"],
        excluded_facts=["forbidden_helper"],
        dependencies={"measured": ["forbidden_helper"]},
        budget=8,
    )

``outcome.status`` is one of ``"optimal"``, ``"candidate"``, ``"no_hint"`` or
``"budget_exhausted"``.  In particular, ``"no_hint"`` means the finite set of
legal candidates was exhausted, while ``"budget_exhausted"`` means the search
stopped before it could establish that answer.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Optional, Sequence


SIMP_ONLY_RE = re.compile(r"\b(?:simp(?:\s+only)?)\s*\[([^\]]*)\]", re.S)
_NAMESPACE_RE = re.compile(r"^\s*namespace\s+([^\s]+)\s*$")
_SECTION_RE = re.compile(
    r"^\s*(?:noncomputable\s+)?section(?:\s+([^\s]+))?\s*$"
)
_END_RE = re.compile(r"^\s*end(?:\s+([^\s]+))?\s*$")
_DECL_RE = re.compile(
    r"^\s*(?:@\[[^\]]*\]\s*)*"
    r"(?:(?:private|protected|noncomputable|partial|unsafe|scoped)\s+)*"
    r"(?:theorem|lemma|def|abbrev|axiom|instance|opaque)\s+"
    r"([^\s:({\[]+)"
)
_PROP_LIKE_RE = re.compile(
    r"(?:=|≠|↔|→|->|∧|∨|¬|∈|∉|≤|≥|⊆|⊂|<|>|∃|∀|\bProp\b|"
    r"\bTrue\b|\bFalse\b|\bIff\b|\bAnd\b|\bOr\b|\bNot\b)"
)


def normalize_fact(name: str) -> str:
    """Normalize presentation whitespace without changing a qualified name."""

    if name is None:
        return ""
    return str(name).strip().strip("`").strip()


def _fact_list(text: str) -> list[str]:
    """Split a ``simp`` fact list on top-level commas."""

    parts: list[str] = []
    depth = 0
    current: list[str] = []
    for char in text:
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        if char == "," and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    return parts


def parse_simp_facts(text: str) -> list[str]:
    """Return facts from the first ``simp``/``simp only`` suggestion.

    A suggestion may be a title, a diagnostic message, or the resolved
    ``newText`` of a code action.  Only the bracketed fact list is interpreted;
    surrounding tactic arguments and the ``[apply]`` tag are ignored.
    """

    match = SIMP_ONLY_RE.search(text or "")
    if not match:
        return []
    facts: list[str] = []
    for raw in _fact_list(match.group(1)):
        name = normalize_fact(raw)
        if name:
            facts.append(name)
    return facts


def render_simp_hint(facts: Sequence[str], tactic: str = "simp") -> str:
    """Render a deterministic ``simp only`` hint for ``facts``."""

    names = [normalize_fact(name) for name in facts]
    base = (tactic or "simp").strip()
    if base.endswith("?"):
        base = base[:-1].rstrip()
    if base.startswith("simp only"):
        base = "simp"
    if not base:
        base = "simp"
    return f"{base} only [{', '.join(names)}]"


@dataclass(frozen=True)
class _Declaration:
    name: str
    line: int


def _scan_source(source: str, target_line: int) -> tuple[list[str], list[_Declaration]]:
    """Return (current namespace components, declarations before target)."""

    scopes: list[tuple[str, Optional[str]]] = []
    declarations: list[_Declaration] = []

    for line_number, line in enumerate(source.splitlines()[:target_line]):
        stripped = line.strip()
        if not stripped or stripped.startswith("--"):
            continue

        match = _NAMESPACE_RE.match(line)
        if match:
            scopes.append(("namespace", match.group(1)))
            continue
        match = _SECTION_RE.match(line)
        if match:
            scopes.append(("section", match.group(1)))
            continue
        match = _END_RE.match(line)
        if match:
            closing = match.group(1)
            if closing:
                for index in range(len(scopes) - 1, -1, -1):
                    if scopes[index][1] == closing:
                        del scopes[index:]
                        break
            elif scopes:
                scopes.pop()
            continue

        match = _DECL_RE.match(line)
        if not match:
            continue
        name = normalize_fact(match.group(1))
        if not name or name == "example" or name.startswith("_example"):
            continue
        namespace = tuple(
            part
            for kind, value in scopes
            if kind == "namespace" and value
            for part in value.split(".")
        )
        declarations.append(
            _Declaration(
                ".".join((*namespace, name)) if namespace else name,
                line_number,
            )
        )

    current_namespace = [
        part
        for kind, value in scopes
        if kind == "namespace" and value
        for part in value.split(".")
    ]
    return current_namespace, declarations


def _namespace_parts(name: str | None) -> list[str]:
    return [part for part in (name or "").split(".") if part]


def extract_current_namespace(source: str, target_line: int) -> str | None:
    """Return the namespace path active at ``target_line``, if any."""

    namespace, _ = _scan_source(source, target_line)
    return ".".join(namespace) or None


def _namespace_visible(decl_namespace: str, current_namespace: str | None) -> bool:
    """Whether an enclosing namespace declaration is visible as a short name."""

    if current_namespace is None:
        return decl_namespace == ""
    decl = _namespace_parts(decl_namespace)
    current = _namespace_parts(current_namespace)
    return decl == current[: len(decl)]


def extract_local_declarations(source: str, target_line: int) -> list[str]:
    """Find declarations whose short name is visible at ``target_line``.

    Declarations from the target namespace and its enclosing namespaces are
    returned as fully-qualified names.  A sibling namespace using the same
    short theorem name is deliberately excluded, so the two ``same`` lemmas
    from two independent course sections cannot be confused.
    """

    namespace_components, declarations = _scan_source(source, target_line)
    current_namespace = ".".join(namespace_components) or None
    visible: list[str] = []
    for declaration in declarations:
        if "." in declaration.name:
            namespace, _ = declaration.name.rsplit(".", 1)
        else:
            namespace = ""
        if _namespace_visible(namespace, current_namespace):
            visible.append(declaration.name)
    return visible


def extract_local_declarations_with_lines(
    source: str, target_line: int
) -> list[tuple[str, int]]:
    """Like :func:`extract_local_declarations`, but also return source lines."""

    namespace_components, declarations = _scan_source(source, target_line)
    current_namespace = ".".join(namespace_components) or None
    visible: list[tuple[str, int]] = []
    for declaration in declarations:
        if "." in declaration.name:
            namespace, _ = declaration.name.rsplit(".", 1)
        else:
            namespace = ""
        if _namespace_visible(namespace, current_namespace):
            visible.append((declaration.name, declaration.line))
    return visible


def extract_goal_hypotheses(goal: str) -> list[str]:
    """Extract proposition-valued local hypothesis names from a printed goal.

    Lean's plain-goal output puts local assumptions above the ``⊢`` line.
    Names such as ``xs : List Nat`` are data variables, not simplification
    facts, and are therefore skipped.
    """

    names: list[str] = []
    for line in (goal or "").splitlines():
        if "⊢" in line:
            break
        match = re.match(r"^\s*(.*?)\s*:\s*(.*)$", line)
        if not match:
            continue
        lhs, type_text = match.group(1), match.group(2)
        if not _PROP_LIKE_RE.search(type_text):
            continue
        for token in lhs.split():
            cleaned = token.strip(",()[]")
            if cleaned and all(char.isalnum() or char in "_'." for char in cleaned):
                if cleaned not in names:
                    names.append(cleaned)
    return names


def _short_name(name: str) -> str:
    return _match_name(name).rsplit(".", 1)[-1]


def _namespace_of(name: str) -> str:
    normalized = _match_name(name)
    return normalized.rsplit(".", 1)[0] if "." in normalized else ""


def _match_name(name: str) -> str:
    """Return the declaration name used for policy matching.

    Presentation-only rewrite markers such as ``← foo`` do not change the
    declaration identity, but they must remain in the rendered hint.
    """

    normalized = normalize_fact(name)
    if normalized.startswith("←"):
        normalized = normalize_fact(normalized[1:])
    return normalized


def _same_declaration(
    left: str,
    right: str,
    *,
    namespace: str | None = None,
    local_facts: Sequence[str] = (),
) -> bool:
    """Compare names without letting a short alias cross a namespace boundary."""

    left = _match_name(left)
    right = _match_name(right)
    if not left or not right:
        return False
    if left == right:
        return True

    left_qualified = "." in left
    right_qualified = "." in right
    if left_qualified and right_qualified:
        return False
    if not left_qualified and not right_qualified:
        return False

    short = left if not left_qualified else right
    qualified = right if not left_qualified else left
    if short != _short_name(qualified):
        return False

    # A local hypothesis named ``same`` shadows a qualified declaration.  Do
    # not treat the hypothesis' short name as an alias for that declaration.
    if local_facts and not left_qualified:
        if any(_match_name(item) == left for item in local_facts):
            return False
    if local_facts and not right_qualified:
        if any(_match_name(item) == right for item in local_facts):
            return False

    if namespace is None:
        return True
    return _namespace_visible(_namespace_of(qualified), namespace)


def _find_dependency_key(
    name: str,
    dependencies: Mapping[str, Iterable[str]],
    *,
    namespace: str | None,
    local_facts: Sequence[str],
) -> Optional[Iterable[str]]:
    normalized = normalize_fact(name)
    exact = dependencies.get(normalized)
    if exact is not None:
        return exact
    for key in sorted(dependencies, key=lambda item: normalize_fact(item)):
        if _same_declaration(
            normalized, key, namespace=namespace, local_facts=local_facts
        ):
            return dependencies[key]
    return None


def dependency_closure(
    name: str,
    dependencies: Optional[Mapping[str, Iterable[str]]] = None,
    *,
    namespace: str | None = None,
    local_facts: Sequence[str] = (),
) -> set[str]:
    """Return the transitive dependency names of ``name``.

    Dependencies are supplied by the caller because they belong to the
    course's visibility policy, not to a suggestion's display length.
    """

    if not dependencies:
        return set()
    result: set[str] = set()
    pending = [normalize_fact(name)]
    while pending:
        current = pending.pop()
        direct = _find_dependency_key(
            current,
            dependencies,
            namespace=namespace,
            local_facts=local_facts,
        )
        for dependency in direct or ():
            dependency = normalize_fact(dependency)
            if not dependency or dependency in result:
                continue
            result.add(dependency)
            pending.append(dependency)
    return result


def fact_is_allowed(
    name: str,
    *,
    allowed_facts: Optional[Sequence[str]] = None,
    excluded_facts: Sequence[str] = (),
    dependencies: Optional[Mapping[str, Iterable[str]]] = None,
    namespace: str | None = None,
    local_facts: Sequence[str] = (),
    local_facts_always_allowed: bool = False,
) -> bool:
    """Apply the local whitelist and the forbidden transitive closure."""

    normalized = normalize_fact(name)
    if not normalized:
        return False

    is_local = any(
        _same_declaration(
            normalized, local, namespace=namespace, local_facts=local_facts
        )
        for local in (local_facts or ())
    )

    if any(
        _same_declaration(
            normalized, excluded, namespace=namespace, local_facts=local_facts
        )
        for excluded in (excluded_facts or ())
    ):
        return False

    closure = dependency_closure(
        normalized, dependencies, namespace=namespace, local_facts=local_facts
    )
    if any(
        _same_declaration(
            dependency, excluded, namespace=namespace, local_facts=local_facts
        )
        for dependency in closure
        for excluded in (excluded_facts or ())
    ):
        return False

    if allowed_facts is not None and not (
        is_local and local_facts_always_allowed
    ):
        if not any(
            _same_declaration(
                normalized, allowed, namespace=namespace, local_facts=local_facts
            )
            for allowed in allowed_facts
        ):
            return False
    return True


@dataclass(frozen=True, init=False)
class HintOptions:
    """Policy and budget for a minimum-hint search.

    The constructor also accepts the compatibility aliases ``budget``,
    ``max_checks``, ``max_queries``, ``forbidden_facts`` and
    ``auxiliary_facts``.
    """

    allowed_facts: Optional[tuple[str, ...]]
    excluded_facts: tuple[str, ...]
    local_facts: tuple[str, ...]
    dependencies: Optional[Mapping[str, Iterable[str]]]
    max_kernel_requests: int
    include_local_context: bool
    tactic: str
    timeout: float
    namespace: Optional[str]
    local_facts_always_allowed: bool
    include_empty: bool

    def __init__(
        self,
        allowed_facts: Sequence[str] | None = None,
        excluded_facts: Sequence[str] = (),
        local_facts: Sequence[str] = (),
        dependencies: Mapping[str, Iterable[str]] | None = None,
        max_kernel_requests: int | None = None,
        include_local_context: bool = True,
        tactic: str = "simp",
        timeout: float | None = None,
        namespace: str | None = None,
        local_facts_always_allowed: bool = False,
        include_empty: bool = False,
        *,
        forbidden_facts: Sequence[str] | None = None,
        budget: int | None = None,
        max_checks: int | None = None,
        max_queries: int | None = None,
        max_requests: int | None = None,
        query_budget: int | None = None,
        auxiliary_facts: Sequence[str] | None = None,
        hint_tactic: str | None = None,
        hint_timeout: float | None = None,
        **compat: Any,
    ) -> None:
        if compat:
            unknown = ", ".join(sorted(compat))
            raise TypeError(f"unknown HintOptions argument(s): {unknown}")

        combined_excluded = list(excluded_facts or ())
        combined_excluded.extend(forbidden_facts or ())
        request_budget = next(
            (
                value
                for value in (
                    max_kernel_requests,
                    budget,
                    max_checks,
                    max_queries,
                    max_requests,
                    query_budget,
                )
                if value is not None
            ),
            32,
        )
        if request_budget < 0:
            raise ValueError("max_kernel_requests must be non-negative")

        if allowed_facts is not None:
            allowed: Optional[tuple[str, ...]] = tuple(
                normalize_fact(item) for item in allowed_facts if normalize_fact(item)
            )
        else:
            allowed = None

        object.__setattr__(self, "allowed_facts", allowed)
        object.__setattr__(
            self,
            "excluded_facts",
            tuple(
                normalize_fact(item)
                for item in combined_excluded
                if normalize_fact(item)
            ),
        )
        object.__setattr__(
            self,
            "local_facts",
            tuple(
                normalize_fact(item)
                for item in (*(local_facts or ()), *(auxiliary_facts or ()))
                if normalize_fact(item)
            ),
        )
        object.__setattr__(self, "dependencies", dependencies)
        object.__setattr__(self, "max_kernel_requests", request_budget)
        object.__setattr__(self, "include_local_context", include_local_context)
        object.__setattr__(self, "tactic", hint_tactic or tactic)
        object.__setattr__(
            self,
            "timeout",
            float(
                hint_timeout
                if hint_timeout is not None
                else (timeout if timeout is not None else 30.0)
            ),
        )
        object.__setattr__(self, "namespace", namespace)
        object.__setattr__(
            self, "local_facts_always_allowed", local_facts_always_allowed
        )
        object.__setattr__(self, "include_empty", include_empty)

    @property
    def budget(self) -> int:
        return self.max_kernel_requests

    @property
    def max_checks(self) -> int:
        return self.max_kernel_requests

    @property
    def max_queries(self) -> int:
        return self.max_kernel_requests

    @property
    def max_requests(self) -> int:
        return self.max_kernel_requests

    @property
    def forbidden_facts(self) -> tuple[str, ...]:
        return self.excluded_facts

    @property
    def auxiliary_facts(self) -> tuple[str, ...]:
        return self.local_facts


@dataclass
class HintCheck:
    """Result of one kernel check."""

    facts: list[str]
    closed: bool
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "facts": list(self.facts),
            "closed": self.closed,
            "errors": list(self.errors),
        }


@dataclass
class SearchOutcome:
    """Structured result of :func:`bounded_minimal_search`."""

    status: str
    facts: Optional[list[str]]
    closed: bool
    optimal: Optional[bool]
    kernel_requests: int
    budget: int
    exhausted: bool
    attempts: list[HintCheck]
    reason: str
    verified: bool = False

    @property
    def fact_count(self) -> int:
        return len(self.facts) if self.facts is not None else 0

    @property
    def used_facts(self) -> list[str]:
        return list(self.facts or ())

    @property
    def facts_used(self) -> list[str]:
        return self.used_facts

    @property
    def used_count(self) -> int:
        return self.fact_count

    @property
    def auxiliary_facts(self) -> list[str]:
        return self.used_facts

    @property
    def auxiliary_fact_count(self) -> int:
        return self.fact_count

    @property
    def allowed_fact_count(self) -> int:
        return self.fact_count

    @property
    def is_optimal(self) -> bool:
        return self.optimal is True

    @property
    def minimal(self) -> bool:
        return self.is_optimal

    @property
    def proven_minimal(self) -> bool:
        return self.is_optimal

    @property
    def optimality_known(self) -> bool:
        return self.optimal is not None

    @property
    def is_closed(self) -> bool:
        return self.closed

    @property
    def has_hint(self) -> bool:
        return self.facts is not None and self.closed

    @property
    def optimality(self) -> str:
        if self.optimal is True:
            return "minimal"
        if self.optimal is None:
            return "unknown"
        return "none"

    @property
    def budget_exhausted(self) -> bool:
        return self.status == "budget_exhausted" or (
            self.status == "candidate" and self.optimal is None
        )

    @property
    def no_hint(self) -> bool:
        return self.status == "no_hint"

    @property
    def candidate(self) -> bool:
        return self.status == "candidate"

    @property
    def is_candidate(self) -> bool:
        return self.candidate

    @property
    def remaining_budget(self) -> int:
        return max(0, self.budget - self.kernel_requests)

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "facts": list(self.facts) if self.facts is not None else None,
            "fact_count": self.fact_count,
            "closed": self.closed,
            "optimal": self.optimal,
            "optimality": self.optimality,
            "verified": self.verified,
            "kernel_requests": self.kernel_requests,
            "budget": self.budget,
            "remaining_budget": self.remaining_budget,
            "exhausted": self.exhausted,
            "budget_exhausted": self.budget_exhausted,
            "no_hint": self.no_hint,
            "candidate": self.candidate,
            "attempts": [
                {
                    "facts": attempt.facts,
                    "closed": attempt.closed,
                    "errors": attempt.errors,
                }
                for attempt in self.attempts
            ],
            "reason": self.reason,
        }


def _normalize_candidate(
    names: Iterable[str],
) -> list[str]:
    return sorted({normalize_fact(name) for name in names if normalize_fact(name)})


def bounded_minimal_search(
    universe: Iterable[str],
    *,
    check: Callable[[list[str]], HintCheck],
    budget: int = 32,
    max_kernel_requests: int | None = None,
    max_checks: int | None = None,
    max_requests: int | None = None,
    max_queries: int | None = None,
    query_budget: int | None = None,
    kernel_budget: int | None = None,
    complete_candidate: Optional[Sequence[str]] = None,
    dependencies: Optional[Mapping[str, Iterable[str]]] = None,
    excluded_facts: Sequence[str] = (),
    allowed_facts: Optional[Sequence[str]] = None,
    namespace: str | None = None,
    local_facts: Sequence[str] = (),
    local_facts_always_allowed: bool = False,
    include_empty: bool = False,
) -> SearchOutcome:
    """Find the first closing subset while never exceeding ``budget`` checks.

    The search visits fact sets by increasing cardinality and deterministic
    name order.  A complete suggestion is certified first.  A candidate is
    reported as optimal only after every strictly smaller legal set has been
    checked and rejected, or when cardinality one is already the smallest
    non-empty set.

    ``budget`` counts actual calls to ``check``.  It is not an estimate based
    on the length of a rendered hint.  The search never stages proof state for
    a candidate that it is not allowed to check.
    """

    resolved_budget = next(
        (
            value
            for value in (
                max_kernel_requests,
                max_checks,
                max_requests,
                max_queries,
                query_budget,
                kernel_budget,
                budget,
            )
            if value is not None
        ),
        32,
    )
    if resolved_budget < 0:
        raise ValueError("budget must be non-negative")
    budget = resolved_budget

    normalized_allowed = (
        tuple(normalize_fact(item) for item in allowed_facts)
        if allowed_facts is not None
        else None
    )
    normalized_excluded = tuple(
        normalize_fact(item) for item in (excluded_facts or ()) if normalize_fact(item)
    )
    normalized_local = tuple(
        normalize_fact(item) for item in (local_facts or ()) if normalize_fact(item)
    )

    legal = [
        name
        for name in _normalize_candidate(universe)
        if fact_is_allowed(
            name,
            allowed_facts=normalized_allowed,
            excluded_facts=normalized_excluded,
            dependencies=dependencies,
            namespace=namespace,
            local_facts=normalized_local,
            local_facts_always_allowed=local_facts_always_allowed,
        )
    ]
    legal = sorted(legal)

    attempts: list[HintCheck] = []
    seen: set[tuple[str, ...]] = set()

    def run(candidate: Sequence[str]) -> bool:
        if len(attempts) >= budget:
            return False
        key = tuple(candidate)
        if key in seen:
            return False
        seen.add(key)
        result = check(list(candidate))
        if not isinstance(result, HintCheck):
            result = HintCheck(
                facts=list(candidate),
                closed=bool(result),
                errors=[] if result else ["kernel rejected the candidate"],
            )
        attempts.append(result)
        return bool(result.closed)

    best: Optional[list[str]] = None
    best_is_verified = False
    candidate: Optional[list[str]] = None

    if complete_candidate is not None:
        candidate = _normalize_candidate(complete_candidate)
        if candidate and all(
            fact_is_allowed(
                name,
                allowed_facts=normalized_allowed,
                excluded_facts=normalized_excluded,
                dependencies=dependencies,
                namespace=namespace,
                local_facts=normalized_local,
                local_facts_always_allowed=local_facts_always_allowed,
            )
            for name in candidate
        ):
            if budget == 0:
                return SearchOutcome(
                    status="candidate",
                    facts=candidate,
                    closed=True,
                    optimal=None,
                    kernel_requests=0,
                    budget=budget,
                    exhausted=True,
                    attempts=attempts,
                    reason=(
                        "a complete candidate is available, but the kernel "
                        "budget was zero, so its minimality could not be checked"
                    ),
                    verified=False,
                )
            if run(candidate):
                best = candidate
                best_is_verified = True
            else:
                # The suggested text was only a candidate.  If the kernel
                # rejects it, it must not survive as a fallback.
                candidate = None

    lower = 0 if include_empty else 1
    if best is not None and len(best) == lower:
        return SearchOutcome(
            status="optimal",
            facts=best,
            closed=True,
            optimal=True,
            kernel_requests=len(attempts),
            budget=budget,
            exhausted=False,
            attempts=attempts,
            reason="the certified candidate already has the minimum cardinality",
            verified=True,
        )

    upper = len(best) if best is not None else (len(legal) + 1)
    for size in range(lower, upper):
        for combination in itertools.combinations(legal, size):
            key = tuple(combination)
            if key in seen:
                continue
            if len(attempts) >= budget:
                if best is not None:
                    return SearchOutcome(
                        status="candidate",
                        facts=best,
                        closed=True,
                        optimal=None,
                        kernel_requests=len(attempts),
                        budget=budget,
                        exhausted=True,
                        attempts=attempts,
                        reason=(
                            "kernel budget ended before all smaller fact sets "
                            "were checked"
                        ),
                        verified=best_is_verified,
                    )
                if candidate is not None:
                    return SearchOutcome(
                        status="candidate",
                        facts=candidate,
                        closed=True,
                        optimal=None,
                        kernel_requests=len(attempts),
                        budget=budget,
                        exhausted=True,
                        attempts=attempts,
                        reason=(
                            "kernel budget ended while the complete candidate "
                            "was being reduced"
                        ),
                        verified=False,
                    )
                return SearchOutcome(
                    status="budget_exhausted",
                    facts=None,
                    closed=False,
                    optimal=None,
                    kernel_requests=len(attempts),
                    budget=budget,
                    exhausted=True,
                    attempts=attempts,
                    reason="kernel budget ended before a closing hint was found",
                )
            if run(combination):
                return SearchOutcome(
                    status="optimal",
                    facts=list(combination),
                    closed=True,
                    optimal=True,
                    kernel_requests=len(attempts),
                    budget=budget,
                    exhausted=False,
                    attempts=attempts,
                    reason=(
                        "all smaller fact sets were rejected and this set "
                        "closes the goal"
                    ),
                    verified=True,
                )

    if best is not None:
        return SearchOutcome(
            status="optimal",
            facts=best,
            closed=True,
            optimal=True,
            kernel_requests=len(attempts),
            budget=budget,
            exhausted=False,
            attempts=attempts,
            reason=(
                "all smaller fact sets were rejected and the certified "
                "candidate closes the goal"
            ),
            verified=best_is_verified,
        )
    return SearchOutcome(
        status="no_hint",
        facts=None,
        closed=False,
        optimal=False,
        kernel_requests=len(attempts),
        budget=budget,
        exhausted=False,
        attempts=attempts,
        reason="every allowed fact set was rejected by the kernel",
    )


_RESULT_KEYS = {
    "status",
    "hint",
    "text",
    "facts",
    "facts_used",
    "used_facts",
    "fact_names",
    "auxiliary_facts",
    "used_auxiliary_facts",
    "fact_count",
    "used_count",
    "num_facts",
    "used_fact_count",
    "allowed_fact_count",
    "auxiliary_fact_count",
    "used_auxiliary_fact_count",
    "optimal",
    "is_optimal",
    "minimal",
    "proven_minimal",
    "optimality",
    "optimality_known",
    "closed",
    "is_closed",
    "has_hint",
    "complete",
    "verified",
    "kernel_verified",
    "kernel_requests",
    "kernel_checks",
    "num_kernel_requests",
    "budget",
    "remaining_budget",
    "budget_remaining",
    "exhausted",
    "budget_exhausted",
    "no_hint",
    "candidate",
    "is_candidate",
    "attempts",
    "reason",
    "excluded_facts",
    "allowed_facts",
    "local_facts",
    "action",
    "code_action",
    "actions",
}


_MISSING = object()


class HintResult(list):
    """A list of code actions with structured minimum-hint metadata.

    It intentionally remains list-like so existing callers can still index
    the original actions.  String keys and attributes expose the hint
    contract, for example ``result["fact_count"]`` or ``result.fact_count``.
    """

    def __init__(
        self,
        actions: Sequence[dict],
        *,
        status: str,
        hint: Optional[str],
        facts: Sequence[str],
        optimal: Optional[bool],
        kernel_requests: int,
        budget: int,
        exhausted: bool,
        attempts: Sequence[HintCheck],
        reason: str,
        excluded_facts: Sequence[str] = (),
        action: Optional[dict] | object = _MISSING,
        allowed_facts: Sequence[str] | None = None,
        local_facts: Sequence[str] = (),
        verified: bool = True,
    ):
        action_list = list(actions or ())
        super().__init__(action_list)
        self.status = status
        self.hint = hint
        self.facts = list(facts or ())
        self.optimal = optimal
        self.kernel_requests = kernel_requests
        self.budget = budget
        self.exhausted = exhausted
        self.attempts = list(attempts or ())
        self.reason = reason
        self.excluded_facts = list(excluded_facts or ())
        self.allowed_facts = (
            None if allowed_facts is None else list(allowed_facts)
        )
        self.local_facts = list(local_facts or ())
        self.action = (
            action
            if action is not _MISSING
            else (
                action_list[0]
                if action_list and status in ("optimal", "candidate")
                else None
            )
        )
        self.verified = verified

    @property
    def fact_count(self) -> int:
        return len(self.facts)

    @property
    def used_fact_count(self) -> int:
        return self.fact_count

    @property
    def used_facts(self) -> list[str]:
        return list(self.facts)

    @property
    def facts_used(self) -> list[str]:
        return list(self.facts)

    @property
    def used_count(self) -> int:
        return self.fact_count

    @property
    def fact_names(self) -> list[str]:
        return list(self.facts)

    @property
    def auxiliary_facts(self) -> list[str]:
        return list(self.facts)

    @property
    def used_auxiliary_facts(self) -> list[str]:
        return list(self.facts)

    @property
    def num_facts(self) -> int:
        return self.fact_count

    @property
    def allowed_fact_count(self) -> int:
        return self.fact_count

    @property
    def auxiliary_fact_count(self) -> int:
        return self.fact_count

    @property
    def used_auxiliary_fact_count(self) -> int:
        return self.fact_count

    @property
    def kernel_checks(self) -> int:
        return self.kernel_requests

    @property
    def num_kernel_requests(self) -> int:
        return self.kernel_requests

    @property
    def remaining_budget(self) -> int:
        return max(0, self.budget - self.kernel_requests)

    @property
    def budget_remaining(self) -> int:
        return self.remaining_budget

    @property
    def closed(self) -> bool:
        return self.hint is not None and self.status in ("optimal", "candidate")

    @property
    def is_closed(self) -> bool:
        return self.closed

    @property
    def has_hint(self) -> bool:
        return self.hint is not None

    @property
    def complete(self) -> bool:
        return self.closed

    @property
    def kernel_verified(self) -> bool:
        return self.verified

    @property
    def budget_exhausted(self) -> bool:
        return self.status == "budget_exhausted" or (
            self.status == "candidate" and self.optimal is None
        )

    @property
    def no_hint(self) -> bool:
        return self.status == "no_hint"

    @property
    def candidate(self) -> bool:
        return self.status == "candidate"

    @property
    def is_candidate(self) -> bool:
        return self.candidate

    @property
    def is_optimal(self) -> bool:
        return self.optimal is True

    @property
    def minimal(self) -> bool:
        return self.optimal is True

    @property
    def proven_minimal(self) -> bool:
        return self.optimal is True

    @property
    def optimality_known(self) -> bool:
        return self.optimal is not None

    @property
    def optimality(self) -> str:
        if self.optimal is True:
            return "minimal"
        if self.optimal is None:
            return "unknown"
        return "none"

    @property
    def text(self) -> Optional[str]:
        return self.hint

    def __getitem__(self, key):
        if isinstance(key, str):
            if key not in _RESULT_KEYS:
                raise KeyError(key)
            if key == "attempts":
                return [
                    {
                        "facts": attempt.facts,
                        "closed": attempt.closed,
                        "errors": attempt.errors,
                    }
                    for attempt in self.attempts
                ]
            if key in ("action", "code_action"):
                return self.action
            if key == "actions":
                return list(self)
            if not hasattr(self, key):
                raise KeyError(key)
            return getattr(self, key)
        return super().__getitem__(key)

    def get(self, key: str, default=None):
        try:
            return self[key]
        except KeyError:
            return default

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "hint": self.hint,
            "facts": list(self.facts),
            "facts_used": self.facts_used,
            "auxiliary_facts": self.auxiliary_facts,
            "fact_count": self.fact_count,
            "used_fact_count": self.used_fact_count,
            "allowed_fact_count": self.allowed_fact_count,
            "auxiliary_fact_count": self.auxiliary_fact_count,
            "optimal": self.optimal,
            "minimal": self.minimal,
            "proven_minimal": self.proven_minimal,
            "optimality": self.optimality,
            "optimality_known": self.optimality_known,
            "closed": self.closed,
            "is_closed": self.is_closed,
            "has_hint": self.has_hint,
            "complete": self.complete,
            "verified": self.verified,
            "kernel_requests": self.kernel_requests,
            "budget": self.budget,
            "remaining_budget": self.remaining_budget,
            "exhausted": self.exhausted,
            "budget_exhausted": self.budget_exhausted,
            "no_hint": self.no_hint,
            "candidate": self.candidate,
            "is_candidate": self.is_candidate,
            "attempts": self["attempts"],
            "reason": self.reason,
            "excluded_facts": list(self.excluded_facts),
            "allowed_facts": self.allowed_facts,
            "local_facts": list(self.local_facts),
            "action": self.action,
        }


class HintSearch:
    """Small state-free wrapper around :func:`bounded_minimal_search`."""

    def __init__(
        self,
        check: Callable[[list[str]], HintCheck] | None = None,
        **defaults: Any,
    ):
        self.check = check
        self.defaults = dict(defaults)

    def run(
        self,
        universe: Iterable[str],
        *,
        check: Callable[[list[str]], HintCheck] | None = None,
        **options: Any,
    ) -> SearchOutcome:
        oracle = check or self.check
        if oracle is None:
            raise TypeError("HintSearch.run requires a check= callable")
        merged = {**self.defaults, **options}
        return bounded_minimal_search(universe, check=oracle, **merged)

    find = run
    search = run
    solve = run


# Compatibility spellings used by different callers.
MinimalHintResult = HintResult
HintSearchOutcome = SearchOutcome
search_minimal_hint = bounded_minimal_search
find_minimal_facts = bounded_minimal_search
find_min_hint = bounded_minimal_search
minimum_hint = bounded_minimal_search
minimal_hint = bounded_minimal_search
find_hint = bounded_minimal_search


__all__ = [
    "SIMP_ONLY_RE",
    "HintCheck",
    "HintOptions",
    "HintResult",
    "HintSearch",
    "HintSearchOutcome",
    "MinimalHintResult",
    "SearchOutcome",
    "bounded_minimal_search",
    "dependency_closure",
    "extract_current_namespace",
    "extract_goal_hypotheses",
    "extract_local_declarations",
    "extract_local_declarations_with_lines",
    "fact_is_allowed",
    "find_minimal_facts",
    "find_min_hint",
    "find_hint",
    "minimum_hint",
    "minimal_hint",
    "normalize_fact",
    "parse_simp_facts",
    "render_simp_hint",
    "search_minimal_hint",
]
