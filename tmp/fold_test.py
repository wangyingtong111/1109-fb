from sqlfluff.core import Linter
# Naked identifier in a normal FROM clause vs CTE name across dialects
for d in ["bigquery", "ansi", "mysql", "snowflake"]:
    l = Linter(dialect=d)
    p = l.parse_string("with Abc as (select 1) select * from abc")
    cte = next(p.tree.recursive_crawl("common_table_expression")).segments[0]
    ref = next(p.tree.recursive_crawl("table_reference")).get_child("identifier")
    print(d, "| CTE norm:", repr(cte.raw_normalized()), "cf:", bool(cte.casefold),
          "| REF norm:", repr(ref.raw_normalized()), "cf:", bool(ref.casefold))
