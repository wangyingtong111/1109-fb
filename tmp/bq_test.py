from sqlfluff.core import Linter
l = Linter(dialect="bigquery")
p = l.parse_string("with `a` as (select 1) select * from `a`")
for cte in p.tree.recursive_crawl("common_table_expression"):
    i = cte.segments[0]
    print("CTE", repr(i.raw), "norm:", repr(i.raw_normalized()), "cf:", i.casefold)
for ref in p.tree.recursive_crawl("table_reference"):
    i = ref.get_child("identifier")
    print("REF", repr(i.raw), "norm:", repr(i.raw_normalized()), "cf:", i.casefold)
