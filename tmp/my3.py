from sqlfluff.core import Linter
l = Linter(dialect="mysql")
p = l.parse_string("with Abc as (select 1) select * from abc")
cte = next(p.tree.recursive_crawl("common_table_expression")).segments[0]
ref = next(p.tree.recursive_crawl("table_reference")).get_child("identifier")
print("CTE type:", cte.type, "raw:", cte.raw, "cf:", cte.casefold, "norm:", cte.raw_normalized())
print("REF type:", ref.type, "raw:", ref.raw, "cf:", ref.casefold, "norm:", ref.raw_normalized())
