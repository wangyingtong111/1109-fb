"""Test the select_crawler module."""

import pytest

from sqlfluff.core.linter.linter import Linter
from sqlfluff.utils.analysis.query import (
    CTEReference,
    Query,
    _segment_contains,
)


def _parse_and_crawl_outer(sql):
    """Helper function for select crawlers.

    Given a SQL statement this crawls the SQL and instantiates
    a Query on the outer relevant segment.
    """
    linter = Linter(dialect="ansi")
    parsed = linter.parse_string(sql)
    # Make sure it's fully parsable.
    assert "unparsable" not in parsed.tree.descendant_type_set
    # Create a crawler from the root segment.
    query = Query.from_root(parsed.tree, linter.dialect)
    # Analyse the segment.
    return query, linter


@pytest.mark.parametrize(
    "sql, expected_json",
    [
        (
            # Test trivial query.
            "select 1",
            {"selectables": ["select 1"]},
        ),
        (
            # Test set expression.
            "select 1 union select 2",
            {"selectables": ["select 1", "select 2"]},
        ),
        (
            # Test multiple CTEs.
            "with cte1 as (select 1 as x), cte2 as (select 2 as y) "
            "select * from cte1 join cte2 using (x)",
            {
                "ctes": {
                    "CTE1": {"selectables": ["select 1 as x"]},
                    "CTE2": {"selectables": ["select 2 as y"]},
                },
                "query_type": "WithCompound",
                "selectables": ["select * from cte1 join cte2 using (x)"],
            },
        ),
        (
            # Nested CTEs (from AM04 test suite)
            """
        with a as (
            with b as (select 1 from c)
            select * from b
        )
        select * from a
        """,
            {
                "ctes": {
                    "A": {
                        "ctes": {"B": {"selectables": ["select 1 from c"]}},
                        "query_type": "WithCompound",
                        "selectables": ["select * from b"],
                    }
                },
                "query_type": "WithCompound",
                "selectables": ["select * from a"],
            },
        ),
        (
            # Nested CTEs (from AM04 test suite)
            """
        with b as (select 1 from c)
        select * from (
            with a as (select * from b)
            select * from a
        )
        """,
            {
                "ctes": {"B": {"selectables": ["select 1 from c"]}},
                "query_type": "WithCompound",
                "selectables": [
                    "select * from (\n"
                    "            with a as (select * from b)\n"
                    "            select * from a\n"
                    "        )"
                ],
                "subqueries": [
                    # NOTE: Subquery from the FROM clause.
                    {
                        "ctes": {"A": {"selectables": ["select * from b"]}},
                        "query_type": "WithCompound",
                        "selectables": ["select * from a"],
                    },
                ],
            },
        ),
        (
            # Test that subquery in "from" not included.
            "select a.x from (select z from b)",
            {
                "selectables": ["select a.x from (select z from b)"],
                "subqueries": [{"selectables": ["select z from b"]}],
            },
        ),
        (
            # Test that subquery in "from" / "join" not included.
            "select a.x from a join (select z from b) as b on (a.x = b.x)",
            {
                "selectables": [
                    "select a.x from a join (select z from b) as b on (a.x = b.x)"
                ],
                "subqueries": [{"selectables": ["select z from b"]}],
            },
        ),
        (
            # In CTE main query, test that subquery in "from" not included.
            "with prep as (select 1) select a.x from (select z from b)",
            {
                "ctes": {"PREP": {"selectables": ["select 1"]}},
                "query_type": "WithCompound",
                "selectables": ["select a.x from (select z from b)"],
                "subqueries": [{"selectables": ["select z from b"]}],
            },
        ),
        (
            # In CTE main query, test that subquery in "from" / "join" not included.
            "with prep as (select 1) "
            "select a.x from a join (select z from b) as b on (a.x = b.x)",
            {
                "ctes": {"PREP": {"selectables": ["select 1"]}},
                "query_type": "WithCompound",
                "selectables": [
                    "select a.x from a join (select z from b) as b on (a.x = b.x)"
                ],
                "subqueries": [{"selectables": ["select z from b"]}],
            },
        ),
        (
            """with prep_1 as (
    with d as (
        select x, z from b
    )
    select * from d
)
select
    a.x, a.y, b.z
from a
join prep_1 using (x)
""",
            {
                "ctes": {
                    "PREP_1": {
                        "ctes": {
                            "D": {"selectables": ["select x, z from b"]},
                        },
                        "query_type": "WithCompound",
                        "selectables": ["select * from d"],
                    }
                },
                "query_type": "WithCompound",
                "selectables": [
                    "select\n    a.x, a.y, b.z\nfrom a\njoin prep_1 using (x)"
                ],
            },
        ),
        # Test with a UNION as the main selectable of a WITH
        (
            "with a as (select 1), b as (select 2) "
            "select * from a union select * from b\n",
            {
                "ctes": {
                    "A": {"selectables": ["select 1"]},
                    "B": {"selectables": ["select 2"]},
                },
                "query_type": "WithCompound",
                "selectables": [
                    "select * from a",
                    "select * from b",
                ],
            },
        ),
        # Test with a VALUES clause in a WITH
        (
            "WITH txt AS ( VALUES (1, 'foo') ) SELECT * FROM txt\n",
            {
                "ctes": {
                    "TXT": {"selectables": ["VALUES (1, 'foo')"]},
                },
                "query_type": "WithCompound",
                "selectables": [
                    "SELECT * FROM txt",
                ],
            },
        ),
        # Test with Subqueries
        (
            "SELECT (\n"
            "    SELECT other_table.other_table_field_1 FROM other_table\n"
            "    WHERE other_table.id = field_2\n"
            ") FROM\n"
            "(SELECT * FROM some_table) AS my_alias\n",
            {
                "selectables": [
                    "SELECT (\n"
                    "    SELECT other_table.other_table_field_1 FROM other_table\n"
                    "    WHERE other_table.id = field_2\n"
                    ") FROM\n"
                    "(SELECT * FROM some_table) AS my_alias",
                ],
                "subqueries": [
                    {
                        "selectables": [
                            "SELECT other_table.other_table_field_1 FROM other_table\n"
                            "    WHERE other_table.id = field_2",
                        ]
                    },
                    {"selectables": ["SELECT * FROM some_table"]},
                ],
            },
        ),
        # Test a MERGE
        (
            """MERGE INTO t USING (SELECT * FROM u) AS u ON (a = b)
WHEN MATCHED THEN
UPDATE SET a = b
WHEN NOT MATCHED THEN
INSERT (b) VALUES (c);""",
            {
                "selectables": [
                    """MERGE INTO t USING (SELECT * FROM u) AS u ON (a = b)
WHEN MATCHED THEN
UPDATE SET a = b
WHEN NOT MATCHED THEN
INSERT (b) VALUES (c)"""  # NOTE: No trailing semicolon
                ],
                "subqueries": [{"selectables": ["SELECT * FROM u"]}],
            },
        ),
        # Test a DELETE
        (
            """DELETE FROM agent1
WHERE EXISTS(
    SELECT customer.cust_id FROM customer
    WHERE agent1.agent_code <> customer.agent_code);""",
            {
                "selectables": [
                    """SELECT customer.cust_id FROM customer
    WHERE agent1.agent_code <> customer.agent_code"""
                ]
            },
        ),
        # Test an UPDATE
        (
            """UPDATE my_table
SET row_sum = (
    SELECT COUNT(*) AS row_sum
    FROM
        another_table
    WHERE
        another_table.id = my_tableeee.id
)""",
            {
                "selectables": [
                    """SELECT COUNT(*) AS row_sum
    FROM
        another_table
    WHERE
        another_table.id = my_tableeee.id"""
                ]
            },
        ),
    ],
)
def test_select_crawler_constructor(sql, expected_json):
    """Test Query when created using constructor."""
    query, _ = _parse_and_crawl_outer(sql)
    assert all(cte.cte_definition_segment is not None for cte in query.ctes.values())
    query_dict = query.as_dict()
    assert expected_json == query_dict


def test_select_crawler_nested():
    """Test invoking with an outer from_expression_segment."""
    sql = """
select
    a.x, a.y, b.z
from a
join (
    with d as (
        select x, z from b
    )
    select * from d
) using (x)
    """
    query, linter = _parse_and_crawl_outer(sql)

    inner_from = (
        query.selectables[0].select_info.table_aliases[1].from_expression_element
    )
    inner_select = next(inner_from.recursive_crawl("with_compound_statement"))
    inner_query = Query.from_segment(inner_select, linter.dialect)
    assert inner_query.as_dict() == {
        "selectables": [
            "select * from d",
        ],
        "ctes": {"D": {"selectables": ["select x, z from b"]}},
        "query_type": "WithCompound",
    }


def _bindings_by_raw(query):
    """Map each table reference's raw text to its resolved bindings.

    The same name may be referenced more than once, so values are lists in
    source order. Raw text (rather than line/column) keeps the tests
    independent of incidental whitespace and line layout.
    """
    result: dict[str, list[CTEReference]] = {}
    for ref in query.cte_references:
        result.setdefault(ref.reference_segment.raw, []).append(ref)
    return result


def _is_descendant(inner, outer):
    """Whether ``inner`` is nested within ``outer`` in the parse tree."""
    return bool(outer.path_to(inner))


def test_cte_references_inner_shadowing_order():
    """A later inner CTE does not capture an earlier reference.

    The outer ``seed`` is defined first. Inside the nested, non-recursive
    WITH, ``use_seed`` reads ``seed`` before the inner ``seed`` is
    declared, so it must bind to the outer definition. The final query
    reads ``seed`` after the inner declaration, so it binds to the inner
    one.
    """
    sql = """
with seed as (select 1)
select * from (
    with use_seed as (select * from seed), seed as (select 2)
    select * from seed
)
"""
    query, _ = _parse_and_crawl_outer(sql)
    bindings = _bindings_by_raw(query)

    # Both references use the bare name `seed`, one before and one after
    # the inner declaration.
    assert set(bindings) == {"seed"}
    seed_refs = bindings["seed"]
    assert len(seed_refs) == 2

    outer_seed = query.ctes["SEED"]
    inner_query = query.subqueries[0]
    inner_seed = inner_query.ctes["SEED"]

    earlier = seed_refs[0]
    assert earlier.definition_segment is outer_seed.cte_definition_segment
    assert earlier.name_segment is outer_seed.cte_name_segment
    assert earlier.query is outer_seed
    assert earlier.recursive is False

    later = seed_refs[1]
    assert later.definition_segment is inner_seed.cte_definition_segment
    assert later.name_segment is inner_seed.cte_name_segment
    assert later.query is inner_seed
    assert later.recursive is False


def test_cte_references_are_non_destructive():
    """Collecting references does not remove or alter CTE definitions."""
    sql = (
        "with used as (select 1), unused as (select 2) "
        "select * from used union all select * from used"
    )
    query, _ = _parse_and_crawl_outer(sql)

    references = query.cte_references
    # Two references, both pointing at the same definition.
    assert len(references) == 2
    assert all(isinstance(ref, CTEReference) for ref in references)
    assert references[0].definition_segment is references[1].definition_segment

    # Unused CTEs survive, and repeated access returns the same result.
    assert set(query.ctes) == {"USED", "UNUSED"}
    assert query.cte_references is references
    # The pre-existing name-based lookup still works and does not pop.
    assert query.lookup_cte("used", pop=False) is query.ctes["USED"]


def test_cte_references_resolve_and_ignore_external_tables():
    """Ordinary and qualified tables are not treated as CTE references."""
    sql = (
        "with t as (select 1 as x) "
        "select * from t join public.external e using (x)"
    )
    query, linter = _parse_and_crawl_outer(sql)

    table_references = list(
        linter.parse_string(sql).tree.recursive_crawl("table_reference")
    )
    by_raw = {ref.raw: ref for ref in table_references}

    bound = query.resolve_cte_reference(by_raw["t"])
    assert bound is not None
    assert bound.name == "T"
    assert bound.definition_segment is query.ctes["T"].cte_definition_segment

    # A schema-qualified reference can never name a CTE.
    assert query.resolve_cte_reference(by_raw["public.external"]) is None
    # The lookup map agrees with the per-segment resolver.
    assert (
        query.cte_references_by_segment()[by_raw["t"]] is bound
    )


def test_cte_references_sibling_order():
    """Earlier CTEs are visible to later CTEs but not vice versa."""
    sql = (
        "with a as (select * from b), b as (select 1 as x) "
        "select * from a join b using (x)"
    )
    query, linter = _parse_and_crawl_outer(sql)

    # Locate the unbound reference inside the body of `a` explicitly: it
    # precedes the declaration of `b`, so it must not bind.
    body_of_a = query.ctes["A"].cte_definition_segment
    unbound = next(body_of_a.recursive_crawl("table_reference"))
    assert query.resolve_cte_reference(unbound) is None

    # The final query can see both already-declared CTEs.
    bindings = _bindings_by_raw(query)
    assert {ref.name for ref in bindings["a"]} == {"A"}
    assert {ref.name for ref in bindings["b"]} == {"B"}


def test_cte_references_recursive_self_reference():
    """A self reference binds only when the WITH statement is RECURSIVE."""
    recursive_sql = (
        "with recursive r as ("
        "select 1 as x union all "
        "select x + 1 from r where x < 3"
        ") select * from r"
    )
    query, _ = _parse_and_crawl_outer(recursive_sql)
    assert query.recursive is True
    r_definition = query.ctes["R"].cte_definition_segment
    bindings = _bindings_by_raw(query)["r"]

    # One reference sits inside the CTE's own definition (the recursive
    # term), the other is the ordinary use in the final query.
    self_refs = [
        ref
        for ref in bindings
        if ref.definition_segment is r_definition
        and _is_descendant(ref.reference_segment, r_definition)
    ]
    assert len(self_refs) == 1
    self_ref = self_refs[0]
    assert self_ref.name == "R"
    assert self_ref.recursive is True
    assert self_ref.definition_segment is r_definition

    # The reference in the final query is an ordinary, non-recursive use.
    final_refs = [ref for ref in bindings if ref is not self_ref]
    assert len(final_refs) == 1
    final_ref = final_refs[0]
    assert final_ref.recursive is False


def test_cte_references_non_recursive_self_reference_is_unbound():
    """Without RECURSIVE a CTE cannot resolve its own self reference."""
    sql = "with r as (select * from r) select * from r"
    query, _ = _parse_and_crawl_outer(sql)
    assert query.recursive is False
    r_definition = query.ctes["R"].cte_definition_segment
    bindings = _bindings_by_raw(query)["r"]

    # Only the final query's reference binds; the self reference does not.
    assert len(bindings) == 1
    bound = bindings[0]
    assert bound.recursive is False
    assert not _is_descendant(bound.reference_segment, r_definition)


def test_cte_references_quoted_ansi_names():
    """ANSI quoted identifiers keep their case while bare names fold."""
    sql = (
        'with "Seed" as (select 1), '
        'other as (select * from "Seed") '
        'select * from "Seed"'
    )
    query, linter = _parse_and_crawl_outer(sql)

    references = query.cte_references
    assert len(references) == 2
    assert all(ref.name == "Seed" for ref in references)
    assert all(
        ref.definition_segment
        is query.ctes["SEED"].cte_definition_segment
        for ref in references
    )

    # A different quoted case does not match the quoted definition.
    mismatch = Linter(dialect="ansi").parse_string(
        'with "Seed" as (select 1) select * from "seed"'
    )
    mismatch_query = Query.from_root(mismatch.tree, linter.dialect)
    assert mismatch_query.cte_references == []


@pytest.mark.parametrize(
    "dialect,definition,reference,expected",
    [
        # Postgres folds naked identifiers to lower case.
        ("postgres", "SEED", "seed", 1),
        # Postgres quoted identifiers remain case sensitive.
        ("postgres", '"Seed"', '"seed"', 0),
        ("postgres", '"Seed"', '"Seed"', 1),
        # Clickhouse is case sensitive even for naked identifiers.
        ("clickhouse", "Seed", "seed", 0),
        ("clickhouse", "Seed", "Seed", 1),
        # BigQuery folds a CTE name but not a table reference identifier;
        # the two must still resolve as the same name.
        ("bigquery", "A", "a", 1),
        ("bigquery", "a", "b", 0),
    ],
)
def test_cte_references_dialect_quoting_rules(
    dialect, definition, reference, expected
):
    """Dialect-specific casing rules for quoted names are preserved."""
    linter = Linter(dialect=dialect)
    parsed = linter.parse_string(
        f"with {definition} as (select 1) select * from {reference}"
    )
    assert "unparsable" not in parsed.tree.descendant_type_set
    query = Query.from_root(parsed.tree, linter.dialect)
    assert len(query.cte_references) == expected


def test_cte_references_nested_with_sees_outer_scope():
    """A nested WITH can reference outer CTEs alongside its own."""
    sql = (
        "with outer_t as (select 1 as x) "
        "select * from outer_t cross join ("
        "with inner_t as (select 2 as y) "
        "select * from inner_t join outer_t using (x)"
        ") z"
    )
    query, _ = _parse_and_crawl_outer(sql)

    outer = query.ctes["OUTER_T"]
    inner = query.subqueries[0].ctes["INNER_T"]
    inner_with = query.subqueries[0].with_segment

    # Every binding must resolve to one of the two definitions.
    bindings = query.cte_references
    assert len(bindings) == 3
    outer_def = outer.cte_definition_segment
    inner_def = inner.cte_definition_segment

    # Exactly one reference resolves to the inner CTE.
    inner_refs = [ref for ref in bindings if ref.definition_segment is inner_def]
    assert len(inner_refs) == 1
    assert _is_descendant(inner_refs[0].reference_segment, inner_with)

    # The other two (one outer, one inside the nested WITH) resolve outer.
    outer_refs = [ref for ref in bindings if ref.definition_segment is outer_def]
    assert len(outer_refs) == 2
    assert any(
        _is_descendant(ref.reference_segment, inner_with) for ref in outer_refs
    )


def test_cte_references_dml_with_statement():
    """References in a DML statement fed by a WITH still resolve."""
    sql = (
        "with t as (select 1 as x) "
        "merge into tgt using t on tgt.x = t.x "
        "when matched then update set x = t.x"
    )
    query, linter = _parse_and_crawl_outer(sql)

    by_raw = {
        ref.raw: ref
        for ref in linter.parse_string(sql).tree.recursive_crawl(
            "table_reference"
        )
    }
    # The CTE reference binds; the ordinary target table does not.
    assert query.resolve_cte_reference(by_raw["t"]) is not None
    assert query.resolve_cte_reference(by_raw["tgt"]) is None


def test_cte_references_plain_select_is_empty():
    """A query without CTEs simply has no CTE references."""
    query, _ = _parse_and_crawl_outer("select * from some_table")
    assert query.cte_references == []
    assert query.cte_references_by_segment() == {}


def test_cte_references_survive_garbage_collected_parent_links():
    """Resolution still works when weak parent references are gone.

    Segment parent links are held weakly and may be garbage collected. The
    reference binding must not depend on them being present.
    """
    sql = """
with seed as (select 1)
select * from (
    with use_seed as (select * from seed), seed as (select 2)
    select * from seed
)
"""
    linter = Linter(dialect="ansi")
    parsed = linter.parse_string(sql)
    query = Query.from_root(parsed.tree, linter.dialect)

    def _clear_parents(segment):
        segment._parent = None
        for child in segment.segments:
            _clear_parents(child)

    _clear_parents(parsed.tree)

    references = query.cte_references
    assert len(references) == 2
    outer_seed = query.ctes["SEED"]
    inner_seed = query.subqueries[0].ctes["SEED"]
    assert references[0].definition_segment is outer_seed.cte_definition_segment
    assert references[1].definition_segment is inner_seed.cte_definition_segment

    # A WITH feeding a DML statement has no selectable of its own, so its
    # owner entry is the WITH statement itself (depth zero). It must still
    # resolve after parent links are dropped.
    dml_sql = (
        "with t as (select 1 as x) "
        "merge into tgt using t on tgt.x = t.x "
        "when matched then update set x = t.x"
    )
    dml_parsed = linter.parse_string(dml_sql)
    dml_query = Query.from_root(dml_parsed.tree, linter.dialect)
    _clear_parents(dml_parsed.tree)
    dml_refs = dml_query.cte_references
    assert [ref.name for ref in dml_refs] == ["T"]


def test_segment_contains_identity_and_descendant():
    """Containment treats a segment as containing itself."""
    linter = Linter(dialect="ansi")
    parsed = linter.parse_string(
        "with t as (select 1) select * from t"
    )
    with_segment = next(parsed.tree.recursive_crawl("with_compound_statement"))
    cte_definition = next(
        parsed.tree.recursive_crawl("common_table_expression")
    )
    table_reference = next(parsed.tree.recursive_crawl("table_reference"))

    assert _segment_contains(with_segment, with_segment) is True
    assert _segment_contains(with_segment, cte_definition) is True
    assert _segment_contains(cte_definition, with_segment) is False
    assert _segment_contains(cte_definition, table_reference) is False
