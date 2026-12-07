"""Tests for the independent column source plan."""

from typing import Optional

from sqlfluff.core import Linter
from sqlfluff.utils.analysis.column_sources import (
    ColumnOrigin,
    ColumnDeclarations,
    PlannedColumn,
    get_column_source_plan,
)
from sqlfluff.utils.analysis.query import Query, Selectable


def _plan(
    sql: str, column_declarations: Optional[ColumnDeclarations] = None
) -> tuple[Selectable, list[PlannedColumn]]:
    linter = Linter(dialect="ansi")
    parsed = linter.parse_string(sql)
    assert "unparsable" not in parsed.tree.descendant_type_set
    query = Query.from_root(parsed.tree, linter.dialect)
    selectable = query.selectables[0]
    return selectable, get_column_source_plan(selectable, column_declarations)


def _names(plan: list[PlannedColumn]) -> list[str]:
    return [column.name for column in plan]


def _origins(plan: list[PlannedColumn]) -> list[list[tuple[str, str]]]:
    return [
        [(origin.table_alias, origin.column) for origin in column.origins]
        for column in plan
    ]


def test_full_outer_join_using_explicit_references():
    """An unqualified USING key is synthetic; qualified keys stay one-sided."""
    sql = (
        "SELECT id, a.id, b.id FROM a "
        "FULL OUTER JOIN b USING (id)"
    )
    _, plan = _plan(sql, {"a": ["id", "note"], "b": ["id", "note"]})

    assert _names(plan) == ["id", "id", "id"]
    # The unqualified key is a single merged column backed by both sides.
    assert plan[0].synthetic is True
    assert plan[0].from_wildcard is False
    assert _origins(plan)[0] == [("a", "id"), ("b", "id")]
    # Qualified references resolve to exactly the side they name.
    assert plan[1].synthetic is False
    assert _origins(plan)[1] == [("a", "id")]
    assert plan[2].synthetic is False
    assert _origins(plan)[2] == [("b", "id")]
    assert all(column.resolved for column in plan)


def test_full_outer_join_using_wildcard_expansion():
    """``*`` coalesces the USING key once and keeps independent note columns."""
    sql = "SELECT * FROM a FULL OUTER JOIN b USING (id)"
    _, plan = _plan(sql, {"a": ["id", "note"], "b": ["id", "note"]})

    assert _names(plan) == ["id", "note", "note"]
    synthetic_id, note_a, note_b = plan
    assert synthetic_id.synthetic is True
    assert synthetic_id.from_wildcard is True
    assert _origins(plan)[0] == [("a", "id"), ("b", "id")]
    # Same-named columns are not collapsed into one source object.
    assert _origins(plan)[1] == [("a", "note")]
    assert _origins(plan)[2] == [("b", "note")]
    assert note_a.origins[0] != note_b.origins[0]


def test_qualified_wildcard_expands_only_named_side():
    """``a.*`` expands only the named side and never applies USING coalescing."""
    sql = "SELECT a.* FROM a JOIN b USING (id)"
    _, plan = _plan(sql, {"a": ["id", "note"], "b": ["id", "note"]})

    assert _names(plan) == ["id", "note"]
    assert all(column.synthetic is False for column in plan)
    assert _origins(plan) == [[("a", "id")], [("a", "note")]]


def test_unqualified_reference_uses_declared_sides():
    """An unqualified name resolves to each side that actually declares it."""
    sql = "SELECT note FROM a JOIN b USING (id)"
    _, plan = _plan(
        sql, {"a": ["id", "note"], "b": ["id", "note", "extra"]}
    )

    assert len(plan) == 1
    assert plan[0].synthetic is False
    assert _origins(plan)[0] == [("a", "note"), ("b", "note")]

    # A column declared on only one side resolves to that side alone.
    sql_single = "SELECT extra FROM a JOIN b USING (id)"
    _, plan_single = _plan(
        sql_single, {"a": ["id", "note"], "b": ["id", "note", "extra"]}
    )
    assert _origins(plan_single) == [[("b", "extra")]]


def test_origins_follow_alias_to_table_node():
    """Each origin carries the AliasInfo reaching the real table node."""
    sql = "SELECT id, a.id FROM a JOIN b AS bb USING (id)"
    _, plan = _plan(sql, {"a": ["id"], "bb": ["id"]})

    unqualified, qualified = plan
    origins = {origin.table_alias: origin for origin in unqualified.origins}
    assert set(origins) == {"a", "bb"}
    assert origins["bb"].alias_info is not None
    assert origins["bb"].alias_info.from_expression_element.raw == "b AS bb"
    assert origins["bb"].alias_info.object_reference.raw == "b"
    assert qualified.origins[0].alias_info.from_expression_element.raw == "a"


def test_nested_subquery_keeps_scopes_separate():
    """The inner join plan stays in the subquery; the outer plan stays local."""
    sql = (
        "SELECT id, sub.id FROM ("
        "SELECT id, a.id, * FROM a FULL OUTER JOIN b USING (id)"
        ") AS sub"
    )
    linter = Linter(dialect="ansi")
    parsed = linter.parse_string(sql)
    query = Query.from_root(parsed.tree, linter.dialect)

    outer, inner_query = query.selectables[0], query.subqueries[0]
    inner = inner_query.selectables[0]
    declarations = {"a": ["id", "note"], "b": ["id", "note"]}

    outer_plan = get_column_source_plan(outer, declarations)
    # The outer block sees its own aliases only: ``sub`` exists, ``a``/``b``
    # are not pushed out of the subquery.
    assert _names(outer_plan) == ["id", "id"]
    assert outer_plan[0].origins == []
    assert outer_plan[0].resolved is False
    assert _origins(outer_plan)[1] == [("sub", "id")]

    inner_plan = get_column_source_plan(inner, declarations)
    # The inner block retains the full USING/wildcard semantics on its own
    # aliases, and nothing about ``sub`` leaks in.
    assert _names(inner_plan) == ["id", "id", "id", "note", "note"]
    assert inner_plan[0].synthetic is True
    assert _origins(inner_plan)[0] == [("a", "id"), ("b", "id")]
    assert all(
        origin.table_alias in {"a", "b"}
        for column in inner_plan
        for origin in column.origins
    )


def test_plan_without_declarations_preserves_legacy_analysis():
    """With no catalog, explicit refs/USING still resolve; wildcards do not."""
    sql = "SELECT id, a.id, b.id, * FROM a FULL OUTER JOIN b USING (id)"
    _, plan = _plan(sql)

    assert [column.name for column in plan[:3]] == ["id", "id", "id"]
    assert plan[0].synthetic is True
    assert _origins(plan)[0] == [("a", "id"), ("b", "id")]
    assert _origins(plan)[1] == [("a", "id")]
    assert _origins(plan)[2] == [("b", "id")]
    # The wildcard cannot be expanded without declarations and says so rather
    # than inventing columns or raising.
    wildcard = plan[3]
    assert wildcard.from_wildcard is True
    assert wildcard.resolved is False
    assert wildcard.origins == []


def test_equal_column_names_are_distinct_source_objects():
    """Matching names never merge origins across different table aliases."""
    sql = "SELECT a.note, b.note FROM a JOIN b USING (id)"
    _, plan = _plan(sql, {"a": ["id", "note"], "b": ["id", "note"]})

    left, right = plan
    assert isinstance(left, PlannedColumn)
    assert isinstance(left.origins[0], ColumnOrigin)
    assert left.origins[0].table_alias == "a"
    assert right.origins[0].table_alias == "b"
    assert left.origins != right.origins
    assert left.origins[0].column == right.origins[0].column == "note"


def test_selectable_method_matches_module_function():
    """The Selectable convenience method delegates to the module function."""
    sql = "SELECT id FROM a JOIN b USING (id)"
    selectable, module_plan = _plan(
        sql, {"a": ["id"], "b": ["id"]}
    )
    method_plan = selectable.get_column_source_plan(
        {"a": ["id"], "b": ["id"]}
    )
    assert _origins(method_plan) == _origins(module_plan)
    assert method_plan[0].synthetic == module_plan[0].synthetic


def test_alias_and_column_lookups_are_case_insensitive():
    """Declaration keys/columns match regardless of written casing."""
    sql = "SELECT Id, A.Id FROM T1 AS a JOIN T2 AS b USING (Id)"
    # Declarations use different casing than the query identifiers.
    _, plan = _plan(
        sql, {"A": ["id", "Note"], "B": ["ID", "NOTE"]}
    )

    assert plan[0].synthetic is True
    assert _origins(plan)[0] == [("a", "Id"), ("b", "Id")]
    # The qualified alias keeps the casing written in the query but still
    # resolves case-insensitively to alias "a".
    assert _origins(plan)[1] == [("A", "Id")]
    assert plan[1].origins[0].alias_info.ref_str == "a"
