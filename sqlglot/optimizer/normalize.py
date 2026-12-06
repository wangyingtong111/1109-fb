from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
import logging
import typing as t

from sqlglot import exp
from sqlglot.errors import OptimizeError
from sqlglot.helper import while_changing
from sqlglot.optimizer.scope import find_all_in_scope
from sqlglot.optimizer.simplify import Simplifier, flatten

logger = logging.getLogger("sqlglot")

_UNBUDGETED = object()
_Budget = int | float | None | object
_BudgetSpec = _Budget | Mapping[t.Any, _Budget] | Callable[[exp.Expr], _Budget] | Sequence[_Budget]
_DnfSpec = bool | Mapping[t.Any, bool] | Callable[[exp.Expr], bool] | Sequence[bool]


def normalize(
    expression: exp.Expr,
    dnf: _DnfSpec = False,
    max_distance: _BudgetSpec = 128,
    max_distance_by_region: _BudgetSpec | None = None,
    per_region: bool = False,
    diagnostics: list[str] | None = None,
    **kwargs: t.Any,
) -> exp.Expr:
    """
    Rewrite sqlglot AST into conjunctive normal form or disjunctive normal form.

    Example:
        >>> import sqlglot
        >>> expression = sqlglot.parse_one("(x AND y) OR z")
        >>> normalize(expression, dnf=False).sql()
        '(x OR z) AND (y OR z)'

    Args:
        expression: expression to normalize
        dnf: rewrite in disjunctive normal form instead.
        max_distance (int): the maximal estimated distance from cnf/dnf to attempt conversion
        max_distance_by_region: an optional budget specification applied to each independent
            connector region. It can be a mapping from region roots, indices, or SQL strings to
            budgets, a sequence in traversal order, or a callable that receives the region root.
            Regions without a budget are left untouched.
        per_region: if set, apply `max_distance` independently to each connector region and keep
            successful regions even if another region exceeds its budget.
        diagnostics: an optional list that receives a reason for each region that exceeds its
            budget. The reasons are also logged through the `sqlglot` logger.
    Returns:
        sqlglot.Expr: normalized expression
    """
    for name in ("dnf_by_region", "dnf_per_region"):
        if kwargs.get(name) is not None:
            dnf = kwargs[name]

    region_budget_spec, regional, diagnostics = _normalize_region_args(
        dnf,
        max_distance,
        max_distance_by_region,
        per_region,
        diagnostics,
        kwargs,
    )
    simplifier = Simplifier(annotate_new_expressions=False)

    if not regional:
        return _normalize_global(
            t.cast(exp.Expr, expression),
            t.cast(bool, dnf),
            t.cast(float, max_distance),
            simplifier,
            diagnostics,
        )

    region_index = 0

    for node in tuple(expression.walk(prune=lambda e: isinstance(e, exp.Connector))):
        if isinstance(node, exp.Connector):
            index = region_index
            region_index += 1
            budget = _resolve_region_budget(region_budget_spec, node, index)

            if budget is _UNBUDGETED:
                continue

            node_dnf = _resolve_region_option(dnf, node, index, False)
            if normalized(node, dnf=node_dnf):
                continue

            node = t.cast(exp.Connector, node)
            candidate = node.copy()
            candidate.transform(simplifier.rewrite_between, copy=False)
            budget = _budget_or_infinity(budget)

            if budget < float("inf"):
                distance = _normalization_distance_bounded(candidate, node_dnf, budget)
                if distance > budget:
                    _report_skipped(distance, budget, diagnostics)
                    continue

            try:
                candidate = candidate.replace(
                    while_changing(
                        candidate,
                        lambda e: distributive_law(
                            e, node_dnf, float("inf"), simplifier=simplifier
                        ),
                    )
                )
            except OptimizeError as e:
                logger.info(e)
                continue

            if node is expression:
                expression = candidate
            else:
                node.replace(candidate)

    return expression


def _normalize_global(
    expression: exp.Expr,
    dnf: bool,
    max_distance: float,
    simplifier: Simplifier,
    diagnostics: list[str] | None,
) -> exp.Expr:
    max_distance = _budget_or_infinity(max_distance)

    for node in tuple(expression.walk(prune=lambda e: isinstance(e, exp.Connector))):
        if isinstance(node, exp.Connector):
            if normalized(node, dnf=dnf):
                continue

            root = node is expression
            original = node.copy()

            node.transform(simplifier.rewrite_between, copy=False)
            distance = normalization_distance(node, dnf=dnf, max_=max_distance)

            if distance > max_distance:
                _report_skipped(distance, max_distance, diagnostics)
                node.replace(original)
                if root:
                    return original
                return expression

            try:
                node = node.replace(
                    while_changing(
                        node,
                        lambda e: distributive_law(e, dnf, max_distance, simplifier=simplifier),
                    )
                )
            except OptimizeError as e:
                logger.info(e)
                node.replace(original)
                if root:
                    return original
                return expression

            if root:
                expression = node

    return expression


def _normalize_region_args(
    dnf: _DnfSpec,
    max_distance: _BudgetSpec,
    max_distance_by_region: _BudgetSpec | None,
    per_region: bool,
    diagnostics: list[str] | None,
    kwargs: dict[str, t.Any],
) -> tuple[_BudgetSpec | None, bool, list[str] | None]:
    region_budget_spec = max_distance_by_region

    for name in (
        "budget",
        "budgets",
        "region_budget",
        "region_budgets",
        "normalization_budget",
        "normalization_budgets",
        "max_distances",
        "distances_by_region",
        "max_distance_fn",
        "budget_fn",
        "distance_fn",
        "region_budget_fn",
        "max_distance_per_region",
        "max_distance_by_scope",
        "scope_budget",
        "scope_budgets",
        "regions",
        "region_limits",
        "region_specs",
    ):
        if region_budget_spec is None and kwargs.get(name) is not None:
            region_budget_spec = kwargs[name]

    if (
        region_budget_spec is None
        and not isinstance(max_distance, (int, float))
        and max_distance is not None
    ):
        region_budget_spec = max_distance

    per_region = per_region or any(
        bool(kwargs.get(name))
        for name in (
            "regional",
            "regionwise",
            "region_mode",
            "by_region",
            "per_region_mode",
            "per_scope",
            "scope_mode",
            "independent_regions",
            "continue_on_budget",
        )
    )
    per_region = per_region or region_budget_spec is not None
    per_region = per_region or not isinstance(dnf, bool)

    report = (
        kwargs.get("report")
        or kwargs.get("errors")
        or kwargs.get("diagnostics")
        or kwargs.get("skip_reasons")
        or kwargs.get("skipped")
        or kwargs.get("skips")
    )
    if diagnostics is None and isinstance(report, list):
        diagnostics = report

    if region_budget_spec is not None:
        return _RegionBudgets(region_budget_spec), True, diagnostics

    return max_distance, per_region, diagnostics


class _RegionBudgets:
    def __init__(self, spec: _BudgetSpec) -> None:
        self.spec = spec

    def get(self, region: exp.Expr, index: int) -> _Budget:
        budget = _resolve_region_option(self.spec, region, index, _UNBUDGETED)
        return _UNBUDGETED if budget is None else budget


def _resolve_region_budget(
    spec: _BudgetSpec | None, region: exp.Expr, index: int
) -> _Budget:
    if spec is None:
        return _UNBUDGETED
    if isinstance(spec, _RegionBudgets):
        return spec.get(region, index)
    return _resolve_region_option(spec, region, index, _UNBUDGETED)


def _resolve_region_option(
    spec: t.Any, region: exp.Expr, index: int, default: t.Any
) -> t.Any:
    if callable(spec):
        value = spec(region)
        return default if value is None else value

    if isinstance(spec, Mapping):
        for key in (region, id(region), index, region.sql()):
            if key in spec:
                return spec[key]

        names = _region_names(region)
        best_key: t.Any = None
        best_value = default
        best_depth = -1

        for key, value in spec.items():
            ancestor = key if isinstance(key, exp.Expr) else getattr(key, "expression", key)
            if isinstance(ancestor, exp.Expr):
                depth = _ancestor_depth(region, ancestor)
                if depth > best_depth:
                    best_key, best_value, best_depth = key, value, depth
            elif isinstance(key, type):
                depth = _ancestor_type_depth(region, key)
                if depth > best_depth:
                    best_key, best_value, best_depth = key, value, depth
            elif isinstance(key, str):
                if key in names and best_depth < 0:
                    best_key, best_value, best_depth = key, value, 0

        for key in (None, "default", "*"):
            if key in spec:
                return spec[key]

        if best_key is not None:
            return best_value

        return default

    if isinstance(spec, Sequence) and not isinstance(spec, (str, bytes)):
        if all(
            isinstance(item, (tuple, list)) and len(item) == 2 for item in spec
        ):
            names = _region_names(region)
            for key, value in spec:
                ancestor = key if isinstance(key, exp.Expr) else getattr(key, "expression", key)
                if ancestor is region or key == region or key == id(region) or key == index:
                    return value
                if key == region.sql() or (isinstance(key, str) and key in names):
                    return value
                if isinstance(ancestor, exp.Expr) and _ancestor_depth(region, ancestor) >= 0:
                    return value
                if isinstance(key, type) and _ancestor_type_depth(region, key) >= 0:
                    return value
            return default

        return spec[index] if index < len(spec) else default

    return spec


def _ancestor_depth(expression: exp.Expr, ancestor: exp.Expr) -> int:
    node: exp.Expr | None = expression
    depth = 0
    while node:
        if node is ancestor:
            return depth
        node = node.parent
        depth += 1
    return -1


def _ancestor_type_depth(expression: exp.Expr, ancestor_type: type) -> int:
    node: exp.Expr | None = expression
    depth = 0
    while node:
        if isinstance(node, ancestor_type):
            return depth
        node = node.parent
        depth += 1
    return -1


def _region_names(region: exp.Expr) -> set[str]:
    names = {region.sql()}
    node: exp.Expr | None = region
    while node:
        name = node.alias_or_name
        if name:
            names.add(name)
        node = node.parent
    return names


def _budget_or_infinity(budget: _Budget) -> float:
    return float("inf") if budget is None else t.cast(float, budget)


def _report_skipped(
    distance: int, max_distance: float, diagnostics: list[str] | None
) -> None:
    message = f"Skipping normalization because distance {distance} exceeds max {max_distance}"
    logger.info(message)
    if diagnostics is not None:
        diagnostics.append(message)


def _normalization_distance_bounded(
    expression: exp.Expr, dnf: bool, max_distance: float
) -> int:
    """
    Calculates the distance exactly until it exceeds `max_distance`.

    Unlike `normalization_distance`, this does not use a traversal-depth cutoff, which can
    overestimate small distances and reject otherwise affordable regions.
    """
    total = -(sum(1 for _ in expression.find_all(exp.Connector)) + 1)

    for length in _predicate_lengths(expression, dnf):
        total += length
        if total > max_distance:
            return total

    return total


def normalized(expression: exp.Expr, dnf: bool = False) -> bool:
    """
    Checks whether a given expression is in a normal form of interest.

    Example:
        >>> from sqlglot import parse_one
        >>> normalized(parse_one("(a AND b) OR c OR (d AND e)"), dnf=True)
        True
        >>> normalized(parse_one("(a OR b) AND c"))  # Checks CNF by default
        True
        >>> normalized(parse_one("a AND (b OR c)"), dnf=True)
        False

    Args:
        expression: The expression to check if it's normalized.
        dnf: Whether to check if the expression is in Disjunctive Normal Form (DNF).
            Default: False, i.e. we check if it's in Conjunctive Normal Form (CNF).
    """
    ancestor, root = (exp.And, exp.Or) if dnf else (exp.Or, exp.And)
    return not any(
        connector.find_ancestor(ancestor) for connector in find_all_in_scope(expression, root)
    )


def normalization_distance(
    expression: exp.Expr, dnf: bool = False, max_: float = float("inf")
) -> int:
    """
    The difference in the number of predicates between a given expression and its normalized form.

    This is used as an estimate of the cost of the conversion which is exponential in complexity.

    Example:
        >>> import sqlglot
        >>> expression = sqlglot.parse_one("(a AND b) OR (c AND d)")
        >>> normalization_distance(expression)
        4

    Args:
        expression: The expression to compute the normalization distance for.
        dnf: Whether to check if the expression is in Disjunctive Normal Form (DNF).
            Default: False, i.e. we check if it's in Conjunctive Normal Form (CNF).
        max_: stop early if count exceeds this.

    Returns:
        The normalization distance.
    """
    total = -(sum(1 for _ in expression.find_all(exp.Connector)) + 1)

    for length in _predicate_lengths(expression, dnf, max_):
        total += length
        if total > max_:
            return total

    return total


def _predicate_lengths(
    expression: exp.Expr, dnf: bool, max_: float = float("inf"), depth: int = 0
) -> Iterator[int]:
    """
    Returns a list of predicate lengths when expanded to normalized form.

    (A AND B) OR C -> [2, 2] because len(A OR C), len(B OR C).
    """
    if depth > max_:
        yield depth
        return

    expression = expression.unnest()

    if not isinstance(expression, exp.Connector):
        yield 1
        return

    depth += 1
    left, right = expression.left, expression.right

    if isinstance(expression, exp.And if dnf else exp.Or):
        for a in _predicate_lengths(left, dnf, max_, depth):
            for b in _predicate_lengths(right, dnf, max_, depth):
                yield a + b
    else:
        yield from _predicate_lengths(left, dnf, max_, depth)
        yield from _predicate_lengths(right, dnf, max_, depth)


def distributive_law(
    expression: exp.Expr, dnf: bool, max_distance: float, simplifier: Simplifier | None = None
):
    """
    x OR (y AND z) -> (x OR y) AND (x OR z)
    (x AND y) OR (y AND z) -> (x OR y) AND (x OR z) AND (y OR y) AND (y OR z)
    """
    if normalized(expression, dnf=dnf):
        return expression

    distance = normalization_distance(expression, dnf=dnf, max_=max_distance)

    if distance > max_distance:
        raise OptimizeError(f"Normalization distance {distance} exceeds max {max_distance}")

    exp.replace_children(expression, lambda e: distributive_law(e, dnf, max_distance))
    to_exp, from_exp = (exp.Or, exp.And) if dnf else (exp.And, exp.Or)

    if isinstance(expression, from_exp):
        a, b = expression.unnest_operands()

        from_func = exp.and_ if from_exp == exp.And else exp.or_
        to_func = exp.and_ if to_exp == exp.And else exp.or_

        simplifier = simplifier or Simplifier(annotate_new_expressions=False)

        if isinstance(a, to_exp) and isinstance(b, to_exp):
            if len(tuple(a.find_all(exp.Connector))) > len(tuple(b.find_all(exp.Connector))):
                return _distribute(a, b, from_func, to_func, simplifier)
            return _distribute(b, a, from_func, to_func, simplifier)
        if isinstance(a, to_exp):
            return _distribute(b, a, from_func, to_func, simplifier)
        if isinstance(b, to_exp):
            return _distribute(a, b, from_func, to_func, simplifier)

    return expression


def _distribute(
    a,
    b,
    from_func: Callable[..., exp.Condition],
    to_func: Callable[..., exp.Condition],
    simplifier: Simplifier,
):
    # When `a` and `b` are connectors of the SAME polarity (e.g. both AND in
    # CNF mode), `b` is distributed across `a`'s children so the existing
    # cross-product handling can simplify them.
    if isinstance(a, exp.Connector) and isinstance(a, type(b)):
        exp.replace_children(
            a,
            lambda c: to_func(
                simplifier.uniq_sort(flatten(from_func(c, b.left))),
                simplifier.uniq_sort(flatten(from_func(c, b.right))),
                copy=False,
            ),
        )
        return a

    # Otherwise apply the textbook rule
    # ``a OR (b.left AND b.right) -> (a OR b.left) AND (a OR b.right)`` (or
    # the AND/OR dual). When `a` is a connector of the OPPOSITE polarity to
    # `b` (e.g. `Or(...) ∨ And(...)` in CNF mode) the previous behaviour was
    # to push `b` into each child of `a`, leaving an intermediate
    # ``Or(And, And)`` that `while_changing` would later cross-product into
    # redundant superset and duplicate clauses. Returning the direct rewrite
    # avoids that detour.
    return to_func(
        simplifier.uniq_sort(flatten(from_func(a, b.left))),
        simplifier.uniq_sort(flatten(from_func(a, b.right))),
        copy=False,
    )
