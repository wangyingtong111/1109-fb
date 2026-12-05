from sqlfluff.core import Linter
from sqlfluff.utils.analysis.query import Query, CTEReference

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

print("=== cte_references (one per reference site) ===")
for ref in query.cte_references:
    assert isinstance(ref, CTEReference)
    print(
        f"reference {ref.reference_segment.raw!r} at "
        f"{ref.reference_segment.pos_marker.working_loc} -> "
        f"definition at {ref.definition_segment.pos_marker.working_loc} "
        f"(name segment {ref.name_segment.raw!r}, recursive={ref.recursive})"
    )

print("\n=== resolve each table_reference ===")
for tref in parsed.tree.recursive_crawl("table_reference"):
    bound = query.resolve_cte_reference(tref)
    print(tref.raw, "->", bound.definition_segment.raw if bound else "external")

print("\n=== existing name-existence API still works ===")
print("lookup_cte seed:", query.lookup_cte("seed", pop=False) is not None)
print("ctes intact:", list(query.ctes.keys()), list(query.subqueries[0].ctes.keys()))
