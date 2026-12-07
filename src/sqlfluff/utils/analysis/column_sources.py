"""Column source planning for SELECT statements.

This module builds an independent "column source plan" for a
:class:`~sqlfluff.utils.analysis.query.Selectable`. Where the existing query
analysis describes *which* tables, targets and wildcards a query contains,
the plan describes *where each output column comes from*:

- an explicit, qualified reference resolves to the single side it names;
- an explicit, unqualified reference resolves to every side that could
  supply it;
- an unqualified join key of a ``JOIN ... USING (...)`` is reported as a
  single synthetic, coalesced column backed by every joined side;
- a wildcard (``*`` / ``t.*``) is expanded in output order using the column
  declarations supplied by the caller.

SQLFluff has no catalog access, so callers pass the columns of each input as
a small mapping keyed by table alias. Without declarations the plan is still
produced (preserving the legacy, catalog-free analysis); only the columns a
wildcard would expand to remain unresolved.
"""

from dataclasses import dataclass
from typing import Optional

from sqlfluff.core.dialects.common import (
    AliasInfo,
    is_qualified,
    iter_raw_references,
)
from sqlfluff.core.parser.segments import BaseSegment
from sqlfluff.utils.analysis.query import Selectable

# A column declaration maps each table alias (the ``ref_str`` of an
# ``AliasInfo``) to the columns declared on that input.
ColumnDeclarations = dict[str, list[str]]


@dataclass(frozen=True)
class ColumnOrigin:
    """A single input column that feeds a planned output column.

    Attributes:
        table_alias: Alias (or unaliased table name) the column is read from.
        column: Name of the column on that input.
        alias_info: The matching ``AliasInfo`` entry, so a report can follow
            ``from_expression_element`` / ``object_reference`` back to the
            actual table node. ``None`` only when the alias is not declared in
            the current selectable (e.g. an unresolvable qualification).
    """

    table_alias: str
    column: str
    alias_info: Optional[AliasInfo]


@dataclass(frozen=True)
class PlannedColumn:
    """One column in the output of a selectable, with its source plan.

    Attributes:
        name: Output column name as written (a selected identifier) or the
            name a wildcard expands to.
        segment: The ``select_clause_element`` segment producing the column.
        origins: Input columns feeding this output column. Empty when the
            source cannot be resolved without catalog information.
        synthetic: True for the coalesced column of an unqualified
            ``JOIN ... USING`` key, which merges every joined side.
        from_wildcard: True for columns produced by expanding a wildcard.
        resolved: False when a source or wildcard expansion needs column
            declarations that were not supplied.
    """

    name: str
    segment: BaseSegment
    origins: list[ColumnOrigin]
    synthetic: bool = False
    from_wildcard: bool = False
    resolved: bool = True


def _normalise_declarations(
    declarations: Optional[ColumnDeclarations],
) -> dict[str, list[str]]:
    """Normalise declaration keys and column names for case-insensitive lookup."""
    if not declarations:
        return {}
    return {alias.upper(): list(columns) for alias, columns in declarations.items()}


def _alias_lookup(select_info_aliases: list[AliasInfo]) -> dict[str, AliasInfo]:
    """Map each alias ``ref_str`` (upper cased) to its ``AliasInfo``."""
    return {
        alias_info.ref_str.upper(): alias_info
        for alias_info in select_info_aliases
        if alias_info.ref_str
    }


def _using_columns(selectable: Selectable) -> dict[str, list[str]]:
    """Map each ``USING`` column (upper cased) to the aliases of its join.

    A ``USING`` key coalesces the same-named column from every side of the
    join it belongs to. Nested/bracketed joins are flattened, so the value is
    the full list of table aliases in scope when the join is evaluated.
    """
    using_map: dict[str, list[str]] = {}
    select_info = selectable.select_info
    if not select_info:
        return using_map
    for join_clause in selectable.selectable.recursive_crawl(
        "join_clause", no_recursive_seg_type="select_statement"
    ):
        # Keep the raw (original-casing) names for output, keyed upper cased.
        using_names: list[str] = []
        seen_using = False
        for seg in join_clause.iter_segments():
            if seg.is_type("keyword") and seg.raw_upper == "USING":
                seen_using = True
            elif seen_using and seg.is_type("bracketed"):
                for subseg in seg.segments:
                    if subseg.is_type("identifier"):
                        using_names.append(subseg.raw)
                seen_using = False
        if not using_names:
            continue
        # Every table introduced before/within this join is a side of it.
        joined_aliases = [
            alias_info.ref_str
            for alias_info in select_info.table_aliases
            if alias_info.ref_str
        ]
        for name in using_names:
            using_map.setdefault(name.upper(), [])
            for alias in joined_aliases:
                if alias not in using_map[name.upper()]:
                    using_map[name.upper()].append(alias)
    return using_map


def _declared_columns(
    alias: str, declarations: dict[str, list[str]]
) -> Optional[list[str]]:
    """Return the declared columns of an alias, or ``None`` if undeclared."""
    return declarations.get(alias.upper())


def _origin(
    alias: str, column: str, aliases: dict[str, AliasInfo]
) -> ColumnOrigin:
    return ColumnOrigin(
        table_alias=alias,
        column=column,
        alias_info=aliases.get(alias.upper()),
    )


def _plan_explicit_target(
    segment: BaseSegment,
    reference: BaseSegment,
    dialect_name: Optional[str],
    aliases: dict[str, AliasInfo],
    declarations: dict[str, list[str]],
    using_map: dict[str, list[str]],
) -> PlannedColumn:
    """Plan an explicit (non-wildcard) column reference target."""
    parts = [part.part for part in iter_raw_references(reference, dialect_name)]
    if is_qualified(reference, dialect_name):
        # ``a.id`` reads the column from exactly the named side.
        table_alias, column = parts[-2], parts[-1]
        alias_info = aliases.get(table_alias.upper())
        origins = (
            [_origin(table_alias, column, aliases)] if alias_info is not None else []
        )
        return PlannedColumn(
            name=column, segment=segment, origins=origins, resolved=bool(origins)
        )

    column = parts[-1]
    # An unqualified ``USING`` key is one coalesced, synthetic column backed
    # by every joined side, even though ``a.id`` / ``b.id`` still exist.
    if column.upper() in using_map:
        origins = [
            _origin(alias, column, aliases) for alias in using_map[column.upper()]
        ]
        return PlannedColumn(
            name=column,
            segment=segment,
            origins=origins,
            synthetic=True,
        )

    # A plain unqualified column could come from any side. With declarations
    # keep only the sides that actually declare it; otherwise every alias is a
    # candidate and the reference stays unresolved.
    candidate_aliases = [
        alias_info.ref_str for alias_info in aliases.values() if alias_info.ref_str
    ]
    if declarations:
        matching = [
            alias
            for alias in candidate_aliases
            if (columns := _declared_columns(alias, declarations)) is not None
            and column.upper() in {declared.upper() for declared in columns}
        ]
        origins = [_origin(alias, column, aliases) for alias in matching]
        return PlannedColumn(
            name=column, segment=segment, origins=origins, resolved=bool(origins)
        )

    origins = [_origin(alias, column, aliases) for alias in candidate_aliases]
    return PlannedColumn(
        name=column, segment=segment, origins=origins, resolved=False
    )


def _plan_wildcard_target(
    segment: BaseSegment,
    selectable: Selectable,
    aliases: dict[str, AliasInfo],
    declarations: dict[str, list[str]],
    using_map: dict[str, list[str]],
) -> list[PlannedColumn]:
    """Expand a wildcard target into planned columns, in output order."""
    wildcard_info = next(
        (info for info in selectable.get_wildcard_info() if info.segment is segment),
        None,
    )
    tables = wildcard_info.tables if wildcard_info else []

    # A qualified wildcard (``t.*``) expands only that side's columns and never
    # applies the unqualified-``USING`` coalescing.
    if "." in segment.raw:
        table_alias = segment.raw.rsplit(".", 1)[0].strip()
        columns = _declared_columns(table_alias, declarations)
        if columns is None:
            return [
                PlannedColumn(
                    name="*",
                    segment=segment,
                    origins=[],
                    from_wildcard=True,
                    resolved=False,
                )
            ]
        return [
            PlannedColumn(
                name=column,
                segment=segment,
                origins=[_origin(table_alias, column, aliases)],
                from_wildcard=True,
            )
            for column in columns
        ]

    # An unqualified wildcard emits each coalesced ``USING`` key once, then
    # the remaining columns of every side, in table order. Same-named columns
    # on different sides stay separate (e.g. two independent ``note`` columns);
    # only the coalesced ``USING`` keys are emitted just once.
    if not declarations:
        # Without catalog information the wildcard output cannot be expanded.
        # Keep the legacy analysis by reporting an unresolvable wildcard
        # rather than inventing columns.
        return [
            PlannedColumn(
                name="*",
                segment=segment,
                origins=[],
                from_wildcard=True,
                resolved=False,
            )
        ]
    planned: list[PlannedColumn] = []
    using_keys = set(using_map.keys())
    for using_key in using_map:
        # Prefer the name as written in the select target's own USING list.
        using_name = next(
            (
                col.raw
                for col in (
                    selectable.select_info.using_cols
                    if selectable.select_info
                    else []
                )
                if col.raw_upper == using_key
            ),
            using_key,
        )
        origins = [
            _origin(alias, using_name, aliases)
            for alias in using_map[using_key]
        ]
        planned.append(
            PlannedColumn(
                name=using_name,
                segment=segment,
                origins=origins,
                synthetic=True,
                from_wildcard=True,
            )
        )

    any_undeclared = False
    for table_alias in tables:
        columns = _declared_columns(table_alias, declarations)
        if columns is None:
            any_undeclared = True
            continue
        for column in columns:
            if column.upper() in using_keys:
                continue
            planned.append(
                PlannedColumn(
                    name=column,
                    segment=segment,
                    origins=[_origin(table_alias, column, aliases)],
                    from_wildcard=True,
                )
            )

    if any_undeclared:
        # At least one side has no declarations. Keep whatever expanded, but
        # append an unresolved marker so the missing columns are not silently
        # treated as fully resolved.
        if not planned:
            return [
                PlannedColumn(
                    name="*",
                    segment=segment,
                    origins=[],
                    from_wildcard=True,
                    resolved=False,
                )
            ]
        planned.append(
            PlannedColumn(
                name="*",
                segment=segment,
                origins=[],
                from_wildcard=True,
                resolved=False,
            )
        )
        return planned
    return planned


def get_column_source_plan(
    selectable: Selectable,
    column_declarations: Optional[ColumnDeclarations] = None,
) -> list[PlannedColumn]:
    """Build a column source plan for a single selectable.

    Args:
        selectable: The selectable to plan. Only its own SELECT clause is
            analysed; subqueries keep their own, separate plans and nothing is
            pushed through an outer query.
        column_declarations: Optional mapping of table alias (or unaliased
            table name) to the columns declared on that input. Used to expand
            wildcards and disambiguate unqualified references. When omitted
            the plan still resolves explicit references and ``USING`` keys;
            wildcard expansion is reported as unresolved.

    Returns:
        The planned output columns in SELECT order, each carrying its input
        origins and synthetic/wildcard/resolved flags.
    """
    select_info = selectable.select_info
    if not select_info:
        return []

    dialect_name = selectable.dialect.name if selectable.dialect else None
    aliases = _alias_lookup(select_info.table_aliases)
    declarations = _normalise_declarations(column_declarations)
    using_map = _using_columns(selectable)

    planned: list[PlannedColumn] = []
    for target in select_info.select_targets:
        if target.get_child("wildcard_expression"):
            planned.extend(
                _plan_wildcard_target(
                    target, selectable, aliases, declarations, using_map
                )
            )
            continue
        reference = target.get_child("column_reference")
        if reference is None:
            # Expressions, literals and functions have no named table source.
            planned.append(
                PlannedColumn(
                    name=target.raw,
                    segment=target,
                    origins=[],
                    resolved=False,
                )
            )
            continue
        planned.append(
            _plan_explicit_target(
                target,
                reference,
                dialect_name,
                aliases,
                declarations,
                using_map,
            )
        )
    return planned
