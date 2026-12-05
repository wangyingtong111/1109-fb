"""Tools for more complex analysis of SELECT statements."""

import logging
from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import Enum
from functools import cached_property
from typing import Generic, NamedTuple, Optional, TypeVar, Union, cast

from sqlfluff.core.dialects.base import Dialect
from sqlfluff.core.dialects.common import (
    AliasInfo,
    get_from_clause_aliases,
    is_qualified,
)
from sqlfluff.core.parser import BaseSegment
from sqlfluff.dialects.dialect_ansi import ObjectReferenceSegment
from sqlfluff.utils.analysis.select import (
    SelectStatementColumnsAndTables,
    get_select_statement_info,
)
from sqlfluff.utils.functional import Segments, sp

analysis_logger = logging.getLogger("sqlfluff.rules.analysis")


# Segment types which directly are or contain selectables.
SELECTABLE_TYPES = (
    "with_compound_statement",
    "set_expression",
    "select_statement",
)

# Segment types which are likely to contain a subselect.
SUBSELECT_TYPES = (
    "merge_statement",
    "update_statement",
    "delete_statement",
    # NOTE: Values clauses won't have sub selects, but it's
    # also harmless to look, and they may appear in similar
    # locations. We include them here because they come through
    # the same code paths - although are likely to return nothing.
    "values_clause",
)


class QueryType(Enum):
    """Query type: Simple is just a query; WithCompound has CTE(s)."""

    Simple = 1
    WithCompound = 2


class WildcardInfo(NamedTuple):
    """Structure returned by Selectable.get_wildcard_info()."""

    segment: BaseSegment
    tables: list[str]


@dataclass(frozen=True)
class CTEReference:
    """A single named reference which binds to a CTE definition.

    The same CTE may be referenced from many places, so one of these is
    produced per reference rather than per definition. Multiple references
    pointing at the same definition are all retained, and the analysis does
    not mutate the query view (e.g. by removing the first match) as it runs.

    Attributes:
        name: The name used at the reference site, normalized with the
            dialect's identifier casing so that references which differ only
            by case still compare equal where the dialect treats them so.
        reference_segment: The ``table_reference`` segment at the reference
            site.
        definition_segment: The ``common_table_expression`` segment at the
            definition site which the reference binds to.
        name_segment: The identifier segment which names the bound CTE.
        query: The :class:`Query` modelling the bound CTE.
        recursive: Whether the binding is a self reference permitted by a
            ``WITH RECURSIVE`` definition.
    """

    name: str
    reference_segment: BaseSegment
    definition_segment: BaseSegment
    name_segment: BaseSegment
    query: "Query"
    recursive: bool = False


@dataclass
class Selectable:
    """A "SELECT" query segment."""

    selectable: BaseSegment
    dialect: Dialect

    def as_str(self) -> str:
        """String representation for logging/testing."""
        return self.selectable.raw

    @cached_property
    def select_info(self) -> Optional[SelectStatementColumnsAndTables]:
        """Returns SelectStatementColumnsAndTables on the SELECT."""
        if self.selectable.is_type("select_statement"):
            return get_select_statement_info(
                self.selectable, self.dialect, early_exit=False
            )
        else:  # DML or values_clause
            # This is a bit dodgy, but a very useful abstraction. Here, we
            # interpret a DML or values_clause segment as if it were a SELECT.
            # Someday, we may need to tweak this, e.g. perhaps add a separate
            # QueryType for this (depending on the needs of the rules that use
            # it.
            #
            # For more info on the syntax and behavior of VALUES and its
            # similarity to a SELECT statement with literal values (no table
            # source), see the "Examples" section of the Postgres docs page:
            # (https://www.postgresql.org/docs/8.2/sql-values.html).
            values = Segments(self.selectable)
            alias_expressions = values.children(sp.is_type("alias_expression"))
            table_aliases: list[AliasInfo] = []
            if alias_expressions:
                # A VALUES clause carries its alias as a direct child.
                for alias_expression in alias_expressions:
                    name = (
                        Segments(alias_expression)
                        .children()
                        .first(sp.is_type("naked_identifier", "quoted_identifier"))
                    )
                    table_aliases.append(
                        AliasInfo(
                            name[0].raw if name else "",
                            name[0] if name else None,
                            bool(name),
                            self.selectable,
                            alias_expression,
                            None,
                        )
                    )
            elif values.children(sp.is_type("from_expression")):
                # In some dialects (e.g. MySQL) the target table(s) of an
                # UPDATE are parsed as from_expression(s), so their aliases live
                # inside from_expression_elements (and join clauses, for
                # multi-table updates) rather than as direct children. Reuse the
                # canonical from-clause alias resolution instead of re-deriving
                # aliases here, so joined and nested targets resolve exactly as
                # they do in a SELECT.
                # https://github.com/sqlfluff/sqlfluff/issues/6147
                dialect_name = self.dialect.name if self.dialect else None
                table_aliases = [
                    alias
                    for _, alias in get_from_clause_aliases(
                        self.selectable, dialect_name
                    )
                ]

            if not table_aliases:
                # Preserve the longstanding behavior of always registering
                # one (possibly anonymous) alias for the DML target.
                table_aliases = [
                    AliasInfo("", None, False, self.selectable, None, None)
                ]

            return SelectStatementColumnsAndTables(
                select_statement=self.selectable,
                table_aliases=table_aliases,
                standalone_aliases=[],
                reference_buffer=[],
                select_targets=[],
                col_aliases=[],
                using_cols=[],
                table_reference_buffer=[],
            )

    def get_wildcard_info(self) -> list[WildcardInfo]:
        """Find wildcard (*) targets in the SELECT."""
        buff: list[WildcardInfo] = []
        # Some select-like statements don't have select_info
        # (e.g. test_exasol_invalid_foreign_key_from)
        if not self.select_info:  # pragma: no cover
            # TODO: Review whether to remove this.
            # Restructure of Exasol dialect means it no longer applies.
            return buff
        for seg in self.select_info.select_targets:
            if seg.get_child("wildcard_expression"):
                if "." in seg.raw:
                    # The wildcard specifies a target table.
                    table = seg.raw.rsplit(".", 1)[0]
                    buff.append(WildcardInfo(seg, [table]))
                else:
                    # The wildcard is unqualified (i.e. does not specify a
                    # table). This means to include all columns from all the
                    # tables in the query.
                    buff.append(
                        WildcardInfo(
                            seg,
                            [
                                (
                                    alias_info.ref_str
                                    if alias_info.aliased
                                    else alias_info.from_expression_element.raw
                                )
                                for alias_info in self.select_info.table_aliases
                                if alias_info.ref_str
                            ],
                        )
                    )
        return buff

    def find_alias(self, table: str) -> Optional[AliasInfo]:
        """Find corresponding table_aliases entry (if any) matching "table"."""
        alias_info = [
            t
            for t in (self.select_info.table_aliases if self.select_info else [])
            if t.aliased and t.ref_str == table
        ]
        assert len(alias_info) <= 1
        return alias_info[0] if alias_info else None


T = TypeVar("T", bound="Query")


@dataclass
class Query(Generic[T]):
    """A main SELECT query plus possible CTEs."""

    query_type: QueryType
    dialect: Dialect
    selectables: list[Selectable] = field(default_factory=list)
    ctes: dict[str, T] = field(default_factory=dict)
    # CTEs belonging to this query's own WITH statement, in the order in
    # which they were declared. Order matters for name resolution: in a
    # non-recursive WITH a name only becomes visible to later definitions,
    # so it cannot shadow an outer CTE from an earlier position. The
    # ``ctes`` mapping above stays keyed by name for the existing lookup API.
    cte_definitions: list[T] = field(default_factory=list)
    # Parent scope. This query can "see" CTEs defined by parents.
    parent: Optional[T] = field(default=None)
    # subqueries are subselects in either the SELECT or FROM clause.
    subqueries: list[T] = field(default_factory=list)
    cte_definition_segment: Optional[BaseSegment] = field(default=None)
    cte_name_segment: Optional[BaseSegment] = field(default=None)
    is_subquery: Optional[bool] = None
    # Whether the WITH statement which owns this query's CTEs was declared
    # RECURSIVE. Only meaningful when ``cte_definitions`` is non-empty.
    recursive: bool = False
    # The WITH statement segment which owns ``cte_definitions``. ``None`` for
    # queries which do not introduce their own WITH statement. Held directly
    # (rather than reached via parent links) because segment parent references
    # are weak and may have been garbage collected by analysis time.
    with_segment: Optional[BaseSegment] = field(default=None)

    def __post_init__(self) -> None:
        # Once instantiated, set the `parent` attribute of any
        # subqueries and ctes. Some might already be set - but
        # we'll reset them anyway here.
        for subquery in self.subqueries:
            subquery.parent = self
            # We set this here to prevent a potential recursion error in RF03.
            subquery.is_subquery = True
        # NOTE: In normal operation, CTEs are typically set after
        # instantiation, and so for this method there aren't normally
        # any present. It is included here for completeness but not
        # covered in the test suite.
        # See `.from_segment()` for the way `parent` is set for CTEs.
        for cte in self.ctes.values():  # pragma: no cover
            cte.parent = self

    @property
    def children(self: T) -> list[T]:
        """Children could be CTEs, subselects or Others."""
        return list(self.ctes.values()) + self.subqueries

    def as_dict(self: T) -> dict:
        """Dict representation for logging/testing."""
        result: dict[str, Union[str, list[str], dict, list[dict]]] = {}
        if self.query_type != QueryType.Simple:
            result["query_type"] = self.query_type.name
        if self.selectables:
            result["selectables"] = [s.as_str() for s in self.selectables]
        if self.ctes:
            result["ctes"] = {k: v.as_dict() for k, v in self.ctes.items()}
        if self.subqueries:
            result["subqueries"] = [q.as_dict() for q in self.subqueries]
        return result

    def lookup_cte(self: T, name: str, pop: bool = True) -> Optional[T]:
        """Look up a CTE by name, in the current or any parent scope."""
        cte = self.ctes.get(name.upper())
        if cte:
            if pop:
                del self.ctes[name.upper()]
            return cte
        if self.parent:
            return self.parent.lookup_cte(name, pop)
        else:
            return None

    @cached_property
    def cte_references(self: T) -> list[CTEReference]:
        """All references which bind to a CTE visible from this query.

        The list covers every unqualified ``table_reference`` in the whole
        query tree (this query, its CTEs and its subqueries) which resolves
        to a CTE definition. References to ordinary tables are not included.
        One entry is produced per reference site, so several entries can
        point at the same definition; the query view is never modified while
        collecting them, so unused or repeatedly referenced CTEs remain
        queryable.

        Name resolution follows the lexical scoping of a non-recursive
        ``WITH``: a name declared later in an inner ``WITH`` does not bind a
        reference which appears before that declaration, even when an outer
        CTE of the same name exists. A reference inside a recursive CTE's
        own definition binds to that CTE only when its ``WITH`` statement is
        recursive.
        """
        return list(_iter_cte_references(self))

    def cte_references_by_segment(self: T) -> dict[BaseSegment, CTEReference]:
        """Map each reference segment to its resolved CTE reference.

        This is the lookup companion to :attr:`cte_references`, keyed by the
        ``table_reference`` segment at each reference site. It lets callers
        resolve the definition behind any individual reference.
        """
        return {ref.reference_segment: ref for ref in self.cte_references}

    def resolve_cte_reference(
        self: T, reference_segment: BaseSegment
    ) -> Optional[CTEReference]:
        """Resolve a single ``table_reference`` segment to its CTE binding.

        Returns the :class:`CTEReference` if the segment is an unqualified
        reference to a visible CTE, otherwise ``None`` (e.g. for ordinary
        tables or schema-qualified references).
        """
        return self.cte_references_by_segment().get(reference_segment)

    def crawl_sources(
        self: T,
        segment: BaseSegment,
        recurse_into: bool = True,
        pop: bool = False,
        lookup_cte: bool = True,
    ) -> Iterator[Union[str, T]]:
        """Find SELECTs, table refs, or value table function calls in segment.

        For each SELECT, yield a list of Query objects. As we find table
        references or function call strings, yield those.
        """
        found_nested_select = False
        for seg in segment.recursive_crawl(
            "table_reference",
            "set_expression",
            "select_statement",
            "values_clause",
            recurse_into=False,
            allow_self=False,
        ):
            # Crawl efficiently, don't recurse here. We do that later.
            # What do we have?
            # 1. If it's a table reference, work out whether it's to a CTE
            #    or to an external table.
            if seg.is_type("table_reference"):
                _seg = cast(ObjectReferenceSegment, seg)
                if not is_qualified(_seg, self.dialect.name) and lookup_cte:
                    cte = self.lookup_cte(_seg.raw, pop=pop)
                    if cte:
                        # It's a CTE.
                        yield cte
                # It's an external table reference.
                yield _seg.raw
            # 2. If it's some kind of more complex expression which is still
            #    valid in this position, generate an appropriate sub-select.
            else:
                assert seg.is_type(
                    "set_expression", "select_statement", "values_clause"
                )
                found_nested_select = True
                # Generate a subquery, referencing the current query
                # as the parent.
                yield self.__class__.from_segment(seg, self.dialect, parent=self)
        if not found_nested_select:
            # If we reach here, the SELECT may be querying from a value table
            # function, e.g. UNNEST(). For our purposes, this is basically the
            # same as an external table. Return the "table" part as a string.
            table_expr = segment.get_child("table_expression")
            if table_expr:
                yield table_expr.raw

    @classmethod
    def _extract_subqueries(
        cls: type[T], selectable: Selectable, dialect: Dialect
    ) -> Iterator[T]:
        """Given a Selectable, extract subqueries."""
        assert selectable.selectable.is_type(
            *SELECTABLE_TYPES,
            *SUBSELECT_TYPES,
        ), f"Found unexpected {selectable.selectable}"

        # For MERGE, UPDATE & DELETE, we should expect to find a sub select.
        for subselect in selectable.selectable.recursive_crawl(
            *SELECTABLE_TYPES,
            recurse_into=False,
            allow_self=False,
        ):
            # NOTE: We don't need to set the parent here, because it will
            # be set when attached to the parent later.
            yield cls.from_segment(subselect, dialect=dialect)

    @classmethod
    def from_root(cls: type[T], root_segment: BaseSegment, dialect: Dialect) -> T:
        """Given a root segment, find the first appropriate selectable and analyse."""
        selectable_segment = next(
            # Could be a Selectable or a MERGE
            root_segment.recursive_crawl(*SELECTABLE_TYPES, "merge_statement"),
            None,
        )
        assert selectable_segment, f"No selectable found in {root_segment.raw!r}."
        return cls.from_segment(selectable_segment, dialect=dialect)

    @classmethod
    def from_segment(
        cls: type[T],
        segment: BaseSegment,
        dialect: Dialect,
        parent: Optional[T] = None,
    ) -> T:
        """Recursively generate a query from an appropriate segment."""
        assert segment.is_type(*SELECTABLE_TYPES, *SUBSELECT_TYPES), (
            f"Invalid segment for `from_segment`: {segment}"
        )

        selectables = []
        subqueries = []
        cte_defs: list[BaseSegment] = []
        query_type = QueryType.Simple
        recursive = False
        with_segment: Optional[BaseSegment] = None

        if segment.is_type("select_statement", *SUBSELECT_TYPES):
            # It's a select. Instantiate a Query.
            selectables = [Selectable(segment, dialect=dialect)]
        elif segment.is_type("set_expression"):
            # It's a set expression. There may be multiple selectables.
            for _seg in segment.recursive_crawl("select_statement", recurse_into=False):
                selectables.append(Selectable(_seg, dialect=dialect))
        else:
            # Otherwise it's a WITH statement.
            assert segment.is_type("with_compound_statement")
            query_type = QueryType.WithCompound
            recursive = _is_recursive_with(segment)
            with_segment = segment
            for _seg in segment.recursive_crawl(
                # NOTE: We don't _specify_ set expressions here, because
                # all set expressions are made of selects, and we
                # want to look straight through to those child
                # expressions.
                "select_statement",
                recurse_into=False,
                no_recursive_seg_type="common_table_expression",
            ):
                selectables.append(Selectable(_seg, dialect=dialect))

            # We also need to handle CTEs
            for _seg in segment.recursive_crawl(
                "common_table_expression",
                recurse_into=False,
                # Don't recurse into any other WITH statements.
                no_recursive_seg_type="with_compound_statement",
            ):
                # Just store the segments for now.
                cte_defs.append(_seg)

        # Extract subqueries from any selectables.
        for selectable in selectables:
            # NOTE: If any VALUES clauses are present, they pass through here
            # safely without Exception. They won't yield any subqueries.
            subqueries += list(cls._extract_subqueries(selectable, dialect))

        # Instantiate the query
        outer_query = cls(
            query_type,
            dialect,
            selectables,
            parent=parent,
            subqueries=subqueries,
            recursive=query_type is QueryType.WithCompound and recursive,
            with_segment=(
                with_segment
                if query_type is QueryType.WithCompound
                else None
            ),
        )

        # If we don't have any CTEs, we can stop now.
        if not cte_defs:
            return outer_query

        # Otherwise build up the CTE map.
        ctes = {}
        cte_definitions: list[T] = []
        for cte in cte_defs:
            # NOTE: This feels a little risky to just assume the first segment
            # is the name, but it's the same functionality we've run with for
            # a while.
            name_seg = cte.segments[0]
            name = name_seg.raw_normalized(False).upper()
            # Get the query out of it, just stop on the first one we find.
            try:
                inner_qry = next(
                    cte.recursive_crawl(
                        *SELECTABLE_TYPES,
                        "values_clause",
                        # Very rarely, we might find things like update
                        # clauses in here, handle them accordingly.
                        *SUBSELECT_TYPES,
                    ),
                )
            # If this fails it's because we didn't find anything "selectable"
            # in the CTE. Flag this up, but then carry on. It's likely something
            # strange (w.g. a Clickhouse WITH clause setting a with).
            except StopIteration:  # pragma: no cover
                # Log it as an issue, but otherwise skip this one.
                analysis_logger.info(f"Skipping unexpected CTE structure: {cte.raw!r}")
                continue
            qry = cls.from_segment(inner_qry, dialect=dialect, parent=outer_query)
            assert qry
            # Populate the CTE specific args.
            qry.cte_definition_segment = cte
            qry.cte_name_segment = name_seg
            # File it in the dictionary.
            ctes[name] = qry
            cte_definitions.append(qry)

        # Set the CTEs attribute on the outer.
        # NOTE: Because we're setting this after instantiation, it's important
        # that we've already set the `parent` value of the cte queries.
        outer_query.ctes = ctes
        outer_query.cte_definitions = cte_definitions
        return outer_query


def _is_recursive_with(with_segment: BaseSegment) -> bool:
    """Whether a ``with_compound_statement`` carries the RECURSIVE keyword."""
    for seg in with_segment.segments:
        if seg.is_type("keyword") and seg.raw_upper == "RECURSIVE":
            return True
    return False


def _cte_identifier_name(identifier: BaseSegment) -> str:
    """Normalize a CTE name or table reference name for comparison.

    The dialect's identifier casing is applied via ``raw_normalized`` so
    that unquoted names fold in the same way the parser already folds them,
    while quoted names keep whatever casing (or lack of folding) the dialect
    assigns to quoted identifiers.
    """
    return identifier.raw_normalized()


def _cte_name_matches(
    definition_name: BaseSegment, reference_name: BaseSegment
) -> bool:
    """Whether a reference identifier names a given CTE identifier.

    Dialects which define a casefold (the common case) are compared on their
    normalized values, preserving the dialect's rules: folded identifiers
    compare case-insensitively, while quoted, case-sensitive identifiers keep
    their exact casing.

    A few dialects (notably BigQuery and MySQL) parse the same unquoted name
    with a casefold at a CTE definition but without one at a reference site.
    When exactly one side carries a casefold (the parser asymmetry), fall
    back to an upper-case comparison so the two remain comparable. When
    neither side folds, the identifiers are genuinely case-sensitive (e.g.
    ClickHouse, or quoted Postgres names) and compare on exact casing.
    """
    definition_value = definition_name.raw_normalized()
    reference_value = reference_name.raw_normalized()
    # When both sides agree on whether they fold, compare the normalized
    # values directly: folded identifiers compare case-insensitively and
    # genuinely case-sensitive ones (neither side folds) on exact casing.
    if bool(definition_name.casefold) == bool(reference_name.casefold):
        return definition_value == reference_value
    # One side folds and the other does not: the parser asymmetry described
    # above. Fall back to upper-case comparison to keep them comparable.
    return definition_value.upper() == reference_value.upper()


def _unqualified_reference_identifier(
    reference_segment: BaseSegment, dialect_name: Optional[str]
) -> Optional[BaseSegment]:
    """Return the identifier of an unqualified table reference, if it has one.

    Qualified references (e.g. ``schema.table``) cannot name a CTE, because
    CTEs are only visible by their bare name, so those return ``None``.
    """
    if is_qualified(reference_segment, dialect_name):
        return None
    return reference_segment.get_child("identifier")


def _iter_query_tree(query: Query) -> Iterator[Query]:
    """Yield the query and every query nested under it (CTEs and subqueries)."""
    yield query
    for cte in query.cte_definitions:
        yield from _iter_query_tree(cte)
    for subquery in query.subqueries:
        yield from _iter_query_tree(subquery)


def _iter_cte_references(root: Query) -> Iterator[CTEReference]:
    """Bind every CTE reference in ``root``'s query tree.

    Resolution walks the parsed tree in source order, maintaining the lexical
    scope introduced by each ``WITH`` statement rather than just checking
    whether a name exists anywhere. Within a non-recursive ``WITH`` a CTE is
    only visible from declarations and the final query which follow it, so a
    later inner name cannot preempt an outer one; in a recursive ``WITH`` the
    names are additionally visible inside their own definitions.
    """
    # Index every selectable segment by the query which models it, so a
    # reference can locate its owning query without repeated tree walks.
    owners: dict[BaseSegment, Query] = {}
    for query in _iter_query_tree(root):
        for selectable in query.selectables:
            owners[selectable.selectable] = query
        # A WITH feeding a DML statement has no ordinary selectables, but
        # the statement still holds references which the query owns.
        if not query.selectables and query.cte_definitions:
            assert query.with_segment is not None
            owners[query.with_segment] = query

    tree_root = _root_segment(root)

    # Emit references in source order so reports built from the result stay
    # stable. ``recursive_crawl`` is a pre-order depth first walk.
    for reference_segment in tree_root.recursive_crawl("table_reference"):
        reference_identifier = _unqualified_reference_identifier(
            reference_segment, root.dialect.name
        )
        if reference_identifier is None:
            continue
        owner = _owning_query(reference_segment, owners, tree_root)
        if owner is None:  # pragma: no cover
            continue
        bound = _resolve_reference(
            reference_identifier, reference_segment, owner
        )
        if bound is not None:
            yield bound


def _root_segment(root: Query) -> BaseSegment:
    """Find a parse-tree segment which contains the whole query tree."""
    # Prefer the WITH statement held directly on the query: it contains
    # every CTE definition and the final query, and avoids relying on weak
    # parent references which may have been garbage collected.
    if root.with_segment is not None:
        return root.with_segment
    if root.selectables:
        return root.selectables[0].selectable
    raise ValueError(  # pragma: no cover
        "Cannot locate a root segment for an empty query."
    )


def _owning_query(
    reference_segment: BaseSegment,
    owners: dict[BaseSegment, Query],
    tree_root: BaseSegment,
) -> Optional[Query]:
    """Find the query whose selectable directly contains a reference."""
    # First try the (fast) parent links, which are usually populated.
    segment: Optional[BaseSegment] = reference_segment
    while segment:
        owner = owners.get(segment)
        if owner is not None:
            return owner
        parent_tuple = segment.get_parent()
        segment = parent_tuple[0] if parent_tuple else None

    # Weak parent references may have been garbage collected. Re-establish
    # them by walking down from the root and retry the innermost selectable
    # which contains the reference.
    tree_root.path_to(reference_segment)
    for selectable in sorted(
        owners,
        key=lambda candidate: _segment_depth(candidate, tree_root),
        reverse=True,
    ):
        if selectable is tree_root or _segment_contains(selectable, reference_segment):
            return owners[selectable]
    return None  # pragma: no cover


def _segment_depth(segment: BaseSegment, tree_root: BaseSegment) -> int:
    """Depth of ``segment`` below ``tree_root`` via its parse path."""
    if segment is tree_root:
        return 0
    return len(tree_root.path_to(segment))


def _resolve_reference(
    reference_identifier: BaseSegment,
    reference_segment: BaseSegment,
    owner: Query,
) -> Optional[CTEReference]:
    """Resolve a named reference against the lexical scopes around its query."""
    # Walk scopes from the innermost query outwards. A CTE declared in an
    # inner WITH hides any outer CTE of the same name, but only once its
    # declaration is in scope at the reference site.
    query: Optional[Query] = owner
    while query is not None:
        cte_query = _lookup_in_scope(
            reference_identifier, reference_segment, query
        )
        if cte_query is not None:
            assert cte_query.cte_definition_segment is not None
            assert cte_query.cte_name_segment is not None
            return CTEReference(
                name=_cte_identifier_name(reference_identifier),
                reference_segment=reference_segment,
                definition_segment=cte_query.cte_definition_segment,
                name_segment=cte_query.cte_name_segment,
                query=cte_query,
                recursive=_is_self_reference(reference_segment, cte_query),
            )
        query = query.parent
    return None


def _lookup_in_scope(
    reference_identifier: BaseSegment,
    reference_segment: BaseSegment,
    query: Query,
) -> Optional[Query]:
    """Find a CTE of ``name`` declared by this query's own WITH statement.

    Honors declaration order: in a non-recursive WITH only CTEs declared
    before the reference are visible, so a later declaration cannot capture
    a reference which an outer scope would otherwise bind.
    """
    for cte_query in query.cte_definitions:
        assert cte_query.cte_name_segment is not None
        if not _cte_name_matches(
            cte_query.cte_name_segment, reference_identifier
        ):
            continue
        if _cte_is_visible(cte_query, reference_segment, query):
            return cte_query
        # The name exists in this scope but is not visible yet (e.g. a
        # non-recursive self reference, or a declaration later than the
        # reference). Don't bind here and don't let an outer scope win
        # either: the inner declaration shadows the name from this point
        # in the WITH statement, even though the reference itself precedes
        # the shadowing declaration.
        return None
    return None


def _cte_is_visible(
    cte_query: Query, reference_segment: BaseSegment, owner: Query
) -> bool:
    """Whether ``cte_query`` is in scope at ``reference_segment``.

    A CTE is visible from the final query of its WITH statement and from
    sibling CTEs declared after it. A recursive WITH additionally makes each
    CTE visible inside its own definition. Anything before the declaration
    (including the CTE's own body in a non-recursive WITH) must keep
    resolving to outer scopes.
    """
    assert cte_query.cte_definition_segment is not None
    definition = cte_query.cte_definition_segment

    # Self references are only valid when the owning WITH is recursive.
    if _segment_contains(definition, reference_segment):
        return owner.recursive

    # The reference is elsewhere in the same WITH statement: the CTE has to
    # be declared before it, otherwise an outer CTE of the same name wins.
    if not owner.with_segment or not _segment_contains(
        owner.with_segment, reference_segment
    ):
        return False  # pragma: no cover
    return _precedes(definition, reference_segment)


def _is_self_reference(
    reference_segment: BaseSegment, cte_query: Query
) -> bool:
    """Whether a reference sits inside the CTE definition it binds to."""
    assert cte_query.cte_definition_segment is not None
    return _segment_contains(
        cte_query.cte_definition_segment, reference_segment
    )


def _segment_contains(outer: BaseSegment, inner: BaseSegment) -> bool:
    """Whether ``inner`` is ``outer`` itself or nested inside it."""
    if outer is inner:
        return True
    # ``path_to`` searches down from ``outer`` and (re)populates parent links
    # as it goes, so it remains reliable even when a segment's weak parent
    # reference has been garbage collected. An empty path means no
    # containment.
    return bool(outer.path_to(inner))


def _precedes(first: BaseSegment, second: BaseSegment) -> bool:
    """Whether ``first`` starts at or before ``second`` in the parsed file."""
    if not first.pos_marker or not second.pos_marker:  # pragma: no cover
        # Parsed segments always carry position markers; fall back to raw
        # tree order only in synthetic cases which do not.
        return True
    return first.pos_marker <= second.pos_marker
