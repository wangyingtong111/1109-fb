from sqlfluff.core import Linter
# mysql naked (unquoted) identifiers
l = Linter(dialect="mysql")
p = l.parse_string("with Abc as (select 1) select * from abc")
cte = next(p.tree.recursive_crawl("common_table_expression")).segments[0]
ref = next(p.tree.recursive_crawl("table_reference")).get_child("identifier")
print("mysql CTE type:", cte.type, "raw:", cte.raw, "norm:", cte.raw_normalized(), "cf:", cte.casefold)
print("mysql REF type:", ref.type, "raw:", ref.raw, "norm:", ref.raw_normalized(), "cf:", ref.casefold)
# matching case
p2 = l.parse_string("with abc as (select 1) select * from abc")
cte2 = next(p2.tree.recursive_crawl("common_table_expression")).segments[0]
ref2 = next(p2.tree.recursive_crawl("table_reference")).get_child("identifier")
print("match CTE norm:", cte2.raw_normalized(), "REF norm:", ref2.raw_normalized())
