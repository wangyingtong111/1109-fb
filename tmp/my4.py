from sqlfluff.core import Linter
from sqlfluff.utils.analysis.query import Query
# MySQL same-case should match
l = Linter(dialect="mysql")
for sql in [
    "with abc as (select 1) select * from abc",
    "with Abc as (select 1) select * from Abc",
]:
    p = l.parse_string(sql)
    q = Query.from_root(p.tree, l.dialect)
    print(sql, "->", len(q.cte_references))
